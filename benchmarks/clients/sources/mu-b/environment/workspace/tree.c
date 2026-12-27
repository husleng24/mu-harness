#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "internal.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

/* The allowlist also bounds recursion: descend only along a listed prefix.
 * The path buffer belongs to the caller frame, not to each directory. */
static int inventory(int fd, char *path, size_t base, const char *const *paths, size_t count, size_t *seen)
{
    DIR *dir = fdopendir(fd);
    int ok = 0;
    if (!dir) {
        (void)close(fd);
        return 0;
    }
    for (;;) {
        struct dirent *entry;
        struct stat st;
        size_t i, size;
        int directory;
        errno = 0;
        entry = readdir(dir);
        if (!entry) {
            ok = !errno;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
        if (!count || fstatat(fd, entry->d_name, &st, AT_SYMLINK_NOFOLLOW)) break;
        directory = S_ISDIR(st.st_mode);
        if (!directory && (!S_ISREG(st.st_mode) || st.st_nlink != 1 || (st.st_mode & 07777) != 0600)) break;
        size = strlen(entry->d_name);
        if (size + (size_t)directory >= MU_WORKSPACE_PATH_CAP - base) break;
        memcpy(path + base, entry->d_name, size);
        size += base;
        if (directory) path[size++] = '/';
        path[size] = 0;
        for (i = 0; i < count; ++i)
            if (directory ? !strncmp(paths[i], path, size) : !strcmp(paths[i], path)) break;
        if (i == count) break;
        if (directory) {
            int sub = openat(fd, entry->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (sub < 0 || !inventory(sub, path, size, paths, count, seen)) break;
        } else
            ++*seen;
    }
    return !closedir(dir) && ok;
}

int mu_workspace_exact(const char *root, const mu_workspace_id_t *id, const char *const *paths, size_t count)
{
    char path[MU_WORKSPACE_PATH_CAP];
    size_t seen = 0;
    int fd = mu_workspace_root(root, id, NULL);
    return fd >= 0 && inventory(fd, path, 0, paths, count, &seen) && seen == count;
}

int mu_workspace_parents(mu_environment_t *env, const char *path)
{
    int fd, ok = 1;
    char copy[MU_WORKSPACE_PATH_CAP], *part, *slash;
    if (!env->write || env->stage || env->runtime || strlen(path) >= sizeof(copy) || !mu_local_path(path)) return 0;
    part = strcpy(copy, path);
    fd = mu_workspace_directory(env, ".");
    if (fd < 0) return 0;
    while ((slash = strchr(part, '/')) != NULL) {
        int next;
        *slash = 0;
        if (mkdirat(fd, part, 0700) && errno != EEXIST) {
            ok = 0;
            break;
        }
        next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        if (next < 0) {
            ok = 0;
            break;
        }
        ok = !close(fd);
        fd = next;
        if (!ok) break;
        part = slash + 1;
    }
    return !close(fd) && ok;
}

static int ascii_lower(int c)
{
    return c >= 'A' && c <= 'Z' ? c + ('a' - 'A') : c;
}

/* Compare common components without depending on the ambient locale. */
int mu_workspace_conflict(const char *a, const char *b)
{
    for (;;) {
        int alias = 0;
        while (*a && *a != '/' && *b && *b != '/') {
            if (ascii_lower(*a) != ascii_lower(*b)) return 0;
            if (*a++ != *b++) alias = 1;
        }
        if ((*a && *a != '/') || (*b && *b != '/')) return 0;
        if (alias || !*a || !*b) return 1;
        ++a;
        ++b;
    }
}

int mu_workspace_vacant(const char *root, const mu_workspace_id_t *id, const char *path, const mu_cancel_t *cancel)
{
    char copy[MU_WORKSPACE_PATH_CAP], *part;
    int fd;
    if (!cancel || !path || strlen(path) >= sizeof(copy) || !mu_local_path(path)) return 0;
    part = strcpy(copy, path);
    fd = mu_workspace_root(root, id, NULL);
    while (fd >= 0) {
        int found = 0, ok = 0;
        char *slash = strchr(part, '/');
        DIR *dir = fdopendir(fd);
        if (!dir) {
            (void)close(fd);
            return 0;
        }
        if (slash) *slash = 0;
        while (!cancel->requested || !cancel->requested(cancel->context)) {
            struct dirent *entry;
            errno = 0;
            entry = readdir(dir);
            if (!entry) {
                ok = !errno;
                break;
            }
            if (!mu_workspace_conflict(part, entry->d_name)) continue;
            if (!slash || strcmp(part, entry->d_name)) break;
            found = 1;
        }
        if (ok && found)
            fd = openat(fd, part, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        if (closedir(dir)) {
            if (ok && found && fd >= 0) (void)close(fd);
            return 0;
        }
        if (!ok || !found) return ok;
        part = slash + 1;
    }
    return 0;
}
