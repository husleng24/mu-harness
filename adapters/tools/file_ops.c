#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "read_file.h"
#include "workspace.h"
#include "local_internal.h"
#include "shared/json.h"
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#ifdef __APPLE__
#include <sys/acl.h>
#endif
#include <unistd.h>

#define PATH_CAP 1024u
#define ARG_CAP 8192u
#define WRITE_POOL 131072u
#define PREVIEW_CAP 2048u

typedef struct {
    size_t request, model, action;
    unsigned char *arguments;
    size_t argument_size;
    mu_workspace_id_t directory;
    struct stat file;
    char *bytes; /* NULL denotes absence, distinct from an empty file. */
    int approved;
} review_t;

typedef enum { OBSERVED_ABSENT, OBSERVED_RANGE, REVIEWED, REPLACED, NEEDS_READ } source_t;
typedef struct version {
    struct version *next;
    char path[PATH_CAP];
    source_t source;
    size_t model, length, read_version;
    struct stat file;
    /* The contiguous span inspected at one file identity. A review pins
     * the whole original but is never a model read. For a replacement
     * keep the proposed image as well: a short read must not let a
     * different, unseen suffix pass the guard. */
    uint64_t first, end;
    char bytes[];
} version_t;

struct mu_files {
    int root;
    int pending_directory;
    char pending_name[64];
    int require_review, versions_recycled, declare_inputs;
    review_t review;
    version_t *versions, *candidate;
    size_t version_bytes;
    char output[MU_LOCAL_OUTPUT_CAP];
};
typedef struct mu_files reader_t;
typedef struct { char path[PATH_CAP]; uint64_t offset; size_t length; } range_t;
int mu_local_path(const char *path)
{
    const char *part = path;
    if (*part == 0 || *part == '/') return 0;
    for (;;) {
        size_t n = strcspn(part, "/");
        if (n == 0 || (n == 1 && part[0] == '.') || (n == 2 && part[0] == '.' && part[1] == '.')) return 0;
        part += n;
        if (*part == 0) return 1;
        ++part;
    }
}
static int parse(const mu_action_t *action, range_t *range)
{
    mu_json_t json = {0};
    yyjson_val *root, *offset, *length;
    const char *path;
    int ok = 0;
    if (!mu_json_read(&json, action->arguments.data, action->arguments.size, ARG_CAP)) goto done;
    root = yyjson_doc_get_root(json.doc);
    path = mu_json_string(yyjson_obj_get(root, "path"));
    offset = yyjson_obj_get(root, "offset"); length = yyjson_obj_get(root, "length");
    if (!mu_json_object(root) || yyjson_obj_size(root) != 3 || path == NULL || strlen(path) >= PATH_CAP ||
        !mu_local_path(path) || !yyjson_is_uint(offset) || !yyjson_is_uint(length) ||
        yyjson_get_uint(offset) > INT64_MAX || yyjson_get_uint(length) == 0 || yyjson_get_uint(length) > MU_READ_RANGE_CAP) goto done;
    strcpy(range->path, path);
    range->offset = yyjson_get_uint(offset);
    range->length = (size_t)yyjson_get_uint(length);
    ok = 1;
done:
    mu_json_close(&json);
    return ok;
}
int mu_local_inspect(int parent, const char *name)
{
#ifdef __APPLE__
    /* Darwin has no O_PATH. Inspect without opening, then open by volume
     * and file ID, never by the interchangeable directory entry. Confirm
     * both the opened object and its binding before using it. Failure to
     * resolve a known ID must not look like an absent optional file. */
    struct stat before, opened, current;
    char id[96];
    int n, fd;
    if (fstatat(parent, name, &before, AT_SYMLINK_NOFOLLOW)) return -1;
    if (S_ISDIR(before.st_mode)) { errno = EISDIR; return MU_FILE_DIRECTORY; }
    if (!S_ISREG(before.st_mode) || before.st_nlink != 1) { errno = EINVAL; return -1; }
    n = snprintf(id, sizeof(id), "/.vol/%ju/%ju", (uintmax_t)before.st_dev, (uintmax_t)before.st_ino);
    if (n < 0 || (size_t)n >= sizeof(id)) { errno = EOVERFLOW; return -1; }
    fd = open(id, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC | O_NOCTTY);
    if (fd < 0) { if (errno == ENOENT) errno = EIO; return -1; }
    if (fstat(fd, &opened) || !mu_local_same_file(&before, &opened) ||
        fstatat(parent, name, &current, AT_SYMLINK_NOFOLLOW) || !mu_local_same_file(&opened, &current)) {
        int failed = close(fd);
        errno = EIO;
        return failed ? MU_FILE_CLOSE_FAILED : -1;
    }
    return fd;
#else
    return openat(parent, name, O_PATH | O_CLOEXEC | O_NOFOLLOW);
#endif
}

static int readable_file(int inspected)
{
#ifdef __APPLE__
    return fcntl(inspected, F_DUPFD_CLOEXEC, 3);
#else
    /* The proc descriptor link upgrades an O_PATH reference without
     * reopening the mutable workspace path. Never fall back to that path. */
    char descriptor[64];
    int n = snprintf(descriptor, sizeof(descriptor), "/proc/self/fd/%d", inspected);
    if (n < 0 || (size_t)n >= sizeof(descriptor)) { errno = EOVERFLOW; return -1; }
    return open(descriptor, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
#endif
}

/* Anchor each component to an owned directory fd. */
static int beneath(int root, const char *path, int directory)
{
    char copy[PATH_CAP], *part, *slash;
    int current = dup(root), next, saved;
    /* Only openat's ENOENT denotes absence, never descriptor setup/cleanup. */
    if (current < 0 || strlen(path) >= sizeof(copy) || !mu_local_path(path) ||
        fcntl(current, F_SETFD, FD_CLOEXEC) != 0) {
        int failed = current >= 0 && close(current) != 0;
        errno = EIO; return failed ? MU_FD_CLOSE_FAILED : -1;
    }
    strcpy(copy, path); part = copy;
    for (;;) {
        slash = strchr(part, '/');
        if (slash != NULL) *slash = 0;
        next = slash != NULL || directory ?
            openat(current, part, O_NOFOLLOW | O_CLOEXEC | O_RDONLY | O_DIRECTORY) : mu_local_inspect(current, part);
        saved = errno;
        if (close(current) != 0) {
            if (next >= 0) (void)close(next);
            /* Optional reads must never mistake cleanup failure for absence. */
            errno = EIO; return MU_FD_CLOSE_FAILED;
        }
        if (next < 0) { errno = saved; return next; }
        if (slash == NULL) return next;
        current = next; part = slash + 1;
    }
}
static int open_workspace(const char *workspace, const mu_workspace_id_t *expected, mu_workspace_id_t *opened)
{
    struct stat st;
    int root, fd;
    if (workspace == NULL || workspace[0] != '/' || workspace[1] == 0 || strlen(workspace) >= PATH_CAP) return -1;
    root = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return -1;
    fd = beneath(root, workspace + 1, 1);
    if (close(root) != 0) { if (fd >= 0) (void)close(fd); return -1; }
    /* The path may have been replaced since UI selection. Check the
     * directory actually used by openat before inspecting any child. */
    if (fd >= 0 && (expected || opened)) {
        if (fstat(fd, &st) || (expected && ((uintmax_t)st.st_dev != expected->device || st.st_ino != expected->inode))) {
            (void)close(fd);
            return -1;
        }
        if (opened) *opened = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    }
    return fd;
}
int mu_files_open(const char *workspace, const mu_workspace_id_t *expected, mu_files_t **state)
{
    int fd;
    reader_t *r;
    *state = NULL;
    fd = open_workspace(workspace, expected, NULL);
    if (fd < 0) return 1;
    r = calloc(1, sizeof(*r));
    if (r == NULL) { (void)close(fd); return 1; }
    r->root = fd;
    r->pending_directory = -1;
    *state = r;
    return 0;
}
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
typedef struct {
    const char *code, *message;
} read_failure_t;

/* Validate up to limit bytes. If the file extends past the limit, the
 * caller supplies one lookahead byte. A split scalar stays entirely in
 * the next range. Reject known invalid input and zero progress. */
static size_t text_prefix(const unsigned char *p, size_t limit, uint64_t extent)
{
    size_t i = 0;
    while (i < limit) {
        size_t start = i;
        unsigned c = p[i++], remaining;
        if (!c) return 0;
        if (c < 0x80) continue;
        if (c < 0xc2 || c > 0xf4) return 0;
        remaining = c < 0xe0 ? 1u : c < 0xf0 ? 2u : 3u;
        if (i > extent || remaining > extent - i) return 0;
        /* The first continuation rules out overlong forms, surrogates
         * and values beyond U+10FFFF, even if it is the lookahead byte. */
        if ((c == 0xe0 && p[i] < 0xa0) || (c == 0xed && p[i] > 0x9f) ||
            (c == 0xf0 && p[i] < 0x90) || (c == 0xf4 && p[i] > 0x8f)) return 0;
        while (remaining--) {
            if (!mu_continuation(p[i])) return 0;
            if (i == limit) return start;
            ++i;
        }
    }
    return i;
}

int mu_local_text(const unsigned char *p, size_t n)
{
    return text_prefix(p, n, n) == n;
}

static version_t **version_slot(mu_files_t *files, const char *path)
{
    version_t **slot = &files->versions;
    while (*slot && strcmp((*slot)->path, path)) slot = &(*slot)->next;
    return slot;
}

/* A partial read authorizes no extra I/O. Keep only its actual range and
 * descriptor metadata. For our own confirmed replacements we already have
 * every resulting byte, without another racy lookup after rename. */
static int stage_version(mu_files_t *files, const char *path, size_t model, source_t source,
    const struct stat *file, uint64_t offset, const void *bytes, size_t length)
{
    version_t *v;
    if (!files->require_review) return 1;
    if (files->candidate || length > MU_LOCAL_FILE_CAP || sizeof(*v) + length > MU_LOCAL_VERSION_CAP)
        return 0;
    v = malloc(sizeof(*v) + length);
    if (!v) return 0;
    strcpy(v->path, path);
    v->source = source;
    v->read_version = 0;
    v->model = model;
    if (file) v->file = *file;
    v->first = offset;
    v->end = offset + (source == OBSERVED_RANGE || source == REVIEWED ? length : 0);
    v->length = length;
    if (length && bytes) memcpy(v->bytes, bytes, length);
    files->candidate = v;
    return 1;
}

/* A read can establish a first observation, confirm an existing basis,
 * or supply part of a new one. After drift only a full, consistent span
 * can replace the old basis. This is private accounting; never read ahead
 * on disk to fill a gap in the model's actual observations. */
static int stage_read(mu_files_t *files, const range_t *range, size_t model,
    const struct stat *file, const unsigned char *bytes, size_t length)
{
    const version_t *old;
    const char *prior = NULL;
    uint64_t size = (uint64_t)file->st_size;
    uint64_t first = range->offset, end = first + length;
    uint64_t start = first, stop = end;
    int same, join = 0;
    if (!files->require_review) return 1;
    if (end > size) return 0;
    old = *version_slot(files, range->path);
    if ((!first && end == size) || (!old && !files->versions_recycled))
        return stage_version(files, range->path, model, OBSERVED_RANGE, file, first, bytes, length);

    same = old && (old->source == OBSERVED_RANGE || old->source == REVIEWED || old->first < old->end)
        && mu_local_same_file(&old->file, file);
    if (same && old->first < old->end && first <= old->end && end >= old->first) {
        uint64_t from = old->first > first ? old->first : first;
        uint64_t to = old->end < end ? old->end : end;
        prior = old->bytes + (old->source == REPLACED ? (size_t)old->first : 0);
        if (to > from && memcmp(prior + (size_t)(from - old->first), bytes + (size_t)(from - first),
                                (size_t)(to - from))) {
            same = 0;
        } else if (size <= MU_LOCAL_FILE_CAP) {
            if (old->first < start) start = old->first;
            if (old->end > stop) stop = old->end;
            join = 1;
        }
    }
    if (old && old->source == REPLACED && size == old->length &&
        (!length || !memcmp(old->bytes + (size_t)first, bytes, length))) {
        /* All reread bytes still agree with the known image. Keep that
         * image until a complete fresh span supersedes it. */
        source_t source = !start && stop == size ? OBSERVED_RANGE : REPLACED;
        if (!stage_version(files, range->path, model, source, file, 0, old->bytes, old->length)) return 0;
    } else {
        source_t source = (!start && stop == size) ||
            (same && (old->source == OBSERVED_RANGE || old->source == REVIEWED)) ? OBSERVED_RANGE : NEEDS_READ;
        if (!stage_version(files, range->path, model, source, file, start, NULL, (size_t)(stop - start))) return 0;
        if (join) memcpy(files->candidate->bytes + (size_t)(old->first - start), prior,
                         (size_t)(old->end - old->first));
        if (length) memcpy(files->candidate->bytes + (size_t)(first - start), bytes, length);
    }
    files->candidate->first = start;
    files->candidate->end = stop;
    return 1;
}

static void discard_version(mu_files_t *files, version_t **slot)
{
    version_t *old = *slot;
    *slot = old->next;
    files->version_bytes -= sizeof(*old) + old->length;
    free(old);
}

static void settle_version(mu_files_t *files, int publish)
{
    version_t *v = files->candidate;
    if (!v) return;
    files->candidate = NULL;
    if (publish) {
        version_t **slot = version_slot(files, v->path);
        if (*slot) discard_version(files, slot);
        while (*slot) slot = &(*slot)->next;
        v->next = NULL;
        *slot = v;
        files->version_bytes += sizeof(*v) + v->length;
        /* Only an overwrite relies on this history. Keep reads and exact
         * edits available under pressure, but never treat a missing entry
         * as a first encounter after any eviction. */
        while (files->version_bytes > MU_LOCAL_VERSION_CAP) {
            discard_version(files, &files->versions);
            files->versions_recycled = 1;
        }
    } else free(v);
}

void mu_files_finish_read(mu_files_t *files, mu_action_status_t status)
{
    settle_version(files, status == MU_ACTION_OK ||
        (files->candidate && files->candidate->source == OBSERVED_ABSENT));
}

static int read_range(reader_t *r, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    range_t range;
    struct stat before, after;
    unsigned char content[MU_READ_RANGE_CAP + 1u];
    size_t used = 0, limit, length, encoded_size, read_version = 0;
    int fd = -1, readable;
    const char *cleanup = "none";
    char size_field[64] = "";
    read_failure_t failure = {"read_arguments", "Cannot parse read_file arguments."};
    void *memory = NULL;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *encoded;
    *out = (mu_tool_output_t){ request->id, MU_ACTION_ERROR, {NULL, 0} };
    if (!parse(&request->data.action.action, &range)) goto done;
    failure = (read_failure_t){"read_cancelled", "Read cancelled."};
    if (stopped(cancel)) goto done;
    failure = (read_failure_t){"read_open",
        "Check the relative path. Only regular, single-link files inside the workspace are readable."};
    fd = beneath(r->root, range.path, 0);
    if (fd == -1 && errno == ENOENT && !stage_version(r, range.path, request->data.action.model_request_id,
        OBSERVED_ABSENT, NULL, 0, NULL, 0))
        failure = (read_failure_t){"read_resource", "Cannot retain the absent write target."};
    if (fd == MU_FD_CLOSE_FAILED) cleanup = "directory_close";
    if (fd == MU_FILE_CLOSE_FAILED) cleanup = "file_close";
    /* Use only the inspected leaf. A second path lookup could classify a
     * replacement, or follow a link that the original request rejected. */
    if (fd >= 0 && fstat(fd, &before) != 0) goto done;
    if (fd == MU_FILE_DIRECTORY || (fd >= 0 && S_ISDIR(before.st_mode))) {
        failure = (read_failure_t){"read_directory",
            "This path is a directory. Choose a regular file. "
            "If available, use find_paths with this directory and pattern * to list entries."};
        goto done;
    }
    if (fd < 0 || !S_ISREG(before.st_mode) || before.st_nlink != 1 || before.st_size < 0) goto done;
#ifdef __APPLE__
    failure = (read_failure_t){"read_open", "cannot duplicate inspected file"};
#else
    failure = (read_failure_t){"read_open", "cannot reopen inspected file; /proc/self/fd is required"};
#endif
    readable = readable_file(fd);
    if (close(fd) != 0) {
        fd = -1;
        if (readable >= 0) {
            (void)close(readable);
            failure = (read_failure_t){"read_close", "file close failed"};
        }
        cleanup = "file_close"; goto done;
    }
    fd = readable;
    if (fd < 0) goto done;
    /* An out-of-range offset still needs the same permission and identity
     * checks. O_PATH alone cannot authorize disclosing a file size. */
    while (range.offset <= (uint64_t)before.st_size && used < range.length + 1) {
        ssize_t count;
        failure = (read_failure_t){"read_cancelled", "Read cancelled."};
        if (stopped(cancel)) goto done;
        failure = (read_failure_t){"read_io", "File read failed."};
        if (range.offset > (uint64_t)INT64_MAX - used) goto done;
        count = pread(fd, content + used, range.length + 1 - used, (off_t)(range.offset + used));
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) goto done;
        if (count == 0) break;
        used += (size_t)count;
    }
    failure = (read_failure_t){"read_io", "Cannot recheck the file after reading."};
    if (fstat(fd, &after) != 0) goto done;
    failure = (read_failure_t){"read_changed", "File changed during read. Discard stale offsets."};
    if (!mu_local_same_file(&before, &after)) goto done;
    if (range.offset > (uint64_t)after.st_size) {
        int n = snprintf(size_field, sizeof(size_field), ",\"size_bytes\":%llu", (unsigned long long)after.st_size);
        failure = (read_failure_t){"read_offset", "Use a byte offset no greater than size_bytes."};
        if (n < 0 || (size_t)n >= sizeof(size_field)) {
            size_field[0] = 0;
            failure = (read_failure_t){"read_resource", "Cannot encode the file size."};
        }
        goto done;
    }
    failure = (read_failure_t){"read_close", "file close failed"};
    if (close(fd) != 0) { fd = -1; cleanup = "file_close"; goto done; }
    fd = -1;
    limit = used > range.length ? range.length : used;
    length = text_prefix(content, limit, used > limit ? (uint64_t)after.st_size - range.offset : limit);
    if (limit && !length) {
        failure = memchr(content, 0, limit) ?
            (read_failure_t){"read_nul", "Range contains NUL. For binary data use an authorized format-aware reader or report the limitation."} :
            (read_failure_t){"read_utf8", "Range is not valid UTF-8. Check both byte boundaries and the file encoding."};
        goto done;
    }
    /* Do not revoke an earlier observation merely by confirming the same
     * file a second time. After replacement or eviction never revive an ID. */
    if (r->declare_inputs && !range.offset && length == (uint64_t)after.st_size) {
        const version_t *prior = *version_slot(r, range.path);
        read_version = request->id;
        if (prior && prior->source == OBSERVED_RANGE && prior->read_version && prior->length == length &&
            mu_local_same_file(&prior->file, &after) && (!length || !memcmp(prior->bytes, content, length)))
            read_version = prior->read_version;
    }
    failure = (read_failure_t){"read_resource", "Cannot allocate or encode the read result."};
    memory = malloc(WRITE_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, WRITE_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "path", range.path) ||
        !yyjson_mut_obj_add_uint(doc, root, "offset", range.offset) ||
        !yyjson_mut_obj_add_uint(doc, root, "bytes", length) ||
        (read_version && !yyjson_mut_obj_add_uint(doc, root, "read_version", read_version)) ||
        !yyjson_mut_obj_add_bool(doc, root, "more", used > length) ||
        !yyjson_mut_obj_add_strn(doc, root, "content", (const char *)content, length) ||
        (used > length && !yyjson_mut_obj_add_uint(doc, root, "next_offset", range.offset + length))) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &encoded_size, NULL);
    if (!encoded || encoded_size > sizeof(r->output)) goto done;
    if (!stage_read(r, &range, request->data.action.model_request_id, &after, content, length)) {
        failure = (read_failure_t){"read_resource", "Cannot retain the read version for overwrite review."};
        goto done;
    }
    if (r->candidate) r->candidate->read_version = read_version;
    memcpy(r->output, encoded, encoded_size);
    out->status = MU_ACTION_OK;
    out->output = (mu_bytes_t){ (const unsigned char *)r->output, encoded_size };
done:
    if (fd >= 0 && close(fd) != 0) cleanup = "file_close";
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    if (out->status == MU_ACTION_ERROR) {
        /* Keep diagnostics available even on allocation failure. Only fixed,
         * JSON-safe literals and a checked decimal size enter these fields. */
        int n = snprintf(r->output, sizeof(r->output),
            "{\"code\":\"%s\",\"error\":\"%s\",\"cleanup_error\":\"%s\"%s}",
            failure.code, failure.message, cleanup, size_field);
        if (n < 0 || (size_t)n >= sizeof(r->output)) return 1;
        out->output = (mu_bytes_t){ (const unsigned char *)r->output, (size_t)n };
    }
    return 0;
}
static void release_review(review_t *review)
{
    free(review->arguments);
    free(review->bytes);
    *review = (review_t){0};
}
int mu_files_close(mu_files_t *r)
{
    release_review(&r->review);
    settle_version(r, 0);
    while (r->versions) discard_version(r, &r->versions);
    if (r->pending_directory >= 0) {
        int rc;
        if (r->pending_name[0] != 0 && unlinkat(r->pending_directory, r->pending_name, 0) != 0 && errno != ENOENT) return 1;
        r->pending_name[0] = 0;
        rc = close(r->pending_directory);
        r->pending_directory = -1;
        if (rc != 0) return 1;
    }
    /* Linux close consumes the descriptor even on a late I/O error. Preserve a
     * closeable owner rather than retrying the descriptor number after reuse.
     */
    if (r->root >= 0) {
        int rc = close(r->root);
        r->root = -1;
        if (rc != 0) return 1;
    }
    free(r);
    return 0;
}
int mu_files_directory(mu_files_t *files, const char *relative)
{
    /* A dup would share the root directory cursor with later enumerations. */
    if (strcmp(relative, ".") == 0) return openat(files->root, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    return beneath(files->root, relative, 1);
}

typedef struct {
    mu_json_t json;
    const char *path, *old_text, *new_text;
    int overwrite;
    size_t input_count;
    struct { const char *path; size_t version; } inputs[MU_LOCAL_OUTPUT_CAP / MU_READ_RANGE_CAP];
} mutation_t;

static int mutation_parse(mu_files_t *files, const mu_action_t *action, mu_local_operation_t operation, mutation_t *m)
{
    yyjson_val *root, *overwrite;
    if (operation != MU_LOCAL_WRITE && operation != MU_LOCAL_EDIT) return 0;
    if (!mu_json_read(&m->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(m->json.doc);
    if (!mu_json_object(root) || yyjson_obj_size(root) != (files->declare_inputs ? 4u : 3u)) return 0;
    m->path = mu_json_string(yyjson_obj_get(root, "path"));
    if (m->path == NULL || strlen(m->path) >= PATH_CAP || !mu_local_path(m->path)) return 0;
    if (files->declare_inputs) {
        yyjson_val *list = yyjson_obj_get(root, "depends_on"), *item;
        size_t i, n;
        if (!yyjson_is_arr(list) || yyjson_arr_size(list) > sizeof(m->inputs)/sizeof(*m->inputs)) return 0;
        yyjson_arr_foreach(list, i, n, item) {
            const char *path;
            yyjson_val *id;
            if (!mu_json_object(item) || yyjson_obj_size(item) != 2) return 0;
            id = yyjson_obj_get(item, "read_version");
            if (!yyjson_is_uint(id) || !yyjson_get_uint(id) || yyjson_get_uint(id) > (size_t)-1) return 0;
            path = mu_json_string(yyjson_obj_get(item, "path"));
            if (!path || strlen(path) >= PATH_CAP || !mu_local_path(path) || !strcmp(path, m->path)) return 0;
            for (size_t j = 0; j < i; ++j) if (!strcmp(path, m->inputs[j].path)) return 0;
            m->inputs[i].path = path;
            m->inputs[i].version = (size_t)yyjson_get_uint(id);
            ++m->input_count;
        }
    }
    if (operation == MU_LOCAL_WRITE) {
        m->new_text = mu_json_string(yyjson_obj_get(root, "content"));
        overwrite = yyjson_obj_get(root, "overwrite");
        if (!yyjson_is_bool(overwrite)) return 0;
        m->overwrite = yyjson_get_bool(overwrite);
    } else {
        m->old_text = mu_json_string(yyjson_obj_get(root, "old_text"));
        m->new_text = mu_json_string(yyjson_obj_get(root, "new_text"));
        if (m->old_text == NULL || *m->old_text == 0) return 0;
        m->overwrite = 1;
    }
    return m->new_text != NULL;
}

int mu_files_validate(mu_files_t *files, const mu_action_t *action, mu_local_operation_t operation)
{
    mutation_t m = {0};
    range_t range;
    int valid;
    if (operation == MU_LOCAL_READ) return parse(action, &range) ? 0 : 1;
    if (operation == MU_LOCAL_FIND || operation == MU_LOCAL_SEARCH) return mu_discovery_validate(operation, action);
    valid = mutation_parse(files, action, operation, &m);
    mu_json_close(&m.json);
    return valid ? 0 : 1;
}

int mu_local_same_file(const struct stat *a, const struct stat *b)
{
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino && a->st_size == b->st_size &&
        a->st_mode == b->st_mode && a->st_uid == b->st_uid && a->st_gid == b->st_gid && a->st_nlink == b->st_nlink &&
#ifdef __APPLE__
        a->st_mtimespec.tv_sec == b->st_mtimespec.tv_sec && a->st_mtimespec.tv_nsec == b->st_mtimespec.tv_nsec &&
        a->st_ctimespec.tv_sec == b->st_ctimespec.tv_sec && a->st_ctimespec.tv_nsec == b->st_ctimespec.tv_nsec;
#else
        a->st_mtim.tv_sec == b->st_mtim.tv_sec && a->st_mtim.tv_nsec == b->st_mtim.tv_nsec &&
        a->st_ctim.tv_sec == b->st_ctim.tv_sec && a->st_ctim.tv_nsec == b->st_ctim.tv_nsec;
#endif
}

static mu_text_result_t snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error)
{
    int fd;
    struct stat after;
    size_t used = 0, capacity = (size_t)before->st_size + 1;
    mu_text_result_t result = MU_TEXT_ERROR;
#ifdef __APPLE__
    *error = "Cannot duplicate inspected workspace file";
#else
    *error = "Cannot reopen workspace file; /proc/self/fd is required";
#endif
    fd = readable_file(inspected);
    if (fd < 0) return errno == EACCES || errno == EPERM ? MU_TEXT_SKIP : MU_TEXT_ERROR;
    while (used < capacity) {
        ssize_t got;
        size_t chunk = capacity - used;
        if (chunk > 4096) chunk = 4096;
        *error = "Workspace file read cancelled";
        if (stopped(cancel)) { result = MU_TEXT_CANCELLED; goto done; }
        *error = "Workspace file read failed";
        got = read(fd, buffer + used, chunk);
        if (got < 0 && errno == EINTR) continue;
        if (got < 0) goto done;
        if (got == 0) break;
        used += (size_t)got;
    }
    *error = "Workspace file changed during read";
    if (used != (uint64_t)before->st_size || fstat(fd, &after) != 0 || !mu_local_same_file(before, &after)) goto done;
    *error = "Workspace file read cancelled";
    if (stopped(cancel)) { result = MU_TEXT_CANCELLED; goto done; }
    result = MU_TEXT_OK; *error = NULL;
done:
    /* Linux consumes close's fd even on an I/O error. Never retry a numeric fd,
     * and never turn failed cleanup into optional absence or cancellation. */
    if (fd >= 0 && close(fd) != 0) { result = MU_TEXT_CLOSE_FAILED; *error = "Workspace file close failed"; }
    if (result == MU_TEXT_OK) buffer[used] = 0;
    return result;
}

static int mutation_parent(mu_files_t *files, const char *name, char path[PATH_CAP], char **leaf)
{
    char *slash;
    strcpy(path, name);
    slash = strrchr(path, '/');
    if (!slash) {
        *leaf = path;
        return fcntl(files->root, F_DUPFD_CLOEXEC, 3);
    }
    *slash = 0;
    *leaf = slash + 1;
    return beneath(files->root, path, 1);
}

void mu_files_require_review(mu_files_t *files, int declare_inputs)
{
    files->require_review = 1;
    files->declare_inputs = declare_inputs;
}

static int same_request(const review_t *review, const mu_request_t *request)
{
    const mu_action_t *a = &request->data.action.action;
    return review->arguments && review->request == request->id &&
        review->model == request->data.action.model_request_id && review->action == a->id &&
        review->argument_size == a->arguments.size &&
        !memcmp(review->arguments, a->arguments.data, a->arguments.size);
}

static int same_target(const review_t *review, const struct stat *dir, const struct stat *file, const char *bytes)
{
    if (review->directory.device != (uintmax_t)dir->st_dev || review->directory.inode != (uintmax_t)dir->st_ino)
        return 0;
    if (!file || !review->bytes) return !file && !review->bytes;
    return mu_local_same_file(&review->file, file) && !memcmp(review->bytes, bytes, (size_t)file->st_size);
}

static int version_matches(const version_t *v, const struct stat *file, const char *bytes)
{
    size_t offset = 0;
    if (!v || v->source == NEEDS_READ) return 0;
    if (v->source == OBSERVED_ABSENT) return !file;
    if (!file) return 0;
    if (v->source == OBSERVED_RANGE || v->source == REVIEWED) {
        if (!mu_local_same_file(&v->file, file) || v->first > (uint64_t)file->st_size ||
            v->length > (uint64_t)file->st_size - v->first) return 0;
        offset = (size_t)v->first;
    } else if ((uint64_t)file->st_size != v->length) return 0;
    return !v->length || !memcmp(v->bytes, bytes + offset, v->length);
}

static const char *check_version(mu_files_t *files, const char *path, size_t model,
                                 const struct stat *file, const char *bytes)
{
    static const char changed[] = "Write target changed since observation. Read the entire file before proposing an overwrite.";
    const version_t *v = *version_slot(files, path);
    if (!v) return files->versions_recycled ?
        "Earlier write evidence exceeded capacity. Read the entire file before proposing an overwrite." : NULL;
    if (model && v->model == model)
        return "An earlier action in this batch observed or changed this target. Review its result before overwriting.";
    if (v->source == NEEDS_READ)
        return "Unverified file contents. Read the entire file before proposing an overwrite.";
    return version_matches(v, file, bytes) ? NULL : changed;
}

/* A dependency must name an existing complete observation. In particular,
 * this is never permission to inspect an arbitrary additional file. */
static const char *check_inputs(mu_files_t *files, const mutation_t *m, size_t model, const mu_cancel_t *cancel)
{
    char bytes[MU_READ_RANGE_CAP + 1u];
    for (size_t i = 0; i < m->input_count; ++i) {
        const version_t *v = *version_slot(files, m->inputs[i].path);
        const char *error = "A declared input changed. Read it again and reconsider the proposal.";
        struct stat now;
        int fd;
        if (!v || v->source != OBSERVED_RANGE || !model || v->model == model ||
            v->first != 0 || v->length > MU_READ_RANGE_CAP || (uint64_t)v->file.st_size != v->length)
            return "Each declared input requires an earlier complete read_file in this task.";
        if (v->read_version != m->inputs[i].version)
            return "A declared input version is outdated or mismatched. Read it again before deciding.";
        if (stopped(cancel)) return "Input review cancelled";
        fd = beneath(files->root, v->path, 0);
        if (fd == MU_FILE_CLOSE_FAILED || fd == MU_FD_CLOSE_FAILED) return "Input review close failed";
        if (fd < 0) return "Cannot inspect declared input";
        if (!fstat(fd, &now) && mu_local_same_file(&v->file, &now)) {
            if (snapshot(fd, &now, cancel, bytes, &error) == MU_TEXT_OK)
                error = v->length && memcmp(bytes, v->bytes, v->length) ? "The declared input bytes changed." : NULL;
        }
        if (close(fd)) return "Input review close failed";
        if (error) return error;
    }
    return NULL;
}

const char *mu_files_review(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request, const mu_cancel_t *cancel)
{
    static const char changed[] = "Write target changed during approval. Read the entire file before proposing an overwrite.";
    const char *error = "Cannot inspect the write target for approval";
    const mu_action_t *action = &request->data.action.action;
    review_t *review = &files->review;
    mutation_t m = {0};
    struct stat dir, file;
    char path[PATH_CAP], *leaf, *bytes = NULL;
    int parent = -1, target = -1, pin = 0;
    if (!files->require_review) return NULL;
    /* A denial need not reach execute. Never borrow across callbacks, or
     * carry an abandoned proposal into a later request. */
    if (review->request != request->id) release_review(review);
    if (!mutation_parse(files, action, operation, &m)) goto done;
    pin = operation == MU_LOCAL_WRITE && m.overwrite;
    error = check_inputs(files, &m, request->data.action.model_request_id, cancel);
    if (error || (!pin && !m.input_count)) goto done;
    if (!pin) goto bind;
    error = "Cannot inspect the write target for approval";
    if (stopped(cancel)) { error = "Write review cancelled"; goto done; }
    parent = mutation_parent(files, m.path, path, &leaf);
    if (parent == MU_FD_CLOSE_FAILED) error = "Write review directory close failed";
    if (parent < 0 || fstat(parent, &dir)) goto done;
    target = mu_local_inspect(parent, leaf);
    if (target < 0) {
        if (target == MU_FILE_CLOSE_FAILED) { error = "Write review file close failed"; goto done; }
        if (errno != ENOENT) goto done;
    } else {
        if (fstat(target, &file) || !S_ISREG(file.st_mode) || file.st_nlink != 1 || file.st_size < 0) goto done;
        error = "Write review file exceeds capacity";
        if ((uint64_t)file.st_size > MU_LOCAL_FILE_CAP) goto done;
        error = "Cannot allocate write review";
        if (!(bytes = malloc((size_t)file.st_size + 1))) goto done;
        if (snapshot(target, &file, cancel, bytes, &error) != MU_TEXT_OK) goto done;
    }
bind:
    if (review->arguments) {
        error = changed;
        if (review->approved || !same_request(review, request) ||
            (pin && !same_target(review, &dir, bytes ? &file : NULL, bytes))) goto done;
        review->approved = 1;
    } else {
        unsigned char *arguments;
        if (pin) error = check_version(files, m.path, request->data.action.model_request_id,
                              bytes ? &file : NULL, bytes);
        if (error) goto done;
        arguments = malloc(action->arguments.size);
        error = "Cannot allocate write review";
        if (!arguments) goto done;
        memcpy(arguments, action->arguments.data, action->arguments.size);
        review->arguments = arguments;
        /* A first, blind approval is still bound to the inspected file.
         * Keep this constraint beyond rejection or a failed install. It
         * gives no new read result to the model or a subsequent edit. */
        if (pin && !*version_slot(files, m.path)) {
            if (!stage_version(files, m.path, 0, bytes ? REVIEWED : OBSERVED_ABSENT,
                               bytes ? &file : NULL, 0, bytes, bytes ? (size_t)file.st_size : 0)) goto done;
            settle_version(files, 1);
        }
        review->argument_size = action->arguments.size;
        review->request = request->id;
        review->model = request->data.action.model_request_id;
        review->action = action->id;
        if (pin) review->directory = (mu_workspace_id_t){dir.st_dev, dir.st_ino};
        if (bytes) review->file = file;
        review->bytes = bytes;
        bytes = NULL;
    }
    error = NULL;
done:
    if (target >= 0 && close(target)) error = "Write review file close failed";
    if (parent >= 0 && close(parent)) error = "Write review directory close failed";
    if (error || (!pin && !m.input_count)) release_review(review);
    free(bytes);
    mu_json_close(&m.json);
    return error;
}

mu_text_result_t mu_local_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error)
{
    mu_text_result_t result = snapshot(inspected, before, cancel, buffer, error);
    if (result == MU_TEXT_OK && !mu_local_text((const unsigned char *)buffer, (size_t)before->st_size)) {
        *error = "Workspace file is not NUL-free UTF-8";
        return MU_TEXT_SKIP;
    }
    return result;
}

mu_workspace_result_t mu_workspace_read_bytes(const char *workspace, const mu_workspace_id_t *expected,
    const char *path, const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size,
    mu_workspace_id_t *opened, const char **error)
{
    int root = -1, inspected = -1;
    struct stat before;
    mu_workspace_result_t result = MU_WORKSPACE_ERROR;
    *size = 0; *error = "Invalid workspace file configuration";
    if (buffer == NULL || capacity == 0 || path == NULL || strlen(path) >= PATH_CAP || !mu_local_path(path)) return result;
    *error = "Workspace file read cancelled";
    if (stopped(cancel)) return MU_WORKSPACE_CANCELLED;
    *error = expected ? "Workspace changed or inaccessible" : "Cannot open workspace directory";
    root = open_workspace(workspace, expected, opened);
    if (root < 0) goto done;
    /* Darwin rejects unsuitable files during inspection (EINVAL).
     * Linux can inspect the same objects and reject them below. */
    *error = "Workspace file requires a regular single-link file";
    inspected = beneath(root, path, 0);
    if (inspected < 0) {
        if (errno == ENOENT) { result = MU_WORKSPACE_MISSING; *error = NULL; }
        else if (errno != EINVAL) *error = "Cannot inspect workspace file";
        goto done;
    }
    if (fstat(inspected, &before) != 0 || !S_ISREG(before.st_mode) || before.st_nlink != 1 || before.st_size < 0) goto done;
    *error = "Workspace file exceeds capacity; not truncated";
    if ((uint64_t)before.st_size >= capacity) goto done;
    switch (snapshot(inspected, &before, cancel, buffer, error)) {
    case MU_TEXT_OK: result = MU_WORKSPACE_OK; break;
    case MU_TEXT_CANCELLED: result = MU_WORKSPACE_CANCELLED; break;
    default: break;
    }
done:
    if (inspected >= 0 && close(inspected) != 0) { result = MU_WORKSPACE_ERROR; *error = "Workspace file close failed"; }
    if (root >= 0 && close(root) != 0) { result = MU_WORKSPACE_ERROR; *error = "Workspace directory close failed"; }
    if (result == MU_WORKSPACE_OK) *size = (size_t)before.st_size;
    return result;
}

mu_workspace_result_t mu_workspace_read_text(const char *workspace, const mu_workspace_id_t *expected,
    const char *path, const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size,
    mu_workspace_id_t *opened, const char **error)
{
    mu_workspace_result_t result = mu_workspace_read_bytes(workspace, expected, path, cancel, buffer, capacity, size, opened, error);
    if (result == MU_WORKSPACE_OK && !mu_local_text((const unsigned char *)buffer, *size)) {
        *size = 0;
        *error = "Workspace file is not NUL-free UTF-8";
        return MU_WORKSPACE_ERROR;
    }
    return result;
}

static size_t preview_size(const char *s, size_t size)
{
    size_t n = size > PREVIEW_CAP ? PREVIEW_CAP : size;
    while (n && n < size && mu_continuation(s[n])) --n;
    return n;
}

/* All fallible result allocation/encoding precedes mutation. After rename only
 * bounded scalar facts and this pre-encoded change object are concatenated. */
static char *change_json(const char *path, const char *before, size_t before_size,
                         const char *after, size_t after_size)
{
    void *memory = malloc(WRITE_POOL);
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *encoded, *copy = NULL;
    size_t n, a, b, start = 0, tail = 0;
    /* Fit small files whole. For larger ones, trim only shared bytes, so a
     * late change cannot disappear behind two identical file prefixes. */
    if (before_size > PREVIEW_CAP || after_size > PREVIEW_CAP) {
        size_t shorter = before_size < after_size ? before_size : after_size;
        while (start < shorter && before[start] == after[start]) ++start;
        while (tail < shorter - start && before[before_size - 1 - tail] == after[after_size - 1 - tail]) ++tail;
        /* The retained margin exceeds a UTF-8 scalar. Adjustments stay
         * inside the common bytes and therefore apply to both versions. */
        start = start > MU_SNIPPET_CONTEXT ? start - MU_SNIPPET_CONTEXT : 0;
        tail = tail > MU_SNIPPET_CONTEXT ? tail - MU_SNIPPET_CONTEXT : 0;
        while (start && mu_continuation(before[start])) ++start;
        while (tail && mu_continuation(before[before_size - tail])) ++tail;
    }
    a = preview_size(before + start, before_size - start - tail);
    b = preview_size(after + start, after_size - start - tail);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, WRITE_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "path", path) ||
        !yyjson_mut_obj_add_uint(doc, root, "before_bytes", before_size) ||
        !yyjson_mut_obj_add_uint(doc, root, "after_bytes", after_size) ||
        (start && !yyjson_mut_obj_add_uint(doc, root, "preview_offset", start)) ||
        !yyjson_mut_obj_add_strn(doc, root, "before_preview", before + start, a) ||
        !yyjson_mut_obj_add_strn(doc, root, "after_preview", after + start, b) ||
        !yyjson_mut_obj_add_bool(doc, root, "preview_truncated", a < before_size || b < after_size)) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
    /* Reserve the envelope before any replacement. Fixed error names,
     * booleans and the optional verdict with a 64-bit request fit together. */
    if (encoded == NULL || n > MU_LOCAL_OUTPUT_CAP - 256u) goto done;
    copy = malloc(n + 1);
    if (copy != NULL) memcpy(copy, encoded, n + 1);
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    return copy;
}

/* Longest pattern prefix still matching after one more byte (KMP). */
static uint32_t advance_prefix(const char *pattern, const uint32_t *prefix, uint32_t matched, char byte)
{
    while (matched && pattern[matched] != byte) matched = prefix[matched - 1];
    if (pattern[matched] == byte) ++matched;
    return matched;
}

static const char *edit_text(const mutation_t *m, const char *old, size_t old_size,
                             void *scratch, size_t *new_size, const mu_cancel_t *cancel)
{
    enum { DIRECT_BYTES = 64 };
    const char *pattern = m->old_text;
    size_t length = strlen(pattern), replacement = strlen(m->new_text), i, start, position = old_size;
    size_t head = length;
    int compared = 0;
    char *next = scratch;
    if (length > old_size) return "no_match";
    /* Short edits and isolated matches need no table. The parser rejects
     * empty patterns, so both ends of the direct comparison are in range. */
    if (length > DIRECT_BYTES && length <= MU_LOCAL_FILE_CAP / sizeof(uint32_t)) head = DIRECT_BYTES;
    for (start = 0; start <= old_size - length; ++start) {
        if (stopped(cancel)) return "cancelled";
        if (old[start] != pattern[0] || old[start + head - 1] != pattern[head - 1]) continue;
        if (memcmp(old + start, pattern, head)) continue;
        if (head < length) {
            if (compared) break;
            compared = 1;
            if (memcmp(old + start + head, pattern + head, length - head)) continue;
        }
        if (position != old_size) return "multiple_matches";
        position = start;
    }
    if (start <= old_size - length) {
        /* A second matching prefix justifies building the KMP failure table.
         * Use the unfilled malloc buffer. Resume at the untested start, even
         * if it overlaps a hit. */
        uint32_t *prefix = scratch, matched = 0;
        prefix[0] = 0;
        for (i = 1; i < length; ++i) {
            if (stopped(cancel)) return "cancelled";
            prefix[i] = advance_prefix(pattern, prefix, prefix[i - 1], pattern[i]);
        }
        for (i = start; i < old_size; ++i) {
            if (stopped(cancel)) return "cancelled";
            matched = advance_prefix(pattern, prefix, matched, old[i]);
            if (matched != length) continue;
            if (position != old_size) return "multiple_matches";
            position = i + 1 - length;
            matched = prefix[matched - 1]; /* Count overlapping occurrences. */
        }
    }
    if (position == old_size) return "no_match";
    if (replacement > MU_LOCAL_FILE_CAP - (old_size - length)) return "file_capacity";
    *new_size = old_size - length + replacement;
    memcpy(next, old, position);
    memcpy(next + position, m->new_text, replacement);
    memcpy(next + position + replacement, old + position + length, old_size - position - length);
    return NULL;
}

static int plain_metadata(int fd)
{
#ifdef __APPLE__
    /* Darwin ACLs are separate from extended attributes. Refuse either,
     * including permissions inherited by a freshly created temporary. */
    acl_t acl;
    if (flistxattr(fd, NULL, 0, 0) != 0) return 0;
    acl = acl_get_fd(fd);
    if (acl == NULL) return errno == ENOENT;
    (void)acl_free(acl);
    return 0;
#else
    return flistxattr(fd, NULL, 0) == 0;
#endif
}

static int create_temporary(int parent, char temporary[64])
{
    char path[96];
    int n, fd;
#ifdef __APPLE__
    n = snprintf(path, sizeof(path), ".mu-write-%08x%08x", arc4random(), arc4random());
    if (n < 0 || n >= 64) return -1;
    fd = openat(parent, path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd >= 0) strcpy(temporary, path);
#else
    n = snprintf(path, sizeof(path), "/proc/self/fd/%d/.mu-write-XXXXXX", parent);
    if (n < 0 || (size_t)n >= sizeof(path)) return -1;
    fd = mkostemp(path, O_CLOEXEC);
    if (fd >= 0) strcpy(temporary, strrchr(path, '/') + 1);
#endif
    return fd;
}

static int mutate(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                   const mu_cancel_t *cancel, mu_tool_output_t *out, mu_changes_t *changes,
                   const mu_install_t *install)
{
    mutation_t m = {0};
    char path[PATH_CAP], *leaf, *old = NULL, *next = NULL, *change = NULL;
    char temporary[64] = "", feedback[96] = "";
    const char *error = "invalid_arguments", *cleanup_error = NULL;
    int parent = -1, inspected = -1, fd = -1, temp = -1, exists = 0, applied = 0, durable = 0, n;
    struct stat before, after;
    size_t old_size = 0, new_size = 0, used = 0;
    *out = (mu_tool_output_t){ request->id, MU_ACTION_ERROR, {NULL, 0} };
    if (install) {
        m.path = install->path;
        m.overwrite = install->expected != NULL;
        m.new_text = install->replacement;
        if (strlen(m.path) >= PATH_CAP || !mu_local_path(m.path) ||
            !mu_local_text((const unsigned char *)m.new_text, strlen(m.new_text))) goto done;
    } else if (!mutation_parse(files, &request->data.action.action, operation, &m)) goto done;
    if (!install && files->require_review && (m.input_count || (operation == MU_LOCAL_WRITE && m.overwrite))) {
        error = "missing_write_review";
        if (!files->review.approved || !same_request(&files->review, request)) goto done;
    }
    error = "previous_temporary_cleanup_pending";
    if (files->pending_directory >= 0) goto done;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "allocation";
    old = malloc(MU_LOCAL_FILE_CAP + 1u); next = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (old == NULL || next == NULL) goto done;
    parent = mutation_parent(files, m.path, path, &leaf);
    error = "parent_directory";
    if (parent == MU_FD_CLOSE_FAILED) cleanup_error = "directory_close";
    if (parent < 0) goto done;
    error = "target_type_or_permissions";
    inspected = mu_local_inspect(parent, leaf);
    if (inspected == MU_FILE_CLOSE_FAILED) cleanup_error = "file_close";
    if (inspected < 0) {
        if (errno != ENOENT || operation == MU_LOCAL_EDIT) goto done;
    } else {
        exists = 1;
        if (!m.overwrite) { error = "already_exists"; goto done; }
        if (fstat(inspected, &before) != 0 || !S_ISREG(before.st_mode) || before.st_nlink != 1 ||
            before.st_uid != geteuid() || !(before.st_mode & S_IWUSR) || (before.st_mode & 07000) != 0 || before.st_size < 0) goto done;
        error = "file_capacity";
        if ((uint64_t)before.st_size > MU_LOCAL_FILE_CAP) goto done;
        error = "reopen_inspected_file";
        if ((fd = readable_file(inspected)) < 0) goto done;
        error = "extended_attributes_unsupported";
        if (!plain_metadata(fd)) goto done;
        old_size = (size_t)before.st_size;
        while (used < old_size + 1) {
            ssize_t got;
            error = "cancelled";
            if (stopped(cancel)) goto done;
            error = "read";
            got = pread(fd, old + used, old_size + 1 - used, (off_t)used);
            if (got < 0 && errno == EINTR) continue;
            if (got < 0) goto done;
            if (got == 0) break;
            used += (size_t)got;
        }
        error = "target_changed";
        if (used != old_size || fstat(fd, &after) != 0 || !mu_local_same_file(&before, &after)) goto done;
    }
    old[old_size] = 0;
    if (!install && operation == MU_LOCAL_WRITE && m.overwrite && files->require_review) {
        struct stat dir;
        error = "reviewed_target_changed";
        if (fstat(parent, &dir) || !same_target(&files->review, &dir, exists ? &before : NULL, old)) goto done;
    }
    /* Recheck the reviewed preimage on the very descriptor used by the
     * replacement path. A separate preflight read cannot establish this. */
    if (install && install->expected &&
        (!exists || strlen(install->expected) != old_size || memcmp(old,install->expected,old_size))) {
        error = "reviewed_target_changed";
        goto done;
    }
    error = "binary_or_invalid_utf8";
    if (!mu_local_text((const unsigned char *)old, old_size)) goto done;
    if (operation == MU_LOCAL_WRITE) {
        new_size = strlen(m.new_text);
        error = "file_capacity";
        if (new_size > MU_LOCAL_FILE_CAP) goto done;
        memcpy(next, m.new_text, new_size);
    } else {
        error = edit_text(&m, old, old_size, next, &new_size, cancel);
        if (error) goto done;
    }
    next[new_size] = 0;
    error = "result_capacity";
    change = change_json(m.path, old, old_size, next, new_size);
    if (change == NULL) goto done;
    if (exists && new_size == old_size && memcmp(old, next, old_size) == 0) { error = NULL; goto done; }
    if (!install && files->require_review) {
        /* An exact edit may preserve user changes outside its match, even
         * outside the reported preview. Only carry a prior observation
         * forward if the original really matched it. A full write supplies
         * the whole replacement itself. */
        const version_t *prior = *version_slot(files, m.path);
        int known = operation == MU_LOCAL_WRITE ||
            (prior && prior->source != REVIEWED && version_matches(prior, &before, old));
        error = "write_version_capacity";
        if (!stage_version(files, m.path, request->data.action.model_request_id,
                           known ? REPLACED : NEEDS_READ, NULL, 0, next, known ? new_size : 0)) goto done;
    }
    error = "change_report_capacity";
    if (changes && !mu_changes_prepare(changes, m.path, exists ? old : NULL, old_size, next, new_size)) goto done;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "temporary_create";
    temp = create_temporary(parent, temporary);
    if (temp < 0) goto done;
    error = "temporary_attributes";
    if (!plain_metadata(temp) ||
        (exists && fchown(temp, (uid_t)-1, before.st_gid) != 0) ||
        fchmod(temp, exists ? before.st_mode & 0777 : 0600) != 0) goto done;
    used = 0;
    while (used < new_size) {
        ssize_t written;
        error = "cancelled";
        if (stopped(cancel)) goto done;
        error = "write";
        written = write(temp, next + used, new_size - used);
        if (written < 0 && errno == EINTR) continue;
        if (written <= 0) goto done;
        used += (size_t)written;
    }
    error = "file_sync";
    if (fsync(temp) != 0) goto done;
    error = "temporary_close";
    n = close(temp); temp = -1;
    if (n != 0) goto done;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "declared_input_recheck_failed";
    if (check_inputs(files, &m, request->data.action.model_request_id, cancel)) goto done;
    error = "target_changed";
    if (exists) {
        if (fstat(fd, &after) != 0 || !mu_local_same_file(&before, &after) ||
            fstatat(parent, leaf, &after, AT_SYMLINK_NOFOLLOW) != 0 || !mu_local_same_file(&before, &after)) goto done;
    } else if (fstatat(parent, leaf, &after, AT_SYMLINK_NOFOLLOW) == 0 || errno != ENOENT) goto done;
    /* No operation after successful rename may claim that the target is intact.
     * Exclusive creation protects new names, but replacement is not a CAS. */
    error = "replace";
    if (exists) n = renameat(parent, temporary, parent, leaf);
#ifdef __APPLE__
    else n = renameatx_np(parent, temporary, parent, leaf, RENAME_EXCL);
#else
    else n = renameat2(parent, temporary, parent, leaf, RENAME_NOREPLACE);
#endif
    if (n != 0) {
        /* EIO may follow a committed rename whose acknowledgement was lost.
         * Interruption is likewise not a reason to claim no effect or retry. */
        if (errno == EIO || errno == EINTR) applied = -1;
        goto done;
    }
    temporary[0] = 0;
    applied = 1;
    error = "directory_sync";
    if (fsync(parent) != 0) goto done;
    durable = 1;
    error = stopped(cancel) ? "cancelled_after_replace" : NULL;
done:
    /* Preserve the primary operation error while exposing cleanup failure too.
     * Linux close consumes an fd on late error; never retry its numeric value. */
    if (temp >= 0 && close(temp) != 0) cleanup_error = "temporary_close";
    if (temporary[0] != 0 && unlinkat(parent, temporary, 0) != 0 && errno != ENOENT) {
        files->pending_directory = parent; parent = -1;
        strcpy(files->pending_name, temporary);
        if (cleanup_error == NULL) cleanup_error = "temporary_cleanup";
    }
    if (fd >= 0 && close(fd) != 0 && cleanup_error == NULL) cleanup_error = "file_close";
    if (inspected >= 0 && close(inspected) != 0 && cleanup_error == NULL) cleanup_error = "file_close";
    if (parent >= 0 && close(parent) != 0 && cleanup_error == NULL) cleanup_error = "directory_close";
    if (error == NULL) error = cleanup_error;
    if (!install) settle_version(files, applied == 1);
    if (changes) mu_changes_finish(changes, request->id, applied, durable, cleanup_error != NULL);
    if (changes && change && !install) {
        const char *verdict = mu_changes_feedback(changes, m.path, applied, error != NULL, cancel);
        if (verdict) {
            n = snprintf(feedback, sizeof(feedback), ",\"check_snapshot\":{\"after_request\":%zu,\"verdict\":\"%s\"}",
                         request->id, verdict);
            if (n < 0 || (size_t)n >= sizeof(feedback)) { n = -1; goto release; }
        }
    }
    n = snprintf(files->output, sizeof(files->output),
        "{\"applied\":%s,\"durability_confirmed\":%s,\"cleanup_pending\":%s,\"error\":\"%s\",\"cleanup_error\":\"%s\",\"change\":%s%s}",
        applied < 0 ? "null" : applied ? "true" : "false", durable ? "true" : "false",
        files->pending_directory >= 0 ? "true" : "false", error == NULL ? "none" : error,
        cleanup_error == NULL ? "none" : cleanup_error, change == NULL ? "null" : change, feedback);
release:
    if (!install) release_review(&files->review);
    free(change); free(next); free(old); mu_json_close(&m.json);
    if (n < 0 || (size_t)n >= sizeof(files->output)) return 1;
    out->status = error == NULL ? MU_ACTION_OK : MU_ACTION_ERROR;
    out->output = (mu_bytes_t){ (const unsigned char *)files->output, (size_t)n };
    return 0;
}

int mu_files_install(mu_files_t *files, const mu_install_t *install, const mu_cancel_t *cancel,
                     mu_tool_output_t *out, mu_changes_t *changes)
{
    /* Request zero distinguishes a local operator transfer from a model
     * action. The change tracker still records the actual replacement. */
    return mutate(files,MU_LOCAL_WRITE,&(mu_request_t){0},cancel,out,changes,install);
}

int mu_files_execute(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                     const mu_cancel_t *cancel, mu_tool_output_t *out, mu_changes_t *changes)
{
    if (operation == MU_LOCAL_FIND || operation == MU_LOCAL_SEARCH)
        return mu_discovery_execute(files, operation, request, cancel, files->output, out);
    return operation == MU_LOCAL_READ ? read_range(files, request, cancel, out) : mutate(files, operation, request, cancel, out, changes, NULL);
}
