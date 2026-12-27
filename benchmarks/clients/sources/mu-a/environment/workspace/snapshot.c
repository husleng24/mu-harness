#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "internal.h"
#include "content.h"
#include "target.h"
#include <limits.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define PATH_CAP MU_WORKSPACE_PATH_CAP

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

int mu_readable_file(int inspected)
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
int mu_workspace_root(const char *workspace, const mu_workspace_id_t *expected, mu_workspace_id_t *opened)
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
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
/* Validate up to limit bytes. If the file extends past the limit, the
 * caller supplies one lookahead byte. A split scalar stays entirely in
 * the next range. Reject known invalid input and zero progress. */
size_t mu_text_prefix(const unsigned char *p, size_t limit, uint64_t extent)
{
    size_t i = 0;
    if (!p || limit > extent) return 0;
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
    return mu_text_prefix(p, n, n) == n;
}

int mu_workspace_directory(mu_environment_t *files, const char *relative)
{
    /* A dup would share the root directory cursor with later enumerations. */
    if (strcmp(relative, ".") == 0) return openat(files->root, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    return beneath(files->root, relative, 1);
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

mu_text_result_t mu_binary_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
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
    fd = mu_readable_file(inspected);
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

int mu_target_parent(mu_environment_t *files, const char *name, char *path, char **leaf)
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

mu_text_result_t mu_local_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error)
{
    mu_text_result_t result = mu_binary_snapshot(inspected, before, cancel, buffer, error);
    if (result == MU_TEXT_OK && !mu_local_text((const unsigned char *)buffer, (size_t)before->st_size)) {
        *error = "Workspace file is not NUL-free UTF-8";
        return MU_TEXT_SKIP;
    }
    return result;
}

mu_file_range_t mu_environment_range(mu_environment_t *env, const char *path,
    uint64_t offset, const mu_cancel_t *cancel, unsigned char *buffer, size_t capacity)
{
    mu_file_range_t r = {.status=MU_RANGE_INVALID};
    struct stat before, after;
    int fd, readable;
    size_t used = 0;
    if (!env || !cancel || !buffer || !capacity || capacity > SSIZE_MAX || offset > INT64_MAX ||
        !path || strlen(path) >= PATH_CAP || !mu_local_path(path)) return r;
    if (stopped(cancel)) { r.status = MU_RANGE_CANCELLED; return r; }
    r.status = MU_RANGE_OPEN;
    if (env->stage && mu_stage_check(env->stage, cancel)) {
        if (stopped(cancel)) r.status = MU_RANGE_CANCELLED;
        return r;
    }
    fd = beneath(env->root, path, 0);
    if (fd < 0) {
        if (fd == -1 && errno == ENOENT) r.status = MU_RANGE_MISSING;
        if (fd == MU_FILE_DIRECTORY) r.status = MU_RANGE_DIRECTORY;
        if (fd == MU_FD_CLOSE_FAILED) r.cleanup_error = "directory_close";
        if (fd == MU_FILE_CLOSE_FAILED) r.cleanup_error = "file_close";
        return r;
    }
    if (fstat(fd, &before)) goto done;
    if (S_ISDIR(before.st_mode)) { r.status = MU_RANGE_DIRECTORY; goto done; }
    if (!S_ISREG(before.st_mode) || before.st_nlink != 1 || before.st_size < 0) goto done;
    /* Do not repeat the path lookup. Even a request beyond EOF must obtain
     * read access to the inspected object before learning its extent. */
    r.status = MU_RANGE_REOPEN;
    readable = mu_readable_file(fd);
    if (close(fd)) {
        if (readable >= 0) { (void)close(readable); r.status = MU_RANGE_CLOSE; }
        r.cleanup_error = "file_close";
        return r;
    }
    if (readable < 0) return r;
    fd = readable;
    r.status = MU_RANGE_IO;
    while (offset <= (uint64_t)before.st_size && used < capacity) {
        ssize_t n;
        if (stopped(cancel)) { r.status = MU_RANGE_CANCELLED; goto done; }
        if (offset > (uint64_t)INT64_MAX - used) goto done;
        n = pread(fd, buffer + used, capacity - used, (off_t)(offset + used));
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) goto done;
        if (!n) break;
        used += (size_t)n;
    }
    if (fstat(fd, &after)) goto done;
    if (!mu_local_same_file(&before, &after)) { r.status = MU_RANGE_CHANGED; goto done; }
    if (offset > (uint64_t)after.st_size) r.status = MU_RANGE_OFFSET;
    else {
        uint64_t remaining = (uint64_t)after.st_size - offset;
        if (used != (remaining < capacity ? remaining : capacity)) goto done;
        r.status = MU_RANGE_OK;
    }
    r.file = after;
done:
    if (close(fd)) {
        r.cleanup_error = "file_close";
        if (r.status == MU_RANGE_OK) r.status = MU_RANGE_CLOSE;
    }
    if (r.status == MU_RANGE_OK) r.size = used;
    return r;
}

static mu_workspace_result_t read_bytes(int pinned, const char *workspace, const mu_workspace_id_t *expected,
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
    root = pinned >= 0 ? pinned : mu_workspace_root(workspace, expected, opened);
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
    switch (mu_binary_snapshot(inspected, &before, cancel, buffer, error)) {
    case MU_TEXT_OK: result = MU_WORKSPACE_OK; break;
    case MU_TEXT_CANCELLED: result = MU_WORKSPACE_CANCELLED; break;
    default: break;
    }
done:
    if (inspected >= 0 && close(inspected) != 0) { result = MU_WORKSPACE_ERROR; *error = "Workspace file close failed"; }
    if (pinned < 0 && root >= 0 && close(root) != 0) { result = MU_WORKSPACE_ERROR; *error = "Workspace directory close failed"; }
    if (result == MU_WORKSPACE_OK) *size = (size_t)before.st_size;
    return result;
}

mu_workspace_result_t mu_workspace_read_bytes(const char *workspace, const mu_workspace_id_t *expected,
    const char *path, const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size,
    mu_workspace_id_t *opened, const char **error)
{
    return read_bytes(-1, workspace, expected, path, cancel, buffer, capacity, size, opened, error);
}

mu_workspace_result_t mu_environment_read(mu_environment_t *env, const char *path,
    const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size, const char **error)
{
    if (env->stage && (*error = mu_stage_check(env->stage, cancel)) != NULL) {
        *size = 0;
        return stopped(cancel) ? MU_WORKSPACE_CANCELLED : MU_WORKSPACE_ERROR;
    }
    return read_bytes(env->root, NULL, NULL, path, cancel, buffer, capacity, size, NULL, error);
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
