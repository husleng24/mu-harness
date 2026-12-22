#define _POSIX_C_SOURCE 200809L
#include "tools/local_tools.h"
#include "tools/workspace.h"
#include "shared/json.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/stat.h>
#include <unistd.h>

static mu_tool_adapter_t tools;
static void *state;
static mu_json_t json;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }

static int append_on_read;
static int fail_open;
int __real_openat64(int, const char *, int, ...);
int __wrap_openat64(int fd, const char *path, int flags, ...)
{
    CHECK(!(flags & O_CREAT));
    if (fail_open && !strcmp(path, "wide")) {
        errno = fail_open;
        fail_open = 0;
        return -1;
    }
    return __real_openat64(fd, path, flags);
}

ssize_t __real_read(int, void *, size_t);
ssize_t __wrap_read(int fd, void *data, size_t size)
{
    ssize_t n = __real_read(fd, data, size);
    if (append_on_read && n > 0) {
        int other = open("wide", O_APPEND | O_WRONLY);
        CHECK(other >= 0 && write(other, "!", 1) == 1 && !close(other));
        append_on_read = 0;
    }
    return n;
}

static void put_bytes(const char *path, const char *text, size_t size)
{
    int fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    CHECK(fd >= 0 && write(fd, text, size) == (ssize_t)size && !close(fd));
}

static void put(const char *path, const char *text) { put_bytes(path, text, strlen(text)); }

static yyjson_val *invoke(const char *name, const char *args, int (*stop)(void *), mu_action_status_t expected)
{
    mu_request_t r = {0};
    mu_cancel_t cancel = {stop, NULL};
    mu_tool_output_t out;
    r.kind = MU_ACTION_REQUEST; r.id = 5;
    r.data.action.action = (mu_action_t){1, bytes(name), bytes(args)};
    CHECK(!tools.validate(state, &r.data.action.action));
    CHECK(!tools.execute(state, &r, &cancel, &out));
    if (out.status != expected)
        fprintf(stderr, "%s %s: status %d, output %.*s\n", name, args, (int)out.status,
                (int)(out.output.size < 128 ? out.output.size : 128), (const char *)out.output.data);
    CHECK(out.request_id == r.id && out.status == expected && out.output.size <= tools.max_output_bytes);
    mu_json_close(&json);
    if (expected == MU_ACTION_ERROR) { CHECK(out.output.size > 0); return NULL; }
    CHECK(mu_json_read(&json, out.output.data, out.output.size, tools.max_output_bytes));
    CHECK(mu_json_tree(yyjson_doc_get_root(json.doc)));
    return yyjson_doc_get_root(json.doc);
}

static yyjson_val *find(const char *args)
{
    return invoke("find_paths", args, NULL, MU_ACTION_OK);
}

static const char *field(yyjson_val *result, size_t index, const char *key)
{
    yyjson_val *row = yyjson_arr_get(yyjson_obj_get(result, "matches"), index);
    const char *value = mu_json_string(yyjson_obj_get(row, key));
    CHECK(value != NULL);
    return value;
}

static int polls;
static int cancel_scan(void *unused) { (void)unused; return ++polls >= 5; }
static void completion(const char *root)
{
    const mu_cancel_t none = {0}, stop = {cancel_scan, NULL};
    mu_workspace_paths_t names;
    const char *invalid[] = {"/", ".hidden", "../", "sub//", "sub/../", "sub/.hidden/", "alias/"};
    char events[1024], path[1025];
    int watch = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    size_t i;
    CHECK(!mkdir("sub", 0700) && !symlink("sub", "alias") && !mkfifo("pipe", 0600));
    put("sub/文 档", "never open");
    put("sub/*literal", ""); put("sub/.hidden", ""); put("hard", "");
    CHECK(!link("hard", "hard2"));
    CHECK(watch >= 0 && inotify_add_watch(watch, "sub/文 档", IN_OPEN | IN_ACCESS) >= 0);
    CHECK(!mu_workspace_complete(root, NULL, "", &none, &names));
    CHECK(names.count == 1 && !names.partial && !strcmp(names.entries[0], "sub/"));
    CHECK(!mu_workspace_complete(root, NULL, "sub/", &none, &names));
    CHECK(names.count == 2 && !strcmp(names.entries[1], "sub/文 档"));
    CHECK(!mu_workspace_complete(root, NULL, "sub/*", &none, &names));
    CHECK(names.count == 1 && !strcmp(names.entries[0], "sub/*literal"));
    CHECK(!mu_workspace_complete(root, NULL, "sub/文", &none, &names));
    CHECK(names.count == 1 && !strcmp(names.entries[0], "sub/文 档"));
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i)
        CHECK(mu_workspace_complete(root, NULL, invalid[i], &none, &names) && !names.count);
    polls = 0;
    CHECK(mu_workspace_complete(root, NULL, "sub/", &stop, &names) && !names.count && polls >= 5);
    CHECK(read(watch, events, sizeof(events)) < 0 && errno == EAGAIN && !close(watch));
    CHECK(!unlink("alias") && !unlink("pipe") && !unlink("hard") && !unlink("hard2"));
    CHECK(!unlink("sub/文 档") && !unlink("sub/*literal") && !unlink("sub/.hidden") && !rmdir("sub"));
    /* A directory suggestion includes its slash and must be usable as the next prefix. */
    for (i = 0; i < 1024; i += 256) {
        memset(path + i, 'x', 255);
        path[i + 255] = 0;
        CHECK(!mkdir(path, 0700));
        path[i + 255] = '/';
    }
    path[1024] = 0;
    CHECK(mu_workspace_complete(root, NULL, path, &none, &names) && !names.count);
    path[768] = 0;
    CHECK(!mu_workspace_complete(root, NULL, path, &none, &names) && names.partial && !names.count);
    path[768] = 'x';
    for (i = 1024; i; i -= 256) {
        path[i - 1] = 0;
        CHECK(!rmdir(path));
    }
}
static int change_directory(void *unused)
{
    (void)unused;
    if (++polls == 4) put("changed", "");
    return 0;
}
static int move_parent(void *unused)
{
    (void)unused;
    if (++polls == 2) CHECK(!rename("b", "moved"));
    return 0;
}

static void discover_then_read(const char *args, const char *expected)
{
    char range[256];
    yyjson_val *r = find(args);
    const char *path = field(r, 0, "path");
    int n = snprintf(range, sizeof(range), "{\"path\":\"%s\",\"offset\":0,\"length\":1}", path);
    CHECK(n > 0 && (size_t)n < sizeof(range));
    r = invoke("read_file", range, NULL, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(r, "content"), expected));
}

static void paths(void)
{
    static const char all[] = "{\"directory\":\".\",\"pattern\":\"*\"}";
    static const char sources[] = "{\"directory\":\".\",\"pattern\":\"**/*.c\"}";
    static const char *invalid[] = {
        "{}", "{\"directory\":\"..\",\"pattern\":\"*\"}", "{\"directory\":\"/tmp\",\"pattern\":\"*\"}",
        "{\"directory\":\"a/../b\",\"pattern\":\"*\"}", "{\"directory\":\".git\",\"pattern\":\"*\"}",
        "{\"directory\":\"\",\"pattern\":\"*\"}", "{\"directory\":\".//tmp\",\"pattern\":\"*\"}",
        "{\"directory\":\"./../b\",\"pattern\":\"*\"}", "{\"directory\":\"./.git\",\"pattern\":\"*\"}",
        "{\"directory\":\"./a/./b\",\"pattern\":\"*\"}", "{\"directory\":\"./a//\",\"pattern\":\"*\"}",
        "{\"directory\":\"/\",\"pattern\":\"*\"}", "{\"directory\":\"./a//b/\",\"pattern\":\"*\"}",
        "{\"directory\":\"./.git/\",\"pattern\":\"*\"}", "{\"directory\":\"a/../\",\"pattern\":\"*\"}",
        "{\"directory\":\".\",\"pattern\":\"a/b\"}", "{\"directory\":\".\",\"pattern\":\"\"}",
        "{\"directory\":\".\",\"pattern\":\"*\",\"pattern\":\"*\"}", "{\"directory\":\".\",\"pattern\":\"*\",\"x\":1}"
    };
    yyjson_val *r;
    size_t i;
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        mu_action_t bad = {1, bytes("find_paths"), bytes(invalid[i])};
        CHECK(tools.validate(state, &bad));
    }
    {
        char dir[MU_WORKSPACE_PATH_CAP + 1], args[sizeof(dir) + 64];
        mu_action_t bad = {1, bytes("find_paths"), {0}};
        for (i = 0; i < sizeof(dir) - 1; ++i) dir[i] = i % 2 ? '/' : '.';
        dir[i] = 0;
        CHECK(snprintf(args, sizeof(args), "{\"directory\":\"%s\",\"pattern\":\"*\"}", dir) > 0);
        bad.arguments = bytes(args);
        CHECK(tools.validate(state, &bad));
    }
    r = find(all);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    CHECK(!mkdir("z", 0700) && !mkdir("a", 0700) && !mkdir(".git", 0700));
    put("z/unit.c", "z"); put("a/unit.c", "a"); put(".git/secret.c", "hidden"); put(".x", "hidden");
    put("loose", "linked"); CHECK(!link("loose", "hard.c"));
    CHECK(!mkfifo("fifo", 0600) && !symlink("a", "shortcut") && !symlink("..", "outside"));
    r = find(all);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 2);
    CHECK(!strcmp(field(r, 0, "path"), "a") && !strcmp(field(r, 1, "path"), "z"));
    CHECK(!strcmp(field(r, 0, "type"), "directory"));
    r = find(sources);
    CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 2 && !strcmp(field(r, 0, "path"), "a/unit.c"));
    CHECK(!strcmp(field(r, 1, "path"), "z/unit.c") && !strcmp(field(r, 1, "type"), "file"));
    discover_then_read(sources, "a");
    discover_then_read("{\"directory\":\"./\",\"pattern\":\"**/*.c\"}", "a");
    discover_then_read("{\"directory\":\"./z\",\"pattern\":\"*.c\"}", "z");
    discover_then_read("{\"directory\":\"./a/\",\"pattern\":\"*\"}", "a");
    discover_then_read("{\"directory\":\"z/\",\"pattern\":\"**/*.c\"}", "z");
    r = invoke("search_text", "{\"directory\":\"././z/\",\"query\":\"z\",\"file_pattern\":\"*.c\"}", NULL, MU_ACTION_OK);
    CHECK(!strcmp(field(r, 0, "path"), "z/unit.c"));
    (void)invoke("find_paths", "{\"directory\":\"outside/\",\"pattern\":\"*\"}", NULL, MU_ACTION_ERROR);
    (void)invoke("find_paths", "{\"directory\":\"shortcut/\",\"pattern\":\"*\"}", NULL, MU_ACTION_ERROR);
    (void)invoke("find_paths", "{\"directory\":\"./outside\",\"pattern\":\"*\"}", NULL, MU_ACTION_ERROR);
    CHECK(!rename("a", "b"));
    r = find(sources);
    CHECK(!strcmp(field(r, 0, "path"), "b/unit.c"));
    CHECK(!rename("z/unit.c", "b/other.c"));
    discover_then_read(sources, "z");
    CHECK(!rename("b/other.c", "z/unit.c"));
    (void)invoke("find_paths", "{\"directory\":\"outside\",\"pattern\":\"*\"}", NULL, MU_ACTION_ERROR);
    (void)invoke("find_paths", all, cancel_scan, MU_ACTION_ERROR);
    CHECK(polls >= 5);
    polls = 0;
    (void)invoke("find_paths", all, change_directory, MU_ACTION_ERROR);
    CHECK(!unlink("changed"));
    CHECK(!mkdir("b/nested", 0700));
    put("b/nested/leaf", "stale");
    polls = 0;
    (void)invoke("find_paths", "{\"directory\":\"b/nested\",\"pattern\":\"*\"}", move_parent, MU_ACTION_ERROR);
    CHECK(!rename("moved", "b") && !unlink("b/nested/leaf") && !rmdir("b/nested"));
    if (geteuid() != 0) {
        CHECK(!chmod("b", 0000));
        r = find(sources);
        CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_get_uint(yyjson_obj_get(r, "skipped")) == 1);
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "path"), "b"));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "reason"), "open_directory"));
        CHECK(!chmod("b", 0700));
    }
    CHECK(!unlink("shortcut") && !unlink("outside") && !unlink("fifo") && !unlink("hard.c") && !unlink("loose"));
    CHECK(!unlink(".git/secret.c") && !rmdir(".git") && !unlink(".x"));
    CHECK(!unlink("b/unit.c") && !rmdir("b") && !unlink("z/unit.c") && !rmdir("z"));
}

static void limits(void)
{
    static const char all[] = "{\"directory\":\".\",\"pattern\":\"**/*\"}";
    char path[256];
    size_t i;
    yyjson_val *r;
    for (i = 0; i < 129; ++i) {
        CHECK(snprintf(path, sizeof(path), "%zu", i) > 0);
        put(path, "");
    }
    r = find(all);
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_is_true(yyjson_obj_get(r, "truncated")));
    CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 128);
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "path"), "99"));
    for (i = 0; i < 129; ++i) {
        CHECK(snprintf(path, sizeof(path), "%zu", i) > 0 && !unlink(path));
    }
    /* Escaped paths hit the encoded-byte cap before the row cap. */
    memset(path, 1, 240);
    for (i = 0; i < 32; ++i) {
        CHECK(snprintf(path + 240, 16, "%zu", i) > 0);
        put(path, "");
    }
    r = find(all);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "truncated")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) < 32);
    CHECK(strlen(field(r, 0, "path")) == 241);
    for (i = 0; i < 32; ++i)
        CHECK(snprintf(path + 240, 16, "%zu", i) > 0 && !unlink(path));
    path[0] = 0;
    for (i = 0; i < 17; ++i) {
        strcat(path, i ? "/d" : "d");
        CHECK(!mkdir(path, 0700));
    }
    r = find(all);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "depth_limit")) && yyjson_is_false(yyjson_obj_get(r, "complete")));
    for (i = 17; i; --i) { path[2*i-1] = 0; CHECK(!rmdir(path)); }
    for (i = 0; i < 4097; ++i) {
        CHECK(snprintf(path, sizeof(path), ".%zu", i) > 0);
        put(path, "");
    }
    r = find(all);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "entry_limit")) && yyjson_is_false(yyjson_obj_get(r, "complete")));
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "scanned")) == 4096 && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "path"), "."));
    for (i = 0; i < 4097; ++i)
        CHECK(snprintf(path, sizeof(path), ".%zu", i) > 0 && !unlink(path));
}

static yyjson_val *search(const char *args)
{
    return invoke("search_text", args, NULL, MU_ACTION_OK);
}

static void dependency_roots(void)
{
    const char *text = "{\"directory\":\".\",\"query\":\"sample\",\"file_pattern\":\"*.ts\"}";
    int watch = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    char events[512];
    yyjson_val *r;
    CHECK(!mkdir("lib", 0700) && !mkdir("lib/node_modules", 0700) && !mkdir("node_modules", 0700));
    CHECK(!mkdir("node_modules-old", 0700));
    put("node_modules/package.ts", "sample"); put("lib/node_modules/nested.ts", "sample");
    put("node_modules-old/own.ts", "sample");
    CHECK(watch >= 0 && inotify_add_watch(watch, "node_modules", IN_OPEN | IN_ACCESS) >= 0);
    CHECK(inotify_add_watch(watch, "lib/node_modules", IN_OPEN | IN_ACCESS) >= 0);
    r = search(text);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1);
    CHECK(!strcmp(field(r, 0, "path"), "node_modules-old/own.ts"));
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "node_modules_pruned")) == 2);
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "scanned")) == 5);
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "files_searched")) == 1);
    CHECK(!yyjson_obj_get(r, "hint"));
    r = search("{\"directory\":\".\",\"query\":\"absent\",\"file_pattern\":\"*.py\"}");
    CHECK(yyjson_is_str(yyjson_obj_get(r, "hint")) && strstr(yyjson_get_str(yyjson_obj_get(r, "hint")), "file_pattern"));
    CHECK(yyjson_is_uint(yyjson_obj_get(r, "files_searched")) && !yyjson_get_uint(yyjson_obj_get(r, "files_searched")));
    CHECK(!yyjson_arr_size(yyjson_obj_get(r, "matches")) && yyjson_is_true(yyjson_obj_get(r, "complete")));
    r = search("{\"directory\":\".\",\"query\":\"absent\",\"file_pattern\":\"*.ts\"}");
    CHECK(yyjson_is_str(yyjson_obj_get(r, "hint")) && strstr(yyjson_get_str(yyjson_obj_get(r, "hint")), "literal"));
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "files_searched")) == 1);
    CHECK(!yyjson_arr_size(yyjson_obj_get(r, "matches")) && yyjson_is_true(yyjson_obj_get(r, "complete")));
    r = find("{\"directory\":\".\",\"pattern\":\"**/node_modules\"}");
    CHECK(!yyjson_obj_get(r, "files_searched"));
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 2);
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "node_modules_pruned")) == 2);
    CHECK(read(watch, events, sizeof(events)) < 0 && errno == EAGAIN && !close(watch));
    r = find("{\"directory\":\"node_modules\",\"pattern\":\"**/*.ts\"}");
    CHECK(!strcmp(field(r, 0, "path"), "node_modules/package.ts"));
    r = search("{\"directory\":\"lib/node_modules\",\"query\":\"sample\",\"file_pattern\":\"*.ts\"}");
    CHECK(!strcmp(field(r, 0, "path"), "lib/node_modules/nested.ts"));
    CHECK(!unlink("node_modules/package.ts") && !unlink("lib/node_modules/nested.ts") && !unlink("node_modules-old/own.ts"));
    CHECK(!rmdir("lib/node_modules") && !rmdir("lib") && !rmdir("node_modules-old") && !rmdir("node_modules"));
    put("node_modules", "sample");
    r = search("{\"directory\":\".\",\"query\":\"sample\",\"file_pattern\":\"*\"}");
    CHECK(!strcmp(field(r, 0, "path"), "node_modules") && !unlink("node_modules"));
}

static void read_matches(void)
{
    const char code[] = "const base = 13\nfunc scale(x) {\n  return base * x\n}\nprint(scale(3))\n";
    char args[128], wide[8193];
    size_t i;
    yyjson_val *result, *rows;
    put("sample", code);
    result = search("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"scale(\"}");
    CHECK(yyjson_get_uint(yyjson_obj_get(result, "files_searched")) == 1);
    rows = yyjson_obj_get(result, "matches");
    CHECK(yyjson_arr_size(rows) == 2);
    CHECK(!strcmp(field(result, 0, "snippet"), "func scale(x) {"));
    CHECK(!strcmp(field(result, 1, "snippet"), "print(scale(3))"));
    for (i = 0; i < 2; ++i) {
        yyjson_val *item = yyjson_arr_get(rows, i);
        size_t offset = (size_t)yyjson_get_uint(yyjson_obj_get(item, "offset"));
        size_t length = (size_t)yyjson_get_uint(yyjson_obj_get(item, "length"));
        CHECK(offset == 0 && length == sizeof(code) - 1);
        CHECK(snprintf(args, sizeof(args), "{\"path\":\"%s\",\"offset\":%zu,\"length\":%zu}",
                       field(result, i, "path"), offset, length) > 0);
    }
    result = invoke("read_file", args, NULL, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(result, "content"), code));
    CHECK(!unlink("sample"));
    /* The second hit can reuse the first range. The third fits in it but
     * its snippet crosses the boundary, so it needs a fresh window. */
    memset(wide, 'x', sizeof(wide) - 1);
    wide[sizeof(wide) - 1] = 0;
    wide[3000] = wide[3100] = wide[5047] = 'Z';
    put("sample", wide);
    result = search("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"Z\"}");
    rows = yyjson_obj_get(result, "matches");
    CHECK(yyjson_arr_size(rows) == 3);
    for (i = 0; i < 3; ++i) {
        yyjson_val *item = yyjson_arr_get(rows, i);
        CHECK(yyjson_get_uint(yyjson_obj_get(item, "offset")) == (i == 2 ? 2999 : 952));
        CHECK(yyjson_get_uint(yyjson_obj_get(item, "length")) == 4096);
    }
    CHECK(!unlink("sample"));
}

static void text_search(void)
{
    static const char needle[] = "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"中文\"}";
    static const char *invalid[] = {
        "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"\"}", "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"a\\nb\"}",
        "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"a\\u0000b\"}", "{\"directory\":\"../\",\"file_pattern\":\"*\",\"query\":\"x\"}",
        "{\"directory\":\".\",\"query\":\"x\",\"pattern\":\"*\"}",
        "{\"directory\":\".\",\"query\":\"x\"}",
        "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":null}",
        "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":\"\"}",
        "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":\"dir/*.c\"}",
        "{\"directory\":\"a//\",\"query\":\"x\",\"file_pattern\":\"*.c\"}",
        "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":\"*\\u0000.c\"}",
        "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":\"*.c\",\"other\":false}"
    };
    char data[12289], range[256];
    size_t i;
    yyjson_val *r, *rows, *item;
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        mu_action_t a = {1, bytes("search_text"), bytes(invalid[i])};
        CHECK(tools.validate(state, &a));
    }
    memset(data, 'a', sizeof(data)); data[sizeof(data)-1] = 0;
    data[66] = '\n';
    /* Split code points at both raw window boundaries and the snippet edges. */
    memcpy(data + 2046, "甲", 3);
    memcpy(data + 4030, "乙", 3);
    memcpy(data + 4095, "中文", 6);
    memcpy(data + 4164, "丙", 3);
    memcpy(data + 6144, "丁", 3);
    memcpy(data + sizeof(data) - 7, "中文", 6);
    put("wide", data);
    put("overlap", "ababa");
    put("hidden", "中文"); CHECK(!link("hidden", "alias") && !symlink("wide", "sym") && !mkfifo("pipe", 0600));
    r = search(needle); rows = yyjson_obj_get(r, "matches");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(rows) == 2);
    for (i = 0; i < 2; ++i) {
        size_t offset, length, hit;
        int n;
        if (i) { r = search(needle); rows = yyjson_obj_get(r, "matches"); }
        item = yyjson_arr_get(rows, i);
        CHECK(!strcmp(field(r, i, "path"), "wide") && strstr(field(r, i, "snippet"), "中文"));
        CHECK(yyjson_get_uint(yyjson_obj_get(item, "line")) == 2);
        hit = (size_t)yyjson_get_uint(yyjson_obj_get(item, "match_offset"));
        offset = (size_t)yyjson_get_uint(yyjson_obj_get(item, "offset"));
        length = (size_t)yyjson_get_uint(yyjson_obj_get(item, "length"));
        CHECK(hit == (i ? sizeof(data) - 7 : 4095) && offset <= hit && length <= 4096 && offset + length >= hit + 6);
        if (!i) CHECK(offset == 2049 && offset + length == 6144);
        n = snprintf(range, sizeof(range), "{\"path\":\"wide\",\"offset\":%zu,\"length\":%zu}", offset, length);
        CHECK(n > 0 && (size_t)n < sizeof(range));
        r = invoke("read_file", range, NULL, MU_ACTION_OK);
        CHECK(yyjson_get_uint(yyjson_obj_get(r, "bytes")) == length);
        CHECK(!memcmp(mu_json_string(yyjson_obj_get(r, "content")), data + offset, length));
        if (!i) {
            uint64_t next = yyjson_get_uint(yyjson_obj_get(r, "next_offset"));
            CHECK(yyjson_is_true(yyjson_obj_get(r, "more")));
            CHECK(next == offset + length);
            CHECK(snprintf(range, sizeof(range), "{\"path\":\"wide\",\"offset\":%zu,\"length\":3}", (size_t)next) > 0);
            r = invoke("read_file", range, NULL, MU_ACTION_OK);
            CHECK(yyjson_equals_str(yyjson_obj_get(r, "content"), "丁"));
        }
    }
    r = search("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"aba\"}");
    CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 2 && !strcmp(field(r, 0, "path"), "overlap"));
    r = search("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"zzzz\"}");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    r = search("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"aa\"}");
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_is_true(yyjson_obj_get(r, "truncated")));
    CHECK(!unlink("overlap") && !unlink("hidden") && !unlink("alias") && !unlink("pipe") && !unlink("sym"));
    put("bad", "中文\xff");
    r = search(needle);
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_get_uint(yyjson_obj_get(r, "skipped")) == 1);
    CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 2 && !unlink("bad"));
    CHECK(!mkdir("first", 0700) && !mkdir("second", 0700));
    put("first/same", "中文"); put("second/same", "中文");
    r = search("{\"directory\":\"second\",\"file_pattern\":\"*\",\"query\":\"中文\"}");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1);
    CHECK(!strcmp(field(r, 0, "path"), "second/same"));
    r = search("{\"directory\":\"././second\",\"file_pattern\":\"*\",\"query\":\"中文\"}");
    CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1 && !strcmp(field(r, 0, "path"), "second/same"));
    put("first/源码.c", "中文");
    r = search("{\"directory\":\".\",\"query\":\"中文\",\"file_pattern\":\"源*.c\"}");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1);
    CHECK(!strcmp(field(r, 0, "path"), "first/源码.c") && !unlink("first/源码.c"));
    CHECK(!unlink("first/same") && !unlink("second/same") && !rmdir("first") && !rmdir("second"));
    fail_open = EACCES;
    r = search("{\"query\":\"中文\",\"file_pattern\":\"*.c\",\"directory\":\".\"}");
    CHECK(fail_open == EACCES && yyjson_is_true(yyjson_obj_get(r, "complete")));
    r = search(needle);
    CHECK(!fail_open && yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_get_uint(yyjson_obj_get(r, "skipped")) == 1);
    fail_open = EMFILE;
    (void)invoke("search_text", needle, NULL, MU_ACTION_ERROR);
    CHECK(!fail_open);
    polls = 0;
    (void)invoke("search_text", needle, cancel_scan, MU_ACTION_ERROR);
    append_on_read = 1;
    (void)invoke("search_text", needle, NULL, MU_ACTION_ERROR);
    CHECK(!append_on_read && !unlink("wide"));
}

static void byte_limits(void)
{
    static const char args[] = "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"absent\"}";
    const size_t limit = 512u * 1024u;
    char *text = malloc(limit + 1);
    char name[16], query[320];
    size_t i;
    yyjson_val *r;
    CHECK(text);
    memset(text, 't', limit + 1);
    for (i = 256; i <= 257; ++i) {
        mu_action_t action;
        CHECK(snprintf(query, sizeof(query), "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"%.*s\"}", (int)i, text) > 0);
        action = (mu_action_t){1, bytes("search_text"), bytes(query)};
        CHECK(!!tools.validate(state, &action) == (i == 257));
        if (i == 256) {
            put_bytes("full", text, i);
            r = search(query);
            CHECK(yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1 && strlen(field(r, 0, "snippet")) == i);
            CHECK(!unlink("full"));
        }
        CHECK(snprintf(query, sizeof(query), "{\"directory\":\".\",\"query\":\"x\",\"file_pattern\":\"%.*s\"}",
                       (int)i, text) > 0);
        action.arguments = bytes(query);
        CHECK(!!tools.validate(state, &action) == (i == 257));
    }
    put_bytes("oversized", text, limit + 1);
    r = search(args);
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_get_uint(yyjson_obj_get(r, "skipped")) == 1);
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "reason"), "file_limit"));
    r = search("{\"directory\":\".\",\"query\":\"absent\",\"file_pattern\":\"over*\"}");
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_get_uint(yyjson_obj_get(r, "skipped")) == 1);
    r = search("{\"directory\":\".\",\"query\":\"absent\",\"file_pattern\":\"*.py\"}");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    CHECK(!unlink("oversized"));
    put_bytes("binary", "absent\0", 7);
    r = search(args);
    CHECK(!yyjson_obj_get(r, "hint"));
    CHECK(yyjson_is_uint(yyjson_obj_get(r, "files_searched")) && !yyjson_get_uint(yyjson_obj_get(r, "files_searched")));
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    CHECK(!unlink("binary"));
    put("empty", "");
    r = search(args);
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "files_searched")) == 1);
    for (i = 0; i < 16; ++i) {
        CHECK(snprintf(name, sizeof(name), "%zu", i) > 0);
        put_bytes(name, text, limit);
    }
    r = search(args);
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && !yyjson_arr_size(yyjson_obj_get(r, "matches")));
    put("last", "absent");
    r = search(args);
    CHECK(yyjson_is_false(yyjson_obj_get(r, "complete")) && yyjson_is_true(yyjson_obj_get(r, "byte_limit")));
    CHECK(yyjson_get_uint(yyjson_obj_get(r, "files_searched")) == 17 && !yyjson_obj_get(r, "hint"));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(r, "first_gap"), "path"), "last"));
    CHECK(!yyjson_arr_size(yyjson_obj_get(r, "matches")));
    r = search("{\"directory\":\".\",\"query\":\"absent\",\"file_pattern\":\"last\"}");
    CHECK(yyjson_is_true(yyjson_obj_get(r, "complete")) && yyjson_arr_size(yyjson_obj_get(r, "matches")) == 1);
    CHECK(!strcmp(field(r, 0, "path"), "last") && !unlink("last") && !unlink("empty"));
    for (i = 0; i < 16; ++i) CHECK(snprintf(name, sizeof(name), "%zu", i) > 0 && !unlink(name));
    free(text);
}

static void root_identity(const char *root)
{
    struct stat st;
    mu_workspace_id_t expected, wrong;
    mu_local_selection_t selection = {.config = {root, 1000}};
    mu_workspace_paths_t names;
    mu_cancel_t cancel = {0};
    unsigned mask;
    CHECK(!stat(root, &st));
    expected = (mu_workspace_id_t){st.st_dev, st.st_ino};
    for (mask = 0; mask < 8; ++mask) {
        mu_local_scope_t scope = {.write = mask & 1u, .exec = (mask >> 1) & 1u, .search = (mask >> 2) & 1u};
        mu_tool_adapter_t adapter;
        void *owner = NULL;
        selection.expected = &expected;
        adapter = mu_local_select(&selection, scope);
        CHECK(!adapter.open(adapter.configuration, &owner) && owner && !adapter.close(owner));
        wrong = expected;
        if (mask & 1u) wrong.inode ^= 1u;
        else wrong.device ^= 1u;
        selection.expected = &wrong;
        adapter = mu_local_select(&selection, scope);
        owner = NULL;
        CHECK(adapter.open(adapter.configuration, &owner) && !owner);
    }
    CHECK(!mu_workspace_complete(root, &expected, "", &cancel, &names));
    CHECK(mu_workspace_complete(root, &wrong, "", &cancel, &names) && !names.count);
}
int main(void)
{
    char root[] = "/tmp/mu-discovery-XXXXXX";
    mu_local_selection_t local = {.config = {root, 0}};
    CHECK(mkdtemp(root) && !chdir(root));
    root_identity(root);
    tools = mu_local_select(&local, (mu_local_scope_t){.search = 1});
    CHECK(tools.tool_count == 3 && !tools.hidden_count && !tools.open(tools.configuration, &state));
    CHECK(mu_local_is_reader(bytes("read_file")) && mu_local_is_reader(bytes("find_paths")));
    CHECK(mu_local_is_reader(bytes("search_text")));
    CHECK(!mu_local_is_reader(bytes("find_paths2")) && !mu_local_is_reader(bytes("write_file")));
    completion(root);
    paths();
    limits();
    dependency_roots();
    read_matches();
    text_search();
    byte_limits();
    mu_json_close(&json);
    CHECK(!tools.close(state) && !chdir("/") && !rmdir(root));
    return 0;
}
