#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include "local_internal.h"
#include "read_file.h"
#include "workspace.h"
#include "shared/json.h"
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
#define DEPTH_LIMIT 16u
#define FILE_LIMIT (512u * 1024u)
#define READ_LIMIT (8u * 1024u * 1024u)
/* A fully escaped 1023-byte path plus keys, reason and decimal counts. */
#define TRAILER (6u * 1024u + 512u)
typedef struct {
    char directory[MU_WORKSPACE_PATH_CAP];
    char pattern[257], literal[257];
    int recursive;
} query_t;
typedef struct {
    query_t query;
    const mu_cancel_t *cancel;
    char *output;
    mu_workspace_paths_t *paths;
    size_t used, matches, scanned, skipped, excluded, pruned, names;
    int entry_limit, depth_limit, truncated;
    char *content;
    size_t charged, searched;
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

static int parse(mu_local_operation_t op, const mu_action_t *action, query_t *query)
{
    mu_json_t json = {0};
    yyjson_val *root;
    const char *directory, *pattern;
    size_t length;
    int ok = 0;
    if (!mu_json_read(&json, action->arguments.data, action->arguments.size, 8192)) goto done;
    root = yyjson_doc_get_root(json.doc);
    directory = mu_json_string(yyjson_obj_get(root, "directory"));
    if (!mu_json_object(root) || !directory || !*directory ||
        strlen(directory) >= sizeof(query->directory)) goto done;
    /* Charge the original spelling, then return paths usable by read_file. */
    while (!strncmp(directory, "./", 2)) directory += 2;
    if (!*directory) directory = ".";
    /* The starting object is already required to be a directory. Remove
     * just one suffix, keeping "/" absolute and "dir//" invalid. */
    length = strlen(directory);
    if (length > 1 && directory[length - 1] == '/') --length;
    memcpy(query->directory, directory, length);
    query->directory[length] = 0;
    if (!directory_valid(query->directory)) goto done;
    if (op == MU_LOCAL_SEARCH) {
        const char *literal = mu_json_string(yyjson_obj_get(root, "query"));
        if (yyjson_obj_size(root) != 3 || !literal || !*literal ||
            strlen(literal) >= sizeof(query->literal) || strpbrk(literal, "\r\n")) goto done;
        strcpy(query->literal, literal);
        pattern = mu_json_string(yyjson_obj_get(root, "file_pattern"));
        query->recursive = 1;
    } else {
        query->literal[0] = 0;
        pattern = mu_json_string(yyjson_obj_get(root, "pattern"));
        if (yyjson_obj_size(root) != 2 || !pattern) goto done;
        query->recursive = !strncmp(pattern, "**/", 3);
        if (query->recursive) pattern += 3;
    }
    if (!pattern || !*pattern || strlen(pattern) >= sizeof(query->pattern) || strchr(pattern, '/')) goto done;
    strcpy(query->pattern, pattern);
    ok = 1;
done:
    mu_json_close(&json);
    return ok;
}

int mu_discovery_validate(mu_local_operation_t op, const mu_action_t *action)
{
    query_t query;
    return !parse(op, action, &query);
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

/* Each encoded row is committed whole. The suffix always has room to
 * describe any stop, including an exact result-size boundary. */
typedef struct {
    size_t line, position, offset, length;
    mu_bytes_t snippet;
} hit_t;

static int append(scan_t *s, int directory, const hit_t *hit)
{
    mu_json_writer_t w;
    yyjson_mut_val *row;
    char *text;
    size_t size;
    int ok = 0;
    if (!mu_json_writer_open(&w, 32768)) goto done;
    row = yyjson_mut_obj(w.doc);
    if (!row || !yyjson_mut_obj_add_str(w.doc, row, "path", s->path) ||
        !yyjson_mut_obj_add_str(w.doc, row, "type", directory ? "directory" : "file")) goto done;
    if (hit && (!yyjson_mut_obj_add_uint(w.doc, row, "line", hit->line) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "match_offset", hit->position) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "offset", hit->offset) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "length", hit->length) ||
        !yyjson_mut_obj_add_strn(w.doc, row, "snippet", (const char *)hit->snippet.data, hit->snippet.size))) goto done;
    text = yyjson_mut_val_write_opts(row, 0, &w.allocator, &size, NULL);
    if (!text) goto done;
    if (s->matches == MU_WORKSPACE_MATCH_LIMIT || size + (s->matches != 0) > MU_LOCAL_OUTPUT_CAP - TRAILER - s->used) {
        s->truncated = 1; gap(s, "result_limit");
    } else {
        if (s->matches) s->output[s->used++] = ',';
        memcpy(s->output + s->used, text, size);
        s->used += size; ++s->matches;
    }
    ok = 1;
done:
    mu_json_writer_close(&w);
    return ok;
}

static const char *search(scan_t *s, size_t size)
{
    const char *text = s->content;
    size_t width = strlen(s->query.literal), line = 1, start = 0, cursor = 0, end = 0;
    hit_t hit = {0};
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
        left = pos - start > MU_SNIPPET_CONTEXT ? pos - MU_SNIPPET_CONTEXT : start;
        right = pos + width;
        while (right < size && right - (pos + width) < MU_SNIPPET_CONTEXT && text[right] != '\n') ++right;
        while (mu_continuation(text[left])) ++left;
        while (right < size && mu_continuation(text[right])) --right;
        hit.snippet = (mu_bytes_t){(const unsigned char *)text + left, right - left};
        /* Only the snippet travels with the search. Matches arrive in order,
         * so reuse the suggested read until a snippet extends past its end. */
        if (right > end) {
            hit.offset = pos > MU_READ_RANGE_CAP / 2 ? pos - MU_READ_RANGE_CAP / 2 : 0;
            while (mu_continuation(text[hit.offset])) ++hit.offset;
            end = hit.offset + MU_READ_RANGE_CAP;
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
    if (fd == MU_FILE_CLOSE_FAILED) return "{\"error\":\"file close failed\",\"cleanup_error\":\"file_close\"}";
    if (fd < 0) return inaccessible(s, "open_file") ? NULL : "cannot open file during scan";
    if (fstat(fd, &current)) error = "cannot inspect file during scan";
    else if (mu_local_same_file(st, &current))
        rc = mu_local_snapshot(fd, st, s->cancel, s->content, &error);
    if (close(fd) || rc == MU_TEXT_CLOSE_FAILED)
        return "{\"error\":\"file close failed\",\"cleanup_error\":\"file_close\"}";
    if (rc == MU_TEXT_SKIP) { ++s->skipped; gap(s, "unreadable_text"); return NULL; }
    if (rc != MU_TEXT_OK) return error;
    if (fstatat(parent, name, &current, AT_SYMLINK_NOFOLLOW)) return "cannot recheck file during scan";
    if (!mu_local_same_file(st, &current)) return "file changed during scan";
    /* Entries include directories and filtered names. Only a usable text
     * snapshot can establish that this file was actually searched. */
    ++s->searched;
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

/* Completion reports plain diagnostics. Tool consumers also need to tell a
 * failed close apart from an inaccessible path without parsing prose. */
static const char *directory_close_failure(const scan_t *s)
{
    return s->paths ? "directory close failed" :
        "{\"error\":\"directory close failed\",\"cleanup_error\":\"directory_close\"}";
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

static int finish(scan_t *s)
{
    char files[48] = "";
    const char *hint = "";
    int n;
    if (s->query.literal[0]) {
        n = snprintf(files, sizeof(files), ",\"files_searched\":%zu", s->searched);
        if (n < 0 || (size_t)n >= sizeof(files)) return 0;
        if (!s->gap_reason && !s->matches) {
            hint = s->searched ?
                ",\"hint\":\"No exact match. Try a shorter case-sensitive literal or read a likely source file.\"" :
                ",\"hint\":\"No text files searched. Check directory or use file_pattern '*'.\"";
        }
    }
    n = snprintf(s->output + s->used, TRAILER,
        "],\"complete\":%s,\"scanned\":%zu%s%s,\"excluded\":%zu,\"skipped\":%zu,\"node_modules_pruned\":%zu,"
        "\"entry_limit\":%s,\"depth_limit\":%s,\"byte_limit\":%s,\"truncated\":%s,\"first_gap\":",
        s->gap_reason ? "false" : "true", s->scanned, files, hint, s->excluded, s->skipped, s->pruned,
        s->entry_limit ? "true" : "false", s->depth_limit ? "true" : "false",
        s->byte_limit ? "true" : "false", s->truncated ? "true" : "false");
    if (n < 0 || (size_t)n >= TRAILER - 5) return 0;
    s->used += (size_t)n;
    if (s->gap_reason) {
        mu_json_writer_t w;
        yyjson_mut_val *value;
        int ok = mu_json_writer_open(&w, 32768) && (value = yyjson_mut_obj(w.doc)) &&
            yyjson_mut_obj_add_str(w.doc, value, "path", s->gap_path) &&
            yyjson_mut_obj_add_str(w.doc, value, "reason", s->gap_reason) &&
            mu_json_write(&w, value, s->output + s->used, MU_LOCAL_OUTPUT_CAP - s->used);
        mu_json_writer_close(&w);
        if (!ok) return 0;
        s->used += strlen(s->output + s->used);
    } else {
        memcpy(s->output + s->used, "null", 4); s->used += 4;
    }
    s->output[s->used++] = '}';
    return 1;
}

static const char *scan(scan_t *s, mu_files_t *files)
{
    const char *error;
    struct stat before, after;
    int fd;
    if (cancelled(s)) return "scan cancelled";
    fd = mu_files_directory(files, s->query.directory);
    if (fd == MU_FD_CLOSE_FAILED) return directory_close_failure(s);
    if (fd < 0) return "cannot open workspace directory";
    if (fstat(fd, &before)) return close(fd) ? directory_close_failure(s) : "cannot inspect workspace directory";
    if (strcmp(s->query.directory, ".")) strcpy(s->path, s->query.directory);
    error = walk(s, fd, &before, 1);
    if (error) return error;
    /* Moving an ancestor need not change the scanned inode itself. */
    if (*s->path) {
        fd = mu_files_directory(files, s->path);
        if (fd == MU_FD_CLOSE_FAILED) return directory_close_failure(s);
        if (fd < 0 || fstat(fd, &after) || !mu_local_same_file(&before, &after))
            error = "start directory changed during scan";
        if (fd >= 0 && close(fd)) error = directory_close_failure(s);
        if (error) return error;
    }
    return cancelled(s) ? "scan cancelled" : NULL;
}

const char *mu_workspace_complete(const char *workspace, const mu_workspace_id_t *expected, const char *prefix,
    const mu_cancel_t *cancel, mu_workspace_paths_t *paths)
{
    const char *slash = strrchr(prefix, '/'), *name = slash ? slash + 1 : prefix;
    mu_files_t *files = NULL;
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
    if (mu_files_open(workspace, expected, &files)) { error = "Cannot open workspace for completion"; goto done; }
    error = scan(s, files);
    if (mu_files_close(files)) {
        /* No pending mutation is possible here. Release the consumed root's
         * owner, but keep its first close error visible. */
        (void)mu_files_close(files);
        error = "Workspace close failed";
    }
    paths->partial = s->gap_reason != NULL;
done:
    if (error) paths->count = 0;
    free(s);
    return error;
}

int mu_discovery_execute(mu_files_t *files, mu_local_operation_t op, const mu_request_t *request, const mu_cancel_t *cancel,
                         char output[MU_LOCAL_OUTPUT_CAP], mu_tool_output_t *out)
{
    static const char header[] = "{\"matches\":[";
    scan_t *s = calloc(1, sizeof(*s));
    const char *error = "cannot allocate scan buffer";
    *out = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {NULL, 0}};
    if (!s) goto done;
    s->output = output; s->cancel = cancel;
    error = "invalid discovery arguments";
    if (!parse(op, &request->data.action.action, &s->query)) goto done;
    if (s->query.literal[0] && !(s->content = malloc(FILE_LIMIT + 1))) { error = "cannot allocate search buffer"; goto done; }
    memcpy(output, header, sizeof(header) - 1); s->used = sizeof(header) - 1;
    error = scan(s, files);
    if (error) goto done;
    if (!finish(s)) { error = "cannot encode scan result"; goto done; }
    out->status = MU_ACTION_OK;
    out->output = (mu_bytes_t){(const unsigned char *)output, s->used};
done:
    if (s) free(s->content);
    free(s);
    if (error) out->output = (mu_bytes_t){(const unsigned char *)error, strlen(error)};
    return 0;
}
