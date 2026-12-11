#define _POSIX_C_SOURCE 200809L
#include "auth_store.h"
#include <errno.h>
#include <fcntl.h>
#include <openssl/crypto.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#define CREDENTIAL "codex.json"
#define TEMPORARY ".codex.tmp"
#define PATH_CAP 4096u

static int private_file(const struct stat *status)
{
    return S_ISREG(status->st_mode) && status->st_uid == geteuid() &&
           (status->st_mode & 0777) == 0600 && status->st_nlink == 1;
}

static mu_auth_result_t target_safe(int directory)
{
    struct stat status;
    if (fstatat(directory, CREDENTIAL, &status, AT_SYMLINK_NOFOLLOW) != 0)
        return errno == ENOENT ? MU_AUTH_NOT_FOUND : MU_AUTH_IO;
    return private_file(&status) ? MU_AUTH_OK : MU_AUTH_UNSAFE;
}

static mu_auth_result_t outside_checkout(int directory)
{
    struct stat status;
    if (fstatat(directory, ".git", &status, AT_SYMLINK_NOFOLLOW) == 0) return MU_AUTH_UNSAFE;
    return errno == ENOENT ? MU_AUTH_OK : MU_AUTH_IO;
}

mu_auth_result_t mu_auth_store_open(const char *path, int create, mu_auth_store_t *store)
{
    char copy[PATH_CAP], *part;
    struct stat status;
    int directory, lock = -1;
    mu_auth_result_t rc = MU_AUTH_IO;
    size_t length;
    if (path == NULL || store == NULL || path[0] != '/') return MU_AUTH_INVALID;
    length = strlen(path);
    if (length <= 1 || length >= sizeof(copy) || path[length - 1] == '/') return MU_AUTH_INVALID;
    memcpy(copy, path, length + 1);
    directory = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (directory < 0) return MU_AUTH_IO;
    part = copy + 1;
    for (;;) {
        char *slash = strchr(part, '/');
        int next;
        rc = outside_checkout(directory);
        if (rc != MU_AUTH_OK) goto fail;
        rc = MU_AUTH_IO;
        if (slash != NULL) *slash = 0;
        if (*part == 0 || strcmp(part, ".") == 0 || strcmp(part, "..") == 0) { rc = MU_AUTH_UNSAFE; goto fail; }
        if (slash == NULL && create) {
            if (mkdirat(directory, part, 0700) == 0) {
                if (fsync(directory) != 0) goto fail;
            } else if (errno != EEXIST) goto fail;
        }
        next = openat(directory, part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0) { rc = errno == ENOENT ? MU_AUTH_NOT_FOUND : MU_AUTH_UNSAFE; goto fail; }
        if (close(directory) != 0) { (void)close(next); directory = -1; goto fail; }
        directory = next;
        if (slash == NULL) break;
        part = slash + 1;
    }
    rc = outside_checkout(directory);
    if (rc != MU_AUTH_OK) goto fail;
    rc = MU_AUTH_IO;
    if (fstat(directory, &status) != 0) goto fail;
    if (status.st_uid != geteuid() || (status.st_mode & 0777) != 0700) { rc = MU_AUTH_UNSAFE; goto fail; }
    lock = openat(directory, ".lock", O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
    if (lock < 0) { rc = MU_AUTH_UNSAFE; goto fail; }
    if (fstat(lock, &status) != 0) goto fail;
    if (!private_file(&status)) { rc = MU_AUTH_UNSAFE; goto fail; }
    if (flock(lock, LOCK_EX | LOCK_NB) != 0) { rc = errno == EWOULDBLOCK ? MU_AUTH_BUSY : MU_AUTH_IO; goto fail; }
    store->directory = directory;
    store->lock = lock;
    return MU_AUTH_OK;
fail:
    if (lock >= 0) (void)close(lock);
    if (directory >= 0) (void)close(directory);
    return rc;
}

mu_auth_result_t mu_auth_store_load(const mu_auth_store_t *store, mu_auth_credential_t *credential)
{
    int fd;
    struct stat status;
    char *text;
    size_t used = 0;
    mu_auth_result_t rc = MU_AUTH_IO;
    mu_auth_credential_t *next;
    fd = openat(store->directory, CREDENTIAL, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return errno == ENOENT ? MU_AUTH_NOT_FOUND : MU_AUTH_UNSAFE;
    if (fstat(fd, &status) != 0) { (void)close(fd); return MU_AUTH_IO; }
    if (!private_file(&status)) { (void)close(fd); return MU_AUTH_UNSAFE; }
    if (status.st_size <= 0 || status.st_size > MU_AUTH_JSON_CAP) { (void)close(fd); return MU_AUTH_CAPACITY; }
    text = malloc(MU_AUTH_JSON_CAP + 1u);
    next = malloc(sizeof(*next));
    if (text == NULL || next == NULL) { free(text); free(next); (void)close(fd); return MU_AUTH_MEMORY; }
    for (;;) {
        ssize_t count = read(fd, text + used, MU_AUTH_JSON_CAP + 1u - used);
        if (count < 0) { if (errno == EINTR) continue; break; }
        if (count == 0) { rc = mu_auth_decode(text, used, next); break; }
        used += (size_t)count;
        if (used > MU_AUTH_JSON_CAP) { rc = MU_AUTH_CAPACITY; break; }
    }
    if (close(fd) != 0 && rc == MU_AUTH_OK) rc = MU_AUTH_IO;
    if (rc == MU_AUTH_OK) *credential = *next;
    OPENSSL_cleanse(next, sizeof(*next));
    OPENSSL_cleanse(text, MU_AUTH_JSON_CAP + 1u);
    free(next);
    free(text);
    return rc;
}

mu_auth_result_t mu_auth_store_save(const mu_auth_store_t *store, const mu_auth_credential_t *credential)
{
    char *text = malloc(MU_AUTH_JSON_CAP + 1u);
    size_t size, written = 0;
    int fd = -1, created = 0;
    mu_auth_result_t rc;
    if (text == NULL) return MU_AUTH_MEMORY;
    rc = mu_auth_encode(credential, text, MU_AUTH_JSON_CAP + 1u, &size);
    if (rc != MU_AUTH_OK) goto done;
    rc = target_safe(store->directory);
    if (rc != MU_AUTH_OK && rc != MU_AUTH_NOT_FOUND) goto done;
    rc = MU_AUTH_IO;
    fd = openat(store->directory, TEMPORARY, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) goto done;
    created = 1;
    if (fchmod(fd, 0600) != 0) goto done;
    while (written < size) {
        ssize_t count = write(fd, text + written, size - written);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) goto done;
        written += (size_t)count;
    }
    if (fsync(fd) != 0) goto done;
    if (close(fd) != 0) { fd = -1; goto done; }
    fd = -1;
    if (renameat(store->directory, TEMPORARY, store->directory, CREDENTIAL) != 0) goto done;
    created = 0;
    /* After rename there is no truthful "unchanged on error" guarantee. Report
     * uncertain durability separately; do not restore a rotated refresh token.
     */
    rc = fsync(store->directory) == 0 ? MU_AUTH_OK : MU_AUTH_DURABILITY;
done:
    if (fd >= 0) (void)close(fd);
    if (created && unlinkat(store->directory, TEMPORARY, 0) != 0) rc = MU_AUTH_IO;
    OPENSSL_cleanse(text, MU_AUTH_JSON_CAP + 1u);
    free(text);
    return rc;
}

mu_auth_result_t mu_auth_store_logout(const mu_auth_store_t *store)
{
    mu_auth_result_t rc = target_safe(store->directory);
    if (rc == MU_AUTH_NOT_FOUND) return MU_AUTH_OK;
    if (rc != MU_AUTH_OK) return rc;
    if (unlinkat(store->directory, CREDENTIAL, 0) != 0) return MU_AUTH_IO;
    return fsync(store->directory) == 0 ? MU_AUTH_OK : MU_AUTH_DURABILITY;
}

mu_auth_result_t mu_auth_store_close(mu_auth_store_t *store)
{
    int first = close(store->lock), second = close(store->directory);
    store->lock = -1;
    store->directory = -1;
    return first == 0 && second == 0 ? MU_AUTH_OK : MU_AUTH_IO;
}
