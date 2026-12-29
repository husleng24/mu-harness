#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include "discovery.h"
#include "internal.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* A single entry budget bounds all directory sorts combined, including
 * hidden names. Keep the working set off the caller's stack. */
#define ENTRY_LIMIT 4096u
/* Keep hits local even when a read could return much more context. */
#define MATCH_WINDOW 4096u
#define DEPTH_LIMIT 16u
#define FILE_LIMIT (512u * 1024u)
#define READ_LIMIT (8u * 1024u * 1024u)
typedef struct {
    mu_scan_query_t query;
    const mu_cancel_t *cancel;
    mu_scan_visit_t visit;
    void *context;
    mu_workspace_paths_t *paths;
    int file_close, directory_close;
    size_t used, scanned, skipped, excluded, pruned, names;
    int entry_limit, depth_limit, truncated;
    char *content;
    size_t charged;
    int byte_limit;
    char path[MU_WORKSPACE_PATH_CAP];
    char gap_path[MU_WORKSPACE_PATH_CAP];
    const char *gap_reason;
    char entries[ENTRY_LIMIT][256];
} scan_t;

static int directory_valid(const char *directory)
{
    return !strcmp(directory, ".") ||
        (mu_local_path(directory) && *directory != '.' && !strstr(directory, "/."));
}
/* Only '*' is special. Avoid locale-dependent matching and exponential
 * backtracking by remembering only the most recent wildcard. */
static int matches(const char *pattern, const char *name)
{
    const char *star = NULL, *retry = NULL;
    while (*name) {
        if (*pattern == '*') { star = ++pattern; retry = name; }
        else if (*pattern == *name) { ++pattern; ++name; }
        else if (star) { pattern = star; name = ++retry; }
        else return 0;
    }
    while (*pattern == '*') ++pattern;
    return !*pattern;
}

static int cancelled(const scan_t *s)
{
    return s->cancel->requested && s->cancel->requested(s->cancel->context);
}

static int compare(const void *a, const void *b) { return strcmp(a, b); }

static void gap(scan_t *s, const char *reason)
{
    if (s->gap_reason) return;
    s->gap_reason = reason;
    strcpy(s->gap_path, *s->path ? s->path : ".");
}

/* Only an access restriction belongs to this entry. A missing entry,
 * descriptor exhaustion or an I/O error invalidates the scan itself. */
static int inaccessible(scan_t *s, const char *reason)
{
    if (errno != EACCES && errno != EPERM) return 0;
    ++s->skipped;
    gap(s, reason);
    return 1;
}

static int append(scan_t *s, int directory, const mu_scan_hit_t *hit)
{
    int rc = s->visit(s->context, s->path, directory, hit);
    if (!rc) { s->truncated = 1; gap(s, "result_limit"); }
    return rc >= 0;
}

#define SCAN_CONTEXT 64u
static const char *search(scan_t *s, size_t size)
{
    const char *text = s->content;
    size_t width = strlen(s->query.literal), line = 1, start = 0, cursor = 0, end = 0;
    mu_scan_hit_t hit = {0};
    while (cursor < size && !s->truncated) {
        const char *match;
        size_t pos, left, right;
        if (cancelled(s)) return "scan cancelled";
        match = memmem(text + cursor, size - cursor, s->query.literal, width);
        if (!match) break;
        pos = (size_t)(match - text);
        while (cursor < pos) {
            if (text[cursor] == '\n') { ++line; start = cursor + 1; }
            ++cursor;
        }
        hit.line = line; hit.position = pos;
        left = pos - start > SCAN_CONTEXT ? pos - SCAN_CONTEXT : start;
        right = pos + width;
        while (right < size && right - (pos + width) < SCAN_CONTEXT && text[right] != '\n') ++right;
        while (mu_continuation(text[left])) ++left;
        while (right < size && mu_continuation(text[right])) --right;
        hit.snippet = text + left;
        hit.size = right - left;
        /* Only the snippet travels with the search. Matches arrive in order,
         * so reuse the suggested read until a snippet extends past its end. */
        if (right > end) {
            hit.offset = pos > MATCH_WINDOW / 2 ? pos - MATCH_WINDOW / 2 : 0;
            while (mu_continuation(text[hit.offset])) ++hit.offset;
            end = hit.offset + MATCH_WINDOW;
            if (end > size) end = size;
            while (end < size && mu_continuation(text[end])) --end;
            hit.length = end - hit.offset;
        }
        if (!append(s, 0, &hit)) return "cannot encode search result";
        cursor = pos + 1; /* Include overlapping matches. A literal cannot contain LF. */
    }
    return NULL;
}

static const char *search_file(scan_t *s, int parent, const char *name, const struct stat *st)
{
    const char *error = "file changed during scan";
    mu_text_result_t rc = MU_TEXT_ERROR;
    struct stat current;
    int fd;
    if (st->st_size < 0 || (uint64_t)st->st_size > FILE_LIMIT) {
        ++s->skipped; gap(s, "file_limit"); return NULL;
    }
    if ((size_t)st->st_size > READ_LIMIT - s->charged) {
        s->byte_limit = 1; gap(s, "byte_limit"); return NULL;
    }
    /* Charge before the read, including invalid text. Reopen only the
     * inspected inode, never a path that could now refer to a device. */
    s->charged += (size_t)st->st_size;
    fd = mu_local_inspect(parent, name);
    if (fd == MU_FILE_CLOSE_FAILED) { s->file_close = 1; return "file close failed"; }
    if (fd < 0) return inaccessible(s, "open_file") ? NULL : "cannot open file during scan";
    if (fstat(fd, &current)) error = "cannot inspect file during scan";
    else if (mu_local_same_file(st, &current))
        rc = mu_local_snapshot(fd, st, s->cancel, s->content, &error);
    if (close(fd) || rc == MU_TEXT_CLOSE_FAILED) {
        s->file_close = 1;
        return "file close failed";
    }
    if (rc == MU_TEXT_SKIP) { ++s->skipped; gap(s, "unreadable_text"); return NULL; }
    if (rc != MU_TEXT_OK) return error;
    if (fstatat(parent, name, &current, AT_SYMLINK_NOFOLLOW)) return "cannot recheck file during scan";
    if (!mu_local_same_file(st, &current)) return "file changed during scan";
    return search(s, (size_t)st->st_size);
}

static const char *collect(scan_t *s, DIR *dir)
{
    for (;;) {
        struct dirent *e;
        size_t len;
        if (cancelled(s)) return "scan cancelled";
        errno = 0;
        e = readdir(dir);
        if (!e) return errno ? "directory read failed" : NULL;
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (s->scanned == ENTRY_LIMIT) { s->entry_limit = 1; gap(s, "entry_limit"); return NULL; }
        ++s->scanned;
        if (*e->d_name == '.') { ++s->excluded; continue; }
        len = strlen(e->d_name);
        if (len >= sizeof(s->entries[0]) || !mu_local_text((const unsigned char *)e->d_name, len)) {
            ++s->skipped; gap(s, "invalid_name"); continue;
        }
        memcpy(s->entries[s->names++], e->d_name, len + 1);
    }
}

/* A same-tick insertion may change neither directory size nor timestamps.
 * Check the visible set against the sorted slice. The original entry count
 * bounds even a directory that is still growing during verification. */
static const char *verify_names(scan_t *s, DIR *dir, size_t first, size_t end, size_t entries)
{
    size_t found = 0;
    rewinddir(dir);
    for (;;) {
        struct dirent *e;
        size_t len;
        if (cancelled(s)) return "scan cancelled";
        errno = 0;
        e = readdir(dir);
        if (!e) {
            if (errno) return "directory read failed";
            return !entries && found == end - first ? NULL : "directory changed during scan";
        }
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (!entries) return "directory changed during scan";
        --entries;
        len = strlen(e->d_name);
        if (*e->d_name == '.' || len >= sizeof(s->entries[0]) ||
            !mu_local_text((const unsigned char *)e->d_name, len)) continue;
        if (first == end || !bsearch(e->d_name, s->entries + first, end - first, sizeof(s->entries[0]), compare))
            return "directory changed during scan";
        ++found;
    }
}

/* Completion and find_paths share the traversal, including the second
 * directory check. The local UI needs names, not serialized observations. */
static void candidate(scan_t *s, const char *name, int directory)
{
    mu_workspace_paths_t *paths = s->paths;
    size_t n = strlen(s->path);
    char *dest = paths->storage + s->used;
    if (strncmp(name, s->query.pattern, strlen(s->query.pattern))) return;
    if (n + (size_t)directory >= MU_WORKSPACE_PATH_CAP) {
        gap(s, "path_limit"); return;
    }
    if (paths->count == MU_WORKSPACE_MATCH_LIMIT || n + (size_t)directory + 1 > sizeof(paths->storage) - s->used) {
        s->truncated = 1; gap(s, "result_limit"); return;
    }
    memcpy(dest, s->path, n);
    if (directory) dest[n++] = '/';
    dest[n] = 0;
    paths->entries[paths->count++] = dest;
    s->used += n + 1;
}

static const char *directory_close_failure(scan_t *s)
{
    s->directory_close = 1;
    return "directory close failed";
}

/* Takes ownership of fd even on failure. A parent keeps its sorted slice
 * while descendants use disjoint slices of the same bounded array. */
static const char *walk(scan_t *s, int fd, const struct stat *expected, unsigned depth)
{
    DIR *dir = fdopendir(fd);
    struct stat before, after;
    size_t i, first = s->names, end, base = strlen(s->path), entries = s->scanned;
    const char *error;
    if (!dir) {
        if (close(fd)) return directory_close_failure(s);
        return "cannot list directory";
    }
    if (fstat(fd, &before)) { error = "cannot inspect directory"; goto done; }
    if (expected && !mu_local_same_file(expected, &before)) {
        error = "directory changed during scan"; goto done;
    }
    error = collect(s, dir);
    if (error) goto done;
    entries = s->scanned - entries;
    end = s->names;
    if (end > first + 1) qsort(s->entries + first, end - first, sizeof(s->entries[0]), compare);
    for (i = first; i < end && !s->truncated && !s->byte_limit; ++i) {
        const char *name = s->entries[i];
        struct stat st;
        int n, directory;
        if (cancelled(s)) { error = "scan cancelled"; break; }
        n = snprintf(s->path + base, sizeof(s->path) - base, "%s%s", base ? "/" : "", name);
        if (n < 0 || (size_t)n >= sizeof(s->path) - base) {
            s->path[base] = 0; ++s->skipped; gap(s, "path_limit"); continue;
        }
        if (fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW)) {
            if (inaccessible(s, "inspect")) continue;
            error = "cannot inspect directory entry"; break;
        }
        directory = S_ISDIR(st.st_mode);
        if (!directory && (!S_ISREG(st.st_mode) || st.st_nlink != 1)) { ++s->excluded; continue; }
        if (s->paths) candidate(s, name, directory);
        else if (matches(s->query.pattern, name)) {
            /* Filter file bodies before charging their bytes. Directories
             * still consume the same traversal budget, regardless of name. */
            if (s->query.literal[0]) {
                if (!directory && (error = search_file(s, fd, name, &st))) break;
            } else if (!append(s, directory, NULL)) {
                error = "cannot encode scan result"; break;
            }
        }
        if (directory && s->query.recursive && !s->entry_limit && !s->truncated) {
            int child;
            /* List the boundary itself. Traversing installed dependencies
             * requires choosing that subtree as the scan root. */
            if (!strcmp(name, "node_modules")) { ++s->pruned; continue; }
            if (depth == DEPTH_LIMIT) { s->depth_limit = 1; gap(s, "depth_limit"); continue; }
            child = openat(fd, name, O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            if (child < 0) {
                if (inaccessible(s, "open_directory")) continue;
                error = "cannot open child directory"; break;
            }
            error = walk(s, child, &st, depth + 1);
            if (error) break;
        }
    }
    s->path[base] = 0;
    if (!error && !s->entry_limit && !s->truncated) error = verify_names(s, dir, first, end, entries);
    if (!error && fstat(fd, &after)) error = "cannot recheck directory";
    if (!error && !mu_local_same_file(&before, &after)) error = "directory changed during scan";
done:
    return closedir(dir) ? directory_close_failure(s) : error;
}

static const char *scan(scan_t *s, mu_environment_t *env)
{
    const char *error;
    struct stat before, after;
    int fd;
    if (cancelled(s)) return "scan cancelled";
    fd = mu_workspace_directory(env, s->query.directory);
    if (fd == MU_FD_CLOSE_FAILED) return directory_close_failure(s);
    if (fd < 0) return "cannot open workspace directory";
    if (fstat(fd, &before)) return close(fd) ? directory_close_failure(s) : "cannot inspect workspace directory";
    if (strcmp(s->query.directory, ".")) strcpy(s->path, s->query.directory);
    error = walk(s, fd, &before, 1);
    if (error) return error;
    /* Moving an ancestor need not change the scanned inode itself. */
    if (*s->path) {
        fd = mu_workspace_directory(env, s->path);
        if (fd == MU_FD_CLOSE_FAILED) return directory_close_failure(s);
        if (fd < 0 || fstat(fd, &after) || !mu_local_same_file(&before, &after))
            error = "start directory changed during scan";
        if (fd >= 0 && close(fd)) error = directory_close_failure(s);
        if (error) return error;
    }
    return cancelled(s) ? "scan cancelled" : NULL;
}

int mu_scan_valid(const mu_scan_query_t *q)
{
    return q && memchr(q->directory, 0, sizeof(q->directory)) && directory_valid(q->directory) &&
        memchr(q->pattern, 0, sizeof(q->pattern)) && *q->pattern && !strchr(q->pattern, '/') &&
        memchr(q->literal, 0, sizeof(q->literal)) && !strpbrk(q->literal, "\r\n") &&
        mu_local_text((const unsigned char *)q->directory, strlen(q->directory)) &&
        mu_local_text((const unsigned char *)q->pattern, strlen(q->pattern)) &&
        mu_local_text((const unsigned char *)q->literal, strlen(q->literal));
}

const char *mu_workspace_scan(mu_environment_t *env, const mu_scan_query_t *query,
    const mu_cancel_t *cancel, mu_scan_visit_t visit, void *context, mu_scan_result_t *result)
{
    scan_t *s;
    const char *error;
    *result = (mu_scan_result_t){0};
    if (!env || !cancel || !visit || !mu_scan_valid(query)) return "invalid discovery arguments";
    if (env->stage && (error = mu_stage_check(env->stage, cancel)) != NULL) return error;
    s = calloc(1, sizeof(*s));
    if (!s) return "cannot allocate scan buffer";
    s->query = *query;
    s->cancel = cancel;
    s->visit = visit;
    s->context = context;
    if (*query->literal && !(s->content = malloc(FILE_LIMIT + 1u))) error = "cannot allocate search buffer";
    else error = scan(s, env);
    result->scanned = s->scanned; result->excluded = s->excluded;
    result->skipped = s->skipped; result->pruned = s->pruned;
    result->entry_limit = s->entry_limit; result->depth_limit = s->depth_limit;
    result->byte_limit = s->byte_limit; result->truncated = s->truncated;
    result->gap_reason = s->gap_reason;
    strcpy(result->gap_path, s->gap_path);
    result->file_close = s->file_close; result->directory_close = s->directory_close;
    free(s->content);
    free(s);
    return error;
}

const char *mu_workspace_complete(const char *workspace, const mu_workspace_id_t *expected, const char *prefix,
    const mu_cancel_t *cancel, mu_workspace_paths_t *paths)
{
    const char *slash = strrchr(prefix, '/'), *name = slash ? slash + 1 : prefix;
    mu_environment_t *env;
    scan_t *s = NULL;
    const char *error = "Invalid path prefix";
    paths->count = 0; paths->partial = 0;
    if (*prefix == '/' || *prefix == '.' || strlen(prefix) >= MU_WORKSPACE_PATH_CAP ||
        strlen(name) > 255 || !mu_local_text((const unsigned char *)prefix, strlen(prefix))) return error;
    s = calloc(1, sizeof(*s));
    if (!s) return "Cannot allocate path scan";
    s->paths = paths; s->cancel = cancel;
    if (slash) memcpy(s->query.directory, prefix, (size_t)(slash - prefix));
    else strcpy(s->query.directory, ".");
    if (!directory_valid(s->query.directory)) goto done;
    strcpy(s->query.pattern, name);
    env = mu_environment_open(&(mu_environment_config_t){.workspace=workspace, .identity=expected});
    if (!env) { error = "Cannot open workspace for completion"; goto done; }
    error = scan(s, env);
    if (mu_environment_close(env)) {
        /* No pending mutation is possible here. Release the consumed root's
         * owner, but keep its first close error visible. */
        (void)mu_environment_close(env);
        error = "Workspace close failed";
    }
    paths->partial = s->gap_reason != NULL;
done:
    if (error) paths->count = 0;
    free(s);
    return error;
}
