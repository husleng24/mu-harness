#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "internal.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <unistd.h>

enum { INPUTS = 64, LEAF = 256 };
typedef struct {
    char name[LEAF];
    struct stat file;
    size_t offset;
} input_t;
struct mu_stage {
    char root[MU_WORKSPACE_PATH_CAP], output[LEAF];
    mu_workspace_id_t stage;
    mu_restriction_t restriction;
    int lease;
    size_t count;
    input_t inputs[INPUTS];
    char originals[MU_LOCAL_FILE_CAP];
};

static const char drift[] = "Candidate directory, inputs or output changed or inaccessible";
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested && cancel->requested(cancel->context);
}
int mu_stage_leaf(const char *s)
{
    return s && *s && *s != '.' && strlen(s) < LEAF &&
        !s[strspn(s, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")];
}
static int same(mu_workspace_id_t a, mu_workspace_id_t b)
{
    return a.device == b.device && a.inode == b.inode;
}
int mu_stage_matches(const mu_stage_t *c, const char *root, const mu_workspace_id_t *id)
{
    return id && same(c->stage, *id) && !strcmp(c->root, root);
}
const char *mu_stage_output(const mu_stage_t *c) { return c->output; }

/* The caller supplied a private stage, not a checkout to crawl. Reject a
 * whole unsupported set before dispatch; never treat a partial scan as empty.
 * New entries other than the output invalidate the original authorization. */
static int inspect(mu_stage_t *c, int initial, const mu_cancel_t *cancel)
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
        if (!mu_stage_leaf(name) || fstatat(fd, name, &file, AT_SYMLINK_NOFOLLOW) || !S_ISREG(file.st_mode) ||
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
const char *mu_stage_check(mu_stage_t *c, const mu_cancel_t *cancel)
{
    if (inspect(c, 0, cancel)) return NULL;
    return stopped(cancel) ? "Candidate check cancelled" : drift;
}

int mu_stage_close(mu_stage_t *c)
{
    if (!c) return 0;
    if (c->lease >= 0) {
        int fd = c->lease;
        c->lease = -1;
        if (close(fd)) return 1;
    }
    free(c);
    return 0;
}
mu_stage_t *mu_stage_open(const char *root, const mu_workspace_id_t *id, const char *output,
                          const mu_cancel_t *cancel, const char **error)
{
    mu_stage_t *c;
    *error = "Isolated output backend unavailable. No unrestricted fallback";
    if (!mu_restricted_available()) return NULL;
    *error = "Invalid isolated output name, workspace or delivery selection";
    if (!root || !id || !cancel || !mu_stage_leaf(output) || !strcasecmp(output, "AGENTS.md") || root[0] != '/' ||
        strlen(root) >= MU_WORKSPACE_PATH_CAP || !mu_local_path(root + 1)) return NULL;
    *error = "Cannot reserve candidate input snapshots";
    c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    c->lease = -1;
    c->stage = *id;
    strcpy(c->root, root);
    strcpy(c->output, output);
    *error = "Isolated output path exceeds capacity";
    if (!mu_restriction_init(&c->restriction, root, c->output)) goto fail;
    *error = "Require an unused private 0700 candidate, bounded flat inputs and an absent output";
    c->lease = open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (c->lease < 0 || flock(c->lease, LOCK_EX | LOCK_NB) || !inspect(c, 1, cancel)) goto fail;
    *error = NULL;
    return c;
fail:
    if (c->lease >= 0 && close(c->lease)) *error = "Candidate lease cleanup failed";
    free(c);
    return NULL;
}

int mu_stage_command(const mu_stage_t *stage, char **argv, size_t capacity)
{
    return mu_restricted_command(&stage->restriction, argv, capacity);
}
