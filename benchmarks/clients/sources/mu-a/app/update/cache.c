#define _POSIX_C_SOURCE 200809L
#include "cache.h"
#include "manifest.h"
#include "shared/json.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>

static const char name[] = "update-v1.json";
enum { CACHE_LIMIT = 1024, SUCCESS_SECONDS = 86400, FAILURE_SECONDS = 3600 };

static int directory(void)
{
    const char *xdg = getenv("XDG_CACHE_HOME"), *home = getenv("HOME");
    char path[4096], *part;
    int fd, n;
    if (xdg && *xdg) n = snprintf(path, sizeof(path), "%s/mu", xdg);
    else if (home && *home) n = snprintf(path, sizeof(path), "%s/.cache/mu", home);
    else return -1;
    if (n < 0 || (size_t)n >= sizeof(path) || path[0] != '/') return -1;
    fd = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    part = path + 1;
    while (fd >= 0) {
        char *slash = strchr(part, '/');
        struct stat st;
        int next;
        if (slash) *slash = 0;
        if (!*part || !strcmp(part, ".") || !strcmp(part, "..")) break;
        if ((!slash || !strcmp(slash + 1, "mu")) && mkdirat(fd, part, 0700) && errno != EEXIST) break;
        next = openat(fd, part, O_DIRECTORY | O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        if (close(fd)) { fd = next; break; }
        fd = next;
        if (fd < 0 || fstat(fd, &st)) break;
        if (!slash) {
            if (st.st_uid == geteuid() && (st.st_mode & 07777) == 0700) return fd;
            break;
        }
        if ((st.st_uid != geteuid() && st.st_uid != 0) ||
            ((st.st_mode & 0022) && !(st.st_uid == 0 && (st.st_mode & 01000)))) break;
        part = slash + 1;
    }
    if (fd >= 0) (void)close(fd);
    return -1;
}

static int parse(const char *data, size_t length, uint64_t now, mu_update_record_t *record)
{
    mu_json_t json = {0};
    yyjson_val *obj, *stamp, *match, *delay;
    const char *target, *version;
    uint64_t ttl;
    int ok = 0;
    if (!mu_json_read(&json, data, length, CACHE_LIMIT)) goto done;
    obj = yyjson_doc_get_root(json.doc);
    if (!mu_json_object(obj) || yyjson_obj_size(obj) != 5) goto done;
    target = mu_json_string(yyjson_obj_get(obj, "target"));
    version = mu_json_string(yyjson_obj_get(obj, "version"));
    stamp = yyjson_obj_get(obj, "time");
    match = yyjson_obj_get(obj, "matched");
    delay = yyjson_obj_get(obj, "retry");
    if (!target || !*target || !version || !yyjson_is_uint(stamp) || !yyjson_get_uint(stamp) ||
        !yyjson_is_bool(match) || !yyjson_is_uint(delay)) goto done;
    if (*version) {
        if (mu_update_compare(version, "0.0.0") == 2 || yyjson_get_uint(delay)) goto done;
        ttl = SUCCESS_SECONDS;
    } else {
        if (yyjson_get_bool(match)) goto done;
        ttl = yyjson_get_uint(delay);
        if (ttl < FAILURE_SECONDS) ttl = FAILURE_SECONDS;
    }
    if (!strcmp(target, MU_UPDATE_TARGET) && now >= yyjson_get_uint(stamp) &&
        now - yyjson_get_uint(stamp) < ttl) {
        record->time = yyjson_get_uint(stamp);
        record->retry = yyjson_get_uint(delay);
        record->matched = yyjson_get_bool(match);
        strcpy(record->version, version);
    }
    ok = 1;
done:
    mu_json_close(&json);
    return ok;
}

static int unchanged(const mu_update_cache_t *cache)
{
    struct stat st;
    if (fstatat(cache->dir, name, &st, AT_SYMLINK_NOFOLLOW))
        return !cache->exists && errno == ENOENT;
    return cache->exists && st.st_ino == cache->original.st_ino && st.st_dev == cache->original.st_dev &&
           S_ISREG(st.st_mode) && st.st_nlink == 1 && st.st_uid == geteuid() && (st.st_mode & 07777) == 0600;
}

const char *mu_update_cache_open(mu_update_cache_t *cache, uint64_t now, mu_update_record_t *record)
{
    int fd;
    struct stat st;
    char data[CACHE_LIMIT + 1];
    ssize_t n;
    *record = (mu_update_record_t){0};
    *cache = (mu_update_cache_t){.dir = directory()};
    if (cache->dir < 0) return "Unsafe or unavailable update cache directory";
    if (flock(cache->dir, LOCK_EX | LOCK_NB)) return "Update cache busy or unavailable";
    if (fstatat(cache->dir, name, &cache->original, AT_SYMLINK_NOFOLLOW))
        return errno == ENOENT ? NULL : "Cannot inspect update cache";
    cache->exists = 1;
    if (!unchanged(cache)) return "Unsafe update cache";
    fd = openat(cache->dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return "Cannot open update cache";
    n = -1;
    if (!fstat(fd, &st) && st.st_ino == cache->original.st_ino && st.st_dev == cache->original.st_dev &&
        st.st_size > 0 && st.st_size <= CACHE_LIMIT)
        n = read(fd, data, sizeof(data));
    if (close(fd) || n <= 0 || n != st.st_size || !parse(data, (size_t)n, now, record))
        return "Invalid or unreadable update cache";
    return NULL;
}

int mu_update_cache_save(mu_update_cache_t *cache, const mu_update_record_t *record)
{
    char data[CACHE_LIMIT], temp[64];
    int fd, ok, n;
    n = snprintf(data, sizeof(data),
        "{\"target\":\"" MU_UPDATE_TARGET "\",\"time\":%" PRIu64 ",\"version\":\"%s\","
        "\"matched\":%s,\"retry\":%" PRIu64 "}\n",
        record->time, record->version, record->matched ? "true" : "false", record->retry);
    if (n < 0 || (size_t)n >= sizeof(data) || !record->time) return 0;
    (void)snprintf(temp, sizeof(temp), ".update-%ld.tmp", (long)getpid());
    fd = openat(cache->dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) return 0;
    ok = !fchmod(fd, 0600) && write(fd, data, (size_t)n) == n;
    /* Cache loss only causes another check. Never wait on fsync in the UI. */
    if (close(fd) || !ok || !unchanged(cache) || renameat(cache->dir, temp, cache->dir, name)) {
        (void)unlinkat(cache->dir, temp, 0);
        return 0;
    }
    return 1;
}

int mu_update_cache_close(mu_update_cache_t *cache)
{
    int fd = cache->dir;
    cache->dir = -1;
    return fd < 0 || !close(fd);
}
