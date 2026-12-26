#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "candidate.h"
#include "local_internal.h"
#include "workspace.h"
#include "shared/text.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <unistd.h>

/* The flat input set fits one file budget. A complete worst-case escaped
 * publication preview must fit the same terminal budget as worktree review. */
enum { INPUTS = 64, LEAF = 256, TRANSFER = 16384 };
typedef struct {
    char name[LEAF];
    struct stat file;
    size_t offset;
} input_t;
struct mu_candidate {
    char root[MU_WORKSPACE_PATH_CAP], output[LEAF], destination[MU_WORKSPACE_PATH_CAP], reference[LEAF];
    char read_rule[MU_WORKSPACE_PATH_CAP + 5], write_rule[MU_WORKSPACE_PATH_CAP + 4];
    mu_workspace_id_t stage, target;
    int lease, reviewed, attempted;
    size_t count;
    input_t inputs[INPUTS];
    char originals[MU_LOCAL_FILE_CAP], expected[TRANSFER + 1], checked[TRANSFER + 1];
    mu_files_t *publisher;
};

static const char drift[] = "Candidate directory, inputs or output changed or inaccessible";
static const char conflict[] = "Delivery target exists or is inaccessible. No overwrite";
static const char changed[] = "Local reference or delivery directory changed";
static int available(void)
{
#ifdef __APPLE__
    return !access("/usr/bin/sandbox-exec", X_OK) && !access("/bin/bash", X_OK);
#else
    return 0;
#endif
}
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested && cancel->requested(cancel->context);
}
static int leaf(const char *s)
{
    return s && *s && *s != '.' && strlen(s) < LEAF &&
        !s[strspn(s, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")];
}
int mu_candidate_valid(const mu_candidate_config_t *config)
{
    if (!config || !leaf(config->output) || !strcasecmp(config->output, "AGENTS.md")) return 0;
    if (!config->destination) return !config->reference;
    return config->destination[0] == '/' && strlen(config->destination) < MU_WORKSPACE_PATH_CAP &&
        mu_local_path(config->destination + 1) && leaf(config->reference) &&
        strcasecmp(config->output, config->reference) != 0;
}
static int same(mu_workspace_id_t a, mu_workspace_id_t b)
{
    return a.device == b.device && a.inode == b.inode;
}
int mu_candidate_matches(const mu_candidate_t *c, const char *root, const mu_workspace_id_t *id)
{
    return id && same(c->stage, *id) && !strcmp(c->root, root);
}
const char *mu_candidate_output(const mu_candidate_t *c) { return c->output; }

/* The caller supplied a private stage, not a checkout to crawl. Reject a
 * whole unsupported set before dispatch; never treat a partial scan as empty.
 * New entries other than the output invalidate the original authorization. */
static int inspect(mu_candidate_t *c, int initial, const mu_cancel_t *cancel)
{
    struct stat dir, file;
    int fd = open(c->root, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    DIR *entries;
    struct dirent *entry;
    size_t count = 0, used = 0;
    char *data;
    int ok = 0;
    if (fd < 0) return 0;
    entries = fdopendir(fd);
    if (!entries) { (void)close(fd); return 0; }
    data = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (!data || fstat(fd, &dir) || (uintmax_t)dir.st_dev != c->stage.device || dir.st_ino != c->stage.inode ||
        dir.st_uid != geteuid() || (dir.st_mode & 07777u) != 0700u) goto done;
    if (initial && (!fstatat(fd, c->output, &file, AT_SYMLINK_NOFOLLOW) || errno != ENOENT)) goto done;
    for (;;) {
        size_t i, size;
        const char *error, *name;
        if (stopped(cancel)) goto done;
        errno = 0;
        entry = readdir(entries);
        if (!entry) { if (errno || (!initial && count != c->count)) goto done; break; }
        name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        if (!leaf(name) || fstatat(fd, name, &file, AT_SYMLINK_NOFOLLOW) || !S_ISREG(file.st_mode) ||
            file.st_uid != geteuid() || file.st_nlink != 1 || file.st_size < 0 ||
            (uint64_t)file.st_size > MU_LOCAL_FILE_CAP) goto done;
        if (!strcmp(name, c->output)) {
            if (initial) goto done;
            continue;
        }
        if (count == INPUTS || !strcasecmp(name, c->output) ||
            mu_workspace_read_bytes(c->root, &c->stage, name, cancel, data, MU_LOCAL_FILE_CAP + 1u - used,
                                    &size, NULL, &error) != MU_WORKSPACE_OK || size != (size_t)file.st_size) goto done;
        if (initial) {
            input_t *input = c->inputs + count;
            strcpy(input->name, name);
            input->file = file;
            input->offset = used;
            memcpy(c->originals + used, data, size);
        } else {
            for (i = 0; i < c->count && strcmp(name, c->inputs[i].name); ++i) {}
            if (i == c->count || !mu_local_same_file(&file, &c->inputs[i].file) ||
                memcmp(data, c->originals + c->inputs[i].offset, size)) goto done;
        }
        used += size;
        ++count;
    }
    if (initial) c->count = count;
    ok = 1;
done:
    free(data);
    return !closedir(entries) && ok;
}
const char *mu_candidate_check(mu_candidate_t *c, const mu_cancel_t *cancel)
{
    if (inspect(c, 0, cancel)) return NULL;
    return stopped(cancel) ? "Candidate check cancelled" : drift;
}

static int absent(const mu_candidate_t *c, const mu_cancel_t *cancel)
{
    char byte;
    size_t n;
    const char *error;
    return mu_workspace_read_bytes(c->destination, &c->target, c->output, cancel, &byte, 1, &n, NULL, &error)
        == MU_WORKSPACE_MISSING;
}
int mu_candidate_close(mu_candidate_t *c)
{
    if (!c) return 0;
    if (c->publisher && mu_files_close(c->publisher)) return 1;
    c->publisher = NULL;
    if (c->lease >= 0) {
        int fd = c->lease;
        c->lease = -1;
        if (close(fd)) return 1;
    }
    free(c);
    return 0;
}
mu_candidate_t *mu_candidate_open(const char *root, const mu_workspace_id_t *id,
    const mu_candidate_config_t *config, const mu_cancel_t *cancel, const char **error)
{
    mu_candidate_t *c;
    const char *why;
    size_t size;
    int n;
    *error = "Isolated output backend unavailable. No unrestricted fallback";
    if (!available()) return NULL;
    *error = "Invalid isolated output name, workspace or delivery selection";
    if (!root || !id || !cancel || !mu_candidate_valid(config) || root[0] != '/' ||
        strlen(root) >= MU_WORKSPACE_PATH_CAP || !mu_local_path(root + 1)) return NULL;
    *error = "Cannot reserve candidate input snapshots";
    c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    c->lease = -1;
    c->stage = *id;
    strcpy(c->root, root);
    strcpy(c->output, config->output);
    /* Separate sandbox parameters, never interpolated profile or shell code. */
    *error = "Isolated output path exceeds capacity";
    n = snprintf(c->read_rule, sizeof(c->read_rule), "ROOT=%s", root);
    if (n < 0 || (size_t)n >= sizeof(c->read_rule)) goto fail;
    n = snprintf(c->write_rule, sizeof(c->write_rule), "OUT=%s/%s", root, c->output);
    if (n < 0 || (size_t)n >= sizeof(c->write_rule)) goto fail;
    *error = "Require an unused private 0700 candidate, bounded flat inputs and an absent output";
    c->lease = open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (c->lease < 0 || flock(c->lease, LOCK_EX | LOCK_NB) || !inspect(c, 1, cancel)) goto fail;
    if (config->destination) {
        strcpy(c->destination, config->destination);
        strcpy(c->reference, config->reference);
        *error = "Require a separate delivery directory and a complete local text reference";
        if (mu_workspace_read_text(c->destination, NULL, c->reference, cancel, c->expected, sizeof(c->expected),
            &size, &c->target, &why) != MU_WORKSPACE_OK || same(c->stage, c->target)) goto fail;
        *error = conflict;
        if (!absent(c, cancel)) goto fail;
    }
    *error = NULL;
    return c;
fail:
    if (c->lease >= 0 && close(c->lease)) *error = "Candidate lease cleanup failed";
    free(c);
    return NULL;
}

int mu_candidate_command(const mu_candidate_t *c, char **argv, size_t capacity)
{
    /* Only the trusted bootstrap sees the unrestricted environment (already
     * stripped of inherited data and descriptors). The reviewed script stays
     * a separate argument until sandbox-exec installs the kernel profile.
     * No fork: the single process budget covers Bash and any exec successor.
     * dyld needs the root directory itself, not its subtree. */
    static const char profile[] =
        "(version 1)(deny default)"
        "(allow file-read* (literal \"/\") (literal \"/dev/null\") (subpath (param \"ROOT\")))"
        "(allow file-read* file-map-executable process-exec (literal \"/bin/bash\")"
        " (literal \"/bin/cat\") (literal \"/usr/bin/awk\"))"
        "(allow file-write-create file-write-data (literal (param \"OUT\")))";
    char *prefix[] = {"/bin/bash", "--noprofile", "--norc", "-c",
        "umask 077 && ulimit -c 0 && ulimit -n 64 && ulimit -t 5 && ulimit -f 256 && exec \"$@\"",
        "mu-limit", "/usr/bin/sandbox-exec", "-D", (char *)c->read_rule, "-D", (char *)c->write_rule,
        "-p", (char *)profile};
    size_t count = 0, n = sizeof(prefix) / sizeof(*prefix);
    while (count < capacity && argv[count]) ++count;
    if (count == capacity || n >= capacity - count || !available()) return 1;
    memmove(argv + n, argv, (count + 1) * sizeof(*argv));
    memcpy(argv, prefix, sizeof(prefix));
    return 0;
}

/* Every pass samples the whole input set and both sides of the comparison.
 * Only the freshly checked candidate is a publication source. The reference
 * never supplies missing output and never enters an action or observation. */
static const char *verify(mu_candidate_t *c, const mu_cancel_t *cancel, int delivered)
{
    char local[TRANSFER + 1];
    size_t n;
    const char *error = mu_candidate_check(c, cancel);
    if (error) return error;
    if (mu_workspace_read_text(c->destination, &c->target, c->reference, cancel, local, sizeof(local),
                               &n, NULL, &error) != MU_WORKSPACE_OK || strcmp(local, c->expected)) return changed;
    if (mu_workspace_read_text(c->root, &c->stage, c->output, cancel, c->checked, sizeof(c->checked),
                               &n, NULL, &error) != MU_WORKSPACE_OK) return "candidate_check=UNKNOWN (missing or incomplete text)";
    if (strcmp(c->checked, c->expected)) return "candidate_check=FAIL";
    if (!delivered) return absent(c, cancel) ? NULL : conflict;
    if (mu_workspace_read_text(c->destination, &c->target, c->output, cancel, local, sizeof(local),
                               &n, NULL, &error) != MU_WORKSPACE_OK) return "final_check=UNKNOWN";
    return strcmp(local, c->expected) ? "final_check=FAIL" : NULL;
}
const char *mu_candidate_review(mu_candidate_t *c, const mu_cancel_t *cancel, char *text, size_t capacity)
{
    mu_text_t note = {text, 0, capacity, 0};
    const char *error;
    c->reviewed = 0;
    if (c->attempted || !*c->destination || !text || !capacity) return "No delivery available";
    error = verify(c, cancel, 0);
    if (error) return error;
    mu_text_add(&note, "candidate_check=PASS   Create ");
    mu_text_quote(&note, c->output);
    mu_text_add(&note, " in ");
    mu_text_quote(&note, c->destination);
    mu_text_add(&note, "\nLocal reference ");
    mu_text_quote(&note, c->reference);
    mu_text_add(&note, "   Complete new text (escaped bytes)\n");
    mu_text_quote(&note, c->checked);
    mu_text_add(&note, "\n");
    if (note.failed) return "Cannot display complete delivery preview";
    c->reviewed = 1;
    return NULL;
}
const char *mu_candidate_accept(mu_candidate_t *c, const mu_cancel_t *cancel, char *text, size_t capacity)
{
    const char *error;
    mu_tool_output_t out = {0};
    mu_install_t op = {c->output, NULL, c->checked};
    if (text && capacity) *text = 0;
    if (!c->reviewed) return "No pending delivery preview";
    c->reviewed = 0;
    c->attempted = 1;
    if (!text || capacity <= MU_LOCAL_OUTPUT_CAP) return "Cannot reserve delivery receipt";
    error = verify(c, cancel, 0);
    if (error) return error;
    /* The complete reviewed bytes equal the immutable pinned image. Never
     * reopen a mutable path as the source after the final comparison. NULL
     * preimage requires exclusive creation even if the name races this call. */
    if (mu_files_open(c->destination, &c->target, &c->publisher)) return changed;
    if (mu_files_install(c->publisher, &op, cancel, &out, NULL)) return "Delivery receipt unavailable. Inspect target";
    memcpy(text, out.output.data, out.output.size);
    text[out.output.size] = 0;
    if (out.status != MU_ACTION_OK) return "Delivery unconfirmed. Inspect target and receipt";
    return verify(c, cancel, 1);
}
