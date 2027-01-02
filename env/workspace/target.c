#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "internal.h"
#include "target.h"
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
#elif !defined(RENAME_NOREPLACE)
/* musl exposes the Linux syscall but not the libc renameat2 wrapper. */
#include <linux/fs.h>
#include <sys/syscall.h>
#define MU_RENAME_SYSCALL
#endif
#include <unistd.h>

#define PATH_CAP MU_WORKSPACE_PATH_CAP

static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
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

const char *mu_target_open(mu_env_t *env, mu_target_t *t, const char *path,
    int allow_create, int allow_replace, const mu_cancel_t *cancel)
{
    const char *error;
    struct stat after;
    size_t used = 0;
    *t = (mu_target_t){.parent=-1, .inspected=-1, .fd=-1};
    if (!path || strlen(path) >= PATH_CAP || !mu_local_path(path)) return "invalid_arguments";
    if (!env->write || (env->stage && strcmp(path, mu_stage_output(env->stage)))) return "write_disabled";
    if (env->stage && (error = mu_stage_check(env->stage, cancel)) != NULL) return error;
    error = "previous_temporary_cleanup_pending";
    if (env->pending_directory >= 0) goto done;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "allocation";
    t->old = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (t->old == NULL) goto done;
    t->parent = mu_target_parent(env, path, t->path, &t->leaf);
    error = "parent_directory";
    if (t->parent == MU_FD_CLOSE_FAILED) t->result.cleanup_error = "directory_close";
    if (t->parent < 0) goto done;
    error = "target_type_or_permissions";
    t->inspected = mu_local_inspect(t->parent, t->leaf);
    if (t->inspected == MU_FILE_CLOSE_FAILED) t->result.cleanup_error = "file_close";
    if (t->inspected < 0) {
        if (t->inspected != -1 || errno != ENOENT) goto done;
        if (!allow_create) {
            t->missing = 1;
            error = "target_missing";
            goto done;
        }
    } else {
        t->exists = 1;
        if (!allow_replace) { error = "already_exists"; goto done; }
        if (fstat(t->inspected, &t->before) != 0 || !S_ISREG(t->before.st_mode) || t->before.st_nlink != 1 ||
            t->before.st_uid != geteuid() || !(t->before.st_mode & S_IWUSR) || (t->before.st_mode & 07000) != 0 || t->before.st_size < 0) goto done;
        error = "file_capacity";
        if ((uint64_t)t->before.st_size > MU_LOCAL_FILE_CAP) goto done;
        error = "reopen_inspected_file";
        if ((t->fd = mu_readable_file(t->inspected)) < 0) goto done;
        error = "extended_attributes_unsupported";
        if (!plain_metadata(t->fd)) goto done;
        t->size = (size_t)t->before.st_size;
        while (used < t->size + 1) {
            ssize_t got;
            error = "cancelled";
            if (stopped(cancel)) goto done;
            error = "read";
            got = pread(t->fd, t->old + used, t->size + 1 - used, (off_t)used);
            if (got < 0 && errno == EINTR) continue;
            if (got < 0) goto done;
            if (got == 0) break;
            used += (size_t)got;
        }
        error = "target_changed";
        if (used != t->size || fstat(t->fd, &after) != 0 || !mu_local_same_file(&t->before, &after)) goto done;
    }
    t->old[t->size] = 0;
    return NULL;
done:
    return error;
}

static const char *publish_bytes(mu_env_t *env, mu_target_t *t,
    const char *next, size_t size, const mu_cancel_t *cancel)
{
    const char *error;
    int n, temp = -1;
    size_t used;
    char temporary[64] = "";
    struct stat after;
    if (t->exists && size == t->size && !memcmp(t->old, next, size)) return NULL;
    error = "cancelled";
    if (stopped(cancel)) goto done;
    error = "temporary_create";
    temp = create_temporary(t->parent, temporary);
    if (temp < 0) goto done;
    error = "temporary_attributes";
    if (!plain_metadata(temp) ||
        (t->exists && fchown(temp, (uid_t)-1, t->before.st_gid) != 0) ||
        fchmod(temp, t->exists ? t->before.st_mode & 0777 : 0600) != 0) goto done;
    used = 0;
    while (used < size) {
        ssize_t written;
        error = "cancelled";
        if (stopped(cancel)) goto done;
        error = "write";
        written = write(temp, next + used, size - used);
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
    if (t->exists) {
        if (fstat(t->fd, &after) != 0 || !mu_local_same_file(&t->before, &after) ||
            fstatat(t->parent, t->leaf, &after, AT_SYMLINK_NOFOLLOW) != 0 || !mu_local_same_file(&t->before, &after)) goto done;
    } else if (fstatat(t->parent, t->leaf, &after, AT_SYMLINK_NOFOLLOW) == 0 || errno != ENOENT) goto done;
    /* No operation after successful rename may claim that the target is intact.
     * Exclusive creation protects new names, but replacement is not a CAS. */
    error = "replace";
    if (t->exists) n = renameat(t->parent, temporary, t->parent, t->leaf);
#ifdef __APPLE__
    else n = renameatx_np(t->parent, temporary, t->parent, t->leaf, RENAME_EXCL);
#elif defined(MU_RENAME_SYSCALL)
    else n = (int)syscall(SYS_renameat2, t->parent, temporary, t->parent, t->leaf, RENAME_NOREPLACE);
#else
    else n = renameat2(t->parent, temporary, t->parent, t->leaf, RENAME_NOREPLACE);
#endif
    if (n != 0) {
        /* EIO may follow a committed rename whose acknowledgement was lost.
         * Interruption is likewise not a reason to claim no effect or retry. */
        if (errno == EIO || errno == EINTR) t->result.applied = -1;
        goto done;
    }
    temporary[0] = 0;
    t->result.applied = 1;
    error = "directory_sync";
    if (fsync(t->parent) != 0) goto done;
    t->result.durable = 1;
    error = stopped(cancel) ? "cancelled_after_replace" : NULL;
done:
    /* Preserve the primary operation error while exposing cleanup failure too.
     * Linux close consumes the descriptor even on a late error. Never retry it. */
    if (temp >= 0 && close(temp) != 0) t->result.cleanup_error = "temporary_close";
    if (temporary[0] != 0 && unlinkat(t->parent, temporary, 0) != 0 && errno != ENOENT) {
        env->pending_directory = t->parent; t->parent = -1;
        strcpy(env->pending_name, temporary);
        if (t->result.cleanup_error == NULL) t->result.cleanup_error = "temporary_cleanup";
    }
    return error;
}

const char *mu_target_publish(mu_env_t *env, mu_target_t *t,
    const char *next, size_t size, const mu_cancel_t *cancel)
{
    if (size > MU_LOCAL_FILE_CAP || !mu_local_text((const unsigned char *)next, size)) return "invalid_arguments";
    return publish_bytes(env, t, next, size, cancel);
}

mu_replacement_t mu_workspace_seed(mu_env_t *env, const char *path, const char *data, size_t size,
    const mu_cancel_t *cancel)
{
    mu_target_t target;
    const char *error;
    if (!env || env->stage || env->runtime || !data || !cancel || size > MU_WORKSPACE_DEPENDENCY_CAP)
        return (mu_replacement_t){.error="invalid_arguments"};
    error = mu_target_open(env, &target, path, 1, 0, cancel);
    if (!error) error = publish_bytes(env, &target, data, size, cancel);
    return mu_target_finish(env, &target, error);
}

mu_replacement_t mu_target_finish(mu_env_t *env, mu_target_t *t, const char *error)
{
    const char *cleanup = t->result.cleanup_error;
    if (t->fd >= 0 && close(t->fd) && !cleanup) cleanup = "file_close";
    if (t->inspected >= 0 && close(t->inspected) && !cleanup) cleanup = "file_close";
    if (t->parent >= 0 && close(t->parent) && !cleanup) cleanup = "directory_close";
    free(t->old);
    t->result.error = error ? error : cleanup;
    t->result.cleanup_error = cleanup;
    t->result.pending = env->pending_directory >= 0;
    return t->result;
}

mu_replacement_t mu_env_replace(mu_env_t *env, const char *path,
    const char *expected, const char *replacement, const mu_cancel_t *cancel)
{
    mu_target_t target;
    const char *error;
    if (!env || !replacement || !cancel) return (mu_replacement_t){.error="invalid_arguments"};
    error = mu_target_open(env, &target, path, 1, expected != NULL, cancel);
    if (!error && !mu_local_text((const unsigned char *)target.old, target.size)) error = "binary_or_invalid_utf8";
    if (!error && expected && (!target.exists || strlen(expected) != target.size ||
        memcmp(expected, target.old, target.size))) error = "reviewed_target_changed";
    if (!error) error = mu_target_publish(env, &target, replacement, strlen(replacement), cancel);
    return mu_target_finish(env, &target, error);
}
