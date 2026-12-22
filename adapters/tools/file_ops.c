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

struct mu_files {
    int root;
    int pending_directory;
    char pending_name[64];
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

static int read_range(reader_t *r, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    range_t range;
    struct stat before, after;
    unsigned char content[MU_READ_RANGE_CAP + 1u];
    size_t used = 0, limit, length, encoded_size;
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
        "Check the relative path. Only regular, single-link files inside the workspace are readable. "
        "If available, use find_paths with directory '.' and pattern '*' for root entries "
        "or '**/NAME' for a basename. Use the returned path directly."};
    fd = beneath(r->root, range.path, 0);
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
    failure = (read_failure_t){"read_resource", "Cannot allocate or encode the read result."};
    memory = malloc(WRITE_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, WRITE_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "path", range.path) ||
        !yyjson_mut_obj_add_uint(doc, root, "offset", range.offset) ||
        !yyjson_mut_obj_add_uint(doc, root, "bytes", length) ||
        !yyjson_mut_obj_add_bool(doc, root, "more", used > length) ||
        !yyjson_mut_obj_add_strn(doc, root, "content", (const char *)content, length) ||
        (used > length && !yyjson_mut_obj_add_uint(doc, root, "next_offset", range.offset + length))) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &encoded_size, NULL);
    if (!encoded || encoded_size > sizeof(r->output)) goto done;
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
int mu_files_close(mu_files_t *r)
{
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
} mutation_t;

static int mutation_parse(const mu_action_t *action, mu_local_operation_t operation, mutation_t *m)
{
    yyjson_val *root, *overwrite;
    if (operation != MU_LOCAL_WRITE && operation != MU_LOCAL_EDIT) return 0;
    if (!mu_json_read(&m->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(m->json.doc);
    if (!mu_json_object(root) || yyjson_obj_size(root) != 3) return 0;
    m->path = mu_json_string(yyjson_obj_get(root, "path"));
    if (m->path == NULL || strlen(m->path) >= PATH_CAP || !mu_local_path(m->path)) return 0;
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

int mu_files_validate(const mu_action_t *action, mu_local_operation_t operation)
{
    mutation_t m = {0};
    range_t range;
    int valid;
    if (operation == MU_LOCAL_READ) return parse(action, &range) ? 0 : 1;
    if (operation == MU_LOCAL_FIND || operation == MU_LOCAL_SEARCH) return mu_discovery_validate(operation, action);
    valid = mutation_parse(action, operation, &m);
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
                             void *scratch, size_t *new_size, size_t conflict[2], const mu_cancel_t *cancel)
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
        if (position != old_size) goto ambiguous;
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
            start = i + 1 - length;
            if (position != old_size) goto ambiguous;
            position = start;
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
ambiguous:
    /* The second exact hit disproves uniqueness. Report both byte positions
     * in this snapshot without reading more data or choosing either hit. */
    conflict[0] = position;
    conflict[1] = start;
    return "multiple_matches";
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
    char path[PATH_CAP], *leaf, *slash, *old = NULL, *next = NULL, *change = NULL;
    char temporary[64] = "", offsets[80] = "";
    const char *detail = "";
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
    } else if (!mutation_parse(&request->data.action.action, operation, &m)) goto done;
    error = "previous_temporary_cleanup_pending";
    if (files->pending_directory >= 0) goto done;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "allocation";
    old = malloc(MU_LOCAL_FILE_CAP + 1u); next = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (old == NULL || next == NULL) goto done;
    strcpy(path, m.path);
    slash = strrchr(path, '/');
    if (slash != NULL) { *slash = 0; leaf = slash + 1; parent = beneath(files->root, path, 1); }
    else { leaf = path; parent = fcntl(files->root, F_DUPFD_CLOEXEC, 3); }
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
        size_t conflict[2] = {0};
        error = edit_text(&m, old, old_size, next, &new_size, conflict, cancel);
        if (conflict[1]) {
            n = snprintf(offsets, sizeof(offsets), ",\"first_match_offsets\":[%zu,%zu]", conflict[0], conflict[1]);
            if (n < 0 || (size_t)n >= sizeof(offsets)) error = "result_capacity";
            else detail = offsets;
        } else if (error && !strcmp(error, "no_match") && strstr(m.old_text, "\\n")) {
            /* Report the decoded argument. A literal can be intentional in
             * source code, so never unescape it again or try a second edit. */
            detail = ",\"hint\":\"old_text contains a literal backslash followed by n. "
                     "For a line break, escape it once in JSON. Try a unique fragment within one line.\"";
        }
        if (error) goto done;
    }
    next[new_size] = 0;
    error = "result_capacity";
    change = change_json(m.path, old, old_size, next, new_size);
    if (change == NULL) goto done;
    if (exists && new_size == old_size && memcmp(old, next, old_size) == 0) {
        /* Only a unique match can establish that this was a successful
         * no-op. A mismatched or ambiguous proposal keeps its own error. */
        if (operation == MU_LOCAL_EDIT)
            detail = ",\"hint\":\"No change. old_text and new_text are identical.\"";
        error = NULL;
        goto done;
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
    if (changes) mu_changes_finish(changes, request->id, applied, durable, cleanup_error != NULL);
    n = snprintf(files->output, sizeof(files->output),
        "{\"applied\":%s,\"durability_confirmed\":%s,\"cleanup_pending\":%s,\"error\":\"%s\",\"cleanup_error\":\"%s\"%s,\"change\":%s}",
        applied < 0 ? "null" : applied ? "true" : "false", durable ? "true" : "false",
        files->pending_directory >= 0 ? "true" : "false", error == NULL ? "none" : error,
        cleanup_error == NULL ? "none" : cleanup_error, detail, change == NULL ? "null" : change);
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
