#define _GNU_SOURCE
#include "tools/local_tools.h"
#include "tools/read_file.h"
#include "shared/json.h"
#include "check.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

static int sync_fault, write_fault, short_write, close_fault, unlink_fault, create_race, cancel_after_sync, cancelled_flag, uncertain_rename;
static int directory_close_fault, closed_directory, read_close_fault, reopen_fault;
static int grow_on_reopen;
static size_t cancel_queries, cancel_at;
static const char *change_on_sync;
ssize_t __real_write(int fd, const void *data, size_t size);
int __real_fsync(int fd);
int __real_close(int fd);
int __real_unlinkat(int fd, const char *path, int flags);
int __real_renameat2(int a, const char *old, int b, const char *next, unsigned int flags);

ssize_t __wrap_write(int fd, const void *data, size_t size)
{
    if (write_fault) { write_fault = 0; errno = ENOSPC; return -1; }
    if (short_write && size > 1) { short_write = 0; return __real_write(fd, data, 1); }
    return __real_write(fd, data, size);
}
int __wrap_fsync(int fd)
{
    struct stat info;
    CHECK(fstat(fd, &info) == 0);
    if (change_on_sync != NULL && S_ISREG(info.st_mode)) {
        int target = open(change_on_sync, O_WRONLY | O_TRUNC);
        change_on_sync = NULL;
        CHECK(target >= 0 && __real_write(target, "external\n", 9) == 9 && __real_close(target) == 0);
    }
    if ((sync_fault == 1 && S_ISREG(info.st_mode)) || (sync_fault == 2 && S_ISDIR(info.st_mode))) {
        sync_fault = 0; errno = EIO; return -1;
    }
    if (cancel_after_sync && S_ISDIR(info.st_mode)) { cancel_after_sync = 0; cancelled_flag = 1; }
    return __real_fsync(fd);
}
int __real_open64(const char *path, int flags, ...);
int __wrap_open64(const char *path, int flags, ...)
{
    mode_t mode = 0;
    if (reopen_fault && !strncmp(path, "/proc/self/fd/", 14)) { errno = EIO; return -1; }
    if (grow_on_reopen && !strncmp(path, "/proc/self/fd/", 14)) {
        int fd = __real_open64(path, O_WRONLY | O_APPEND);
        grow_on_reopen = 0;
        CHECK(fd >= 0 && __real_write(fd, "more", 4) == 4 && !__real_close(fd));
    }
    if (flags & O_CREAT || (flags & O_TMPFILE) == O_TMPFILE) {
        va_list ap;
        va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap);
    }
    return __real_open64(path, flags, mode);
}
int __wrap_close(int fd)
{
    struct stat info;
    if (reopen_fault && (fcntl(fd, F_GETFL) & O_PATH)) {
        reopen_fault = 0;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    if (directory_close_fault && fstat(fd, &info) == 0 && S_ISDIR(info.st_mode)) {
        directory_close_fault = 0; closed_directory = fd;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    if ((close_fault || read_close_fault) && fstat(fd, &info) == 0 && S_ISREG(info.st_mode) &&
        (fcntl(fd, F_GETFL) & (O_ACCMODE | O_PATH)) == (read_close_fault ? O_RDONLY : O_RDWR)) {
        close_fault = read_close_fault = 0;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    return __real_close(fd);
}
int __wrap_unlinkat(int fd, const char *path, int flags)
{
    if (unlink_fault && strncmp(path, ".mu-write-", 10) == 0) { --unlink_fault; errno = EACCES; return -1; }
    return __real_unlinkat(fd, path, flags);
}
int __wrap_renameat2(int a, const char *old, int b, const char *next, unsigned int flags)
{
    if (create_race) {
        int fd = openat(b, next, O_CREAT | O_EXCL | O_WRONLY, 0600);
        create_race = 0;
        CHECK(fd >= 0 && __real_write(fd, "other", 5) == 5 && __real_close(fd) == 0);
    }
    if (uncertain_rename) {
        uncertain_rename = 0;
        CHECK(__real_renameat2(a, old, b, next, flags) == 0);
        errno = EIO; return -1;
    }
    return __real_renameat2(a, old, b, next, flags);
}
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void save(const char *path, const void *text, size_t size)
{
    int fd = open(path, O_CREAT | O_TRUNC | O_WRONLY, 0600);
    CHECK(fd >= 0 && __real_write(fd, text, size) == (ssize_t)size && __real_close(fd) == 0);
}
static void contents(const char *path, const char *expected)
{
    char data[8192];
    int fd = open(path, O_RDONLY);
    ssize_t n;
    CHECK(fd >= 0);
    n = read(fd, data, sizeof(data));
    CHECK(n >= 0 && (size_t)n == strlen(expected) && memcmp(data, expected, (size_t)n) == 0 && close(fd) == 0);
}
static char *arguments(const char *path, const char *before, const char *after, int overwrite)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root;
    char *result;
    CHECK(doc != NULL && (root = yyjson_mut_obj(doc)) != NULL);
    yyjson_mut_doc_set_root(doc, root);
    CHECK(yyjson_mut_obj_add_str(doc, root, "path", path));
    if (before != NULL) {
        CHECK(yyjson_mut_obj_add_str(doc, root, "old_text", before));
        CHECK(yyjson_mut_obj_add_str(doc, root, "new_text", after));
    } else {
        CHECK(yyjson_mut_obj_add_str(doc, root, "content", after));
        CHECK(yyjson_mut_obj_add_bool(doc, root, "overwrite", overwrite != 0));
    }
    result = yyjson_mut_write(doc, 0, NULL);
    CHECK(result != NULL);
    yyjson_mut_doc_free(doc);
    return result;
}
static int cancel_now(void *context) { (void)context; return 1; }
static int cancel_flag(void *context)
{
    (void)context;
    return cancelled_flag || (cancel_at != 0 && ++cancel_queries >= cancel_at);
}
static mu_tool_output_t invoke(mu_tool_adapter_t *tools, void *state, const char *name, const char *args, int cancelled)
{
    mu_request_t request = {0};
    mu_cancel_t cancel = {cancelled ? cancel_now : cancel_flag, NULL};
    mu_tool_output_t out;
    request.kind = MU_ACTION_REQUEST; request.id = 91;
    request.data.action.action = (mu_action_t){1, bytes(name), bytes(args)};
    CHECK(tools->validate(state, &request.data.action.action) == 0);
    CHECK(tools->execute(state, &request, &cancel, &out) == 0);
    CHECK(out.request_id == 91 && out.output.size <= tools->max_output_bytes);
    return out;
}
static mu_tool_output_t mutate(mu_tool_adapter_t *tools, void *state, const char *path, const char *before, const char *after, int overwrite)
{
    char *args = arguments(path, before, after, overwrite);
    mu_tool_output_t out = invoke(tools, state, before == NULL ? "write_file" : "edit_file", args, 0);
    free(args);
    return out;
}
static void result(mu_tool_output_t out, mu_action_status_t status, int applied, int durable, const char *error)
{
    mu_json_t json = {0};
    yyjson_val *root;
    CHECK(out.status == status && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_is_bool(yyjson_obj_get(root, "applied")) && yyjson_get_bool(yyjson_obj_get(root, "applied")) == (applied != 0));
    CHECK(yyjson_get_bool(yyjson_obj_get(root, "durability_confirmed")) == (durable != 0));
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "error"), error));
    CHECK((yyjson_obj_get(root, "first_match_offsets") != NULL) == !strcmp(error, "multiple_matches"));
    mu_json_close(&json);
}
static void ambiguous(mu_tool_output_t out, size_t first, size_t second)
{
    mu_json_t json = {0};
    yyjson_val *root, *matches, *left, *right;
    result(out, MU_ACTION_ERROR, 0, 0, "multiple_matches");
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_is_null(yyjson_obj_get(root, "change")));
    matches = yyjson_obj_get(root, "first_match_offsets");
    CHECK(yyjson_arr_size(matches) == 2);
    left = yyjson_arr_get_first(matches); right = yyjson_arr_get_last(matches);
    CHECK(yyjson_is_uint(left) && yyjson_get_uint(left) == first);
    CHECK(yyjson_is_uint(right) && yyjson_get_uint(right) == second);
    mu_json_close(&json);
}
static void check_preview(mu_tool_output_t out, size_t start, const char *before, size_t left,
                          const char *after, size_t right)
{
    mu_json_t json = {0};
    yyjson_val *change, *a, *b;
    result(out, MU_ACTION_OK, 1, 1, "none");
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    change = yyjson_obj_get(yyjson_doc_get_root(json.doc), "change");
    a = yyjson_obj_get(change, "before_preview"); b = yyjson_obj_get(change, "after_preview");
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "before_bytes")) == strlen(before));
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "after_bytes")) == strlen(after));
    CHECK(yyjson_is_true(yyjson_obj_get(change, "preview_truncated")));
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "preview_offset")) == start);
    CHECK(yyjson_get_len(a) == left && !memcmp(yyjson_get_str(a), before + start, left));
    CHECK(yyjson_get_len(b) == right && !memcmp(yyjson_get_str(b), after + start, right));
    mu_json_close(&json);
}
static size_t temporaries(const char *root)
{
    DIR *directory = opendir(root);
    struct dirent *entry;
    size_t n = 0;
    CHECK(directory != NULL);
    while ((entry = readdir(directory)) != NULL) if (strncmp(entry->d_name, ".mu-write-", 10) == 0) ++n;
    CHECK(closedir(directory) == 0);
    return n;
}
static void discovery_cleanup(const char *root)
{
    mu_local_selection_t selection = {.config = {root, 0}};
    mu_tool_adapter_t tools = mu_local_select(&selection, (mu_local_scope_t){.search = 1});
    mu_tool_output_t out;
    mu_json_t json = {0};
    void *state = NULL;
    CHECK(!tools.open(tools.configuration, &state));
    read_close_fault = 1;
    out = invoke(&tools, state, "search_text", "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"failed\"}", 0);
    CHECK(!read_close_fault && out.status == MU_ACTION_ERROR &&
          mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
    mu_json_close(&json);
    /* Closing the parent fails even when the child itself is absent. */
    directory_close_fault = 1;
    out = invoke(&tools, state, "find_paths", "{\"directory\":\"absent\",\"pattern\":\"*\"}", 0);
    CHECK(!directory_close_fault && out.status == MU_ACTION_ERROR &&
          mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "directory_close"));
    mu_json_close(&json);
    CHECK(!tools.close(state));
}
int main(void)
{
    char root[] = "/tmp/mu-mutations-XXXXXX", path[256], link_path[256];
    mu_local_tools_config_t config;
    mu_tool_adapter_t tools, read_only;
    void *state = NULL, *reader = NULL, *bad = (void *)1;
    mu_tool_output_t out;
    struct stat info, original;
    size_t i;
    const char *invalid[] = {"{}", "{\"path\":\"f\",\"content\":\"x\"}",
        "{\"path\":\"f\",\"content\":\"x\",\"overwrite\":1}",
        "{\"path\":\"f\",\"content\":\"x\",\"overwrite\":false,\"extra\":1}",
        "{\"path\":\"f\",\"path\":\"g\",\"content\":\"x\",\"overwrite\":false}",
        "{\"path\":\"f\",\"content\":\"\\u0000\",\"overwrite\":false}"};
    CHECK(mkdtemp(root) != NULL);
    CHECK(snprintf(path, sizeof(path), "%s/f", root) > 0 && snprintf(link_path, sizeof(link_path), "%s/link", root) > 0);
    config = (mu_local_tools_config_t){root, 2000}; tools = mu_local_tools(&config);
    CHECK(tools.tool_count == 4 && tools.open(tools.configuration, &state) == 0 && state != NULL);
    for (i = 0; i < tools.tool_count; ++i) {
        mu_json_t json = {0}; size_t j;
        CHECK(mu_json_read(&json, tools.tools[i].parameters_schema.data, tools.tools[i].parameters_schema.size, 8192));
        CHECK(yyjson_is_false(yyjson_obj_get(yyjson_doc_get_root(json.doc), "additionalProperties")));
        mu_json_close(&json);
        for (j = 0; j < i; ++j) CHECK(tools.tools[i].name.size != tools.tools[j].name.size ||
            memcmp(tools.tools[i].name.data, tools.tools[j].name.data, tools.tools[i].name.size) != 0);
    }
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        mu_action_t action = {1, bytes("write_file"), bytes(invalid[i])};
        CHECK(tools.validate(state, &action) != 0);
    }
    {
        const char *paths[] = {"../f", "/tmp/f", "a//f", "a/./f", "a/../f", "f/", ""};
        for (i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
            char *args = arguments(paths[i], NULL, "x", 0);
            mu_action_t action = {1, bytes("write_file"), bytes(args)};
            CHECK(tools.validate(state, &action) != 0); free(args);
        }
    }
    read_only = mu_read_file_tools(root);
    CHECK(read_only.open(read_only.configuration, &reader) == 0);
    { mu_action_t action = {1, bytes("write_file"), bytes("{}")} ; CHECK(read_only.validate(reader, &action) != 0); }
    CHECK(read_only.close(reader) == 0);
    {
        const char *args = "{\"path\":\"f\",\"offset\":0,\"length\":128}";
        mu_json_t json = {0};
        save(path, "file close failed", 17);
        discovery_cleanup(root);
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "content"), "file close failed"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"));
        mu_json_close(&json);
        read_close_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!read_close_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
        mu_json_close(&json);
        directory_close_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!directory_close_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "directory_close"));
        mu_json_close(&json);
        reopen_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!reopen_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "error"),
                                "cannot reopen inspected file; /proc/self/fd is required"));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_open"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
        mu_json_close(&json);
        reopen_fault = 1;
        out = invoke(&tools, state, "read_file", "{\"path\":\"f\",\"offset\":50,\"length\":1}", 0);
        CHECK(!reopen_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_open"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        mu_json_close(&json);
        grow_on_reopen = 1;
        out = invoke(&tools, state, "read_file", "{\"path\":\"f\",\"offset\":18,\"length\":1}", 0);
        CHECK(!grow_on_reopen && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_changed"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        mu_json_close(&json);
        CHECK(!unlink(path));
    }
    {
        mode_t mask = umask(0777);
        out = mutate(&tools, state, "f", NULL, "one\ntwo\n", 0);
        (void)umask(mask);
        result(out, MU_ACTION_OK, 1, 1, "none");
    }
    CHECK(stat(path, &info) == 0 && (info.st_mode & 0777) == 0600);
    result(mutate(&tools, state, "f", NULL, "wrong", 0), MU_ACTION_ERROR, 0, 0, "already_exists");
    contents(path, "one\ntwo\n"); CHECK(chmod(path, 0750) == 0);
    result(mutate(&tools, state, "f", "two", "three", 0), MU_ACTION_OK, 1, 1, "none");
    contents(path, "one\nthree\n"); CHECK(stat(path, &info) == 0 && (info.st_mode & 0777) == 0750);
    original = info;
    {
        mu_json_t doc = {0};
        const char *hint;
        out = mutate(&tools, state, "f", "three", "three", 0);
        result(out, MU_ACTION_OK, 0, 0, "none");
        CHECK(mu_json_read(&doc, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        hint = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(doc.doc), "hint"));
        CHECK(hint && strstr(hint, "old_text and new_text are identical"));
        mu_json_close(&doc);
    }
    CHECK(stat(path, &info) == 0 && info.st_ino == original.st_ino);
    result(mutate(&tools, state, "f", "absent", "x", 0), MU_ACTION_ERROR, 0, 0, "no_match");
    {
        const size_t sizes[] = {63, 64, 65, 255, 256, 257, 4096};
        char text[4096 + 201], pattern[4096 + 1];
        size_t j;
        for (j = 0; j < sizeof(sizes) / sizeof(sizes[0]); ++j) {
            size_t length = sizes[j];
            memset(text, 'a', length + 200); text[length + 200] = 0;
            memset(pattern, 'a', length); pattern[length] = 0;
            save(path, text, length + 200);
            ambiguous(mutate(&tools, state, "f", pattern, "x", 1), 0, 1);
            pattern[length - 1] = 'b';
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "no_match");
            cancel_queries = 0; cancel_at = 100;
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "cancelled");
            CHECK(cancel_queries >= cancel_at); cancel_at = 0;
            contents(path, text); CHECK(temporaries(root) == 0);
            /* A long partial match must not hide the only match at EOF. */
            text[length + 199] = 'b';
            save(path, text, length + 200);
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_OK, 1, 1, "none");
            text[200] = 'x'; text[201] = 0;
            contents(path, text);
        }
        /* The first matching prefix fails. Both full hits overlap later. */
        memset(pattern, 'a', 65); pattern[65] = 0;
        memset(text, 'a', 131); text[64] = 'b'; text[131] = 0;
        save(path, text, 131);
        ambiguous(mutate(&tools, state, "f", pattern, "x", 1), 65, 66);
        contents(path, text);
    }
    {
        const char sample[] = "μfirst=x\nsecond=x\nthird=x\n";
        save(path, sample, sizeof(sample) - 1);
        ambiguous(mutate(&tools, state, "f", "=x", "=y", 0), 7, 16);
        contents(path, sample);
        result(mutate(&tools, state, "f", "second=x", "second=y", 0), MU_ACTION_OK, 1, 1, "none");
        contents(path, "μfirst=x\nsecond=y\nthird=x\n");
    }
    save(path, "aaa", 3);
    result(mutate(&tools, state, "f", "aa", "x", 0), MU_ACTION_ERROR, 0, 0, "multiple_matches"); contents(path, "aaa");
    {
        mu_json_t json = {0};
        mu_tool_output_t missed;
        save(path, "one\ntwo", 7);
        missed = mutate(&tools, state, "f", "one\\ntwo", "other", 0);
        result(missed, MU_ACTION_ERROR, 0, 0, "no_match");
        CHECK(mu_json_read(&json, missed.output.data, missed.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_is_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "hint")));
        CHECK(strstr(mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), "hint")), "literal backslash"));
        mu_json_close(&json);
        contents(path, "one\ntwo");
        result(mutate(&tools, state, "f", "one\ntwo", "one\\ntwo", 0), MU_ACTION_OK, 1, 1, "none");
        contents(path, "one\\ntwo");
        result(mutate(&tools, state, "f", "one\\ntwo", "aaa", 0), MU_ACTION_OK, 1, 1, "none");
        contents(path, "aaa");
    }
    CHECK(symlink(path, link_path) == 0);
    CHECK(mutate(&tools, state, "link", NULL, "x", 1).status == MU_ACTION_ERROR); contents(path, "aaa");
    CHECK(unlink(link_path) == 0 && link(path, link_path) == 0);
    CHECK(mutate(&tools, state, "f", NULL, "x", 1).status == MU_ACTION_ERROR);
    CHECK(unlink(link_path) == 0 && mkfifo(link_path, 0600) == 0);
    CHECK(mutate(&tools, state, "link", NULL, "x", 1).status == MU_ACTION_ERROR);
    CHECK(unlink(link_path) == 0 && symlink(root, link_path) == 0);
    CHECK(mutate(&tools, state, "link/f", NULL, "x", 1).status == MU_ACTION_ERROR); CHECK(unlink(link_path) == 0);
    CHECK(chmod(path, 0400) == 0);
    CHECK(mutate(&tools, state, "f", NULL, "x", 1).status == MU_ACTION_ERROR); CHECK(chmod(path, 0600) == 0);
    CHECK(setxattr(path, "user.mu-test", "x", 1, 0) == 0);
    result(mutate(&tools, state, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "extended_attributes_unsupported");
    CHECK(removexattr(path, "user.mu-test") == 0);
    save(path, "a\0b", 3);
    result(mutate(&tools, state, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "binary_or_invalid_utf8");
    save(path, "\xc0\x80", 2);
    CHECK(mutate(&tools, state, "f", NULL, "x", 1).status == MU_ACTION_ERROR);
    save(path, "old", 3);
    {
        char *args = arguments("f", NULL, "new", 1);
        result(invoke(&tools, state, "write_file", args, 1), MU_ACTION_ERROR, 0, 0, "cancelled"); free(args);
    }
    contents(path, "old");
    short_write = 1;
    result(mutate(&tools, state, "f", NULL, "complete", 1), MU_ACTION_OK, 1, 1, "none"); contents(path, "complete");
    write_fault = 1;
    result(mutate(&tools, state, "f", NULL, "partial", 1), MU_ACTION_ERROR, 0, 0, "write"); contents(path, "complete");
    sync_fault = 1;
    result(mutate(&tools, state, "f", NULL, "failed", 1), MU_ACTION_ERROR, 0, 0, "file_sync"); contents(path, "complete");
    close_fault = 1;
    result(mutate(&tools, state, "f", NULL, "failed", 1), MU_ACTION_ERROR, 0, 0, "temporary_close"); contents(path, "complete");
    change_on_sync = path;
    result(mutate(&tools, state, "f", NULL, "lost-update", 1), MU_ACTION_ERROR, 0, 0, "target_changed"); contents(path, "external\n");
    sync_fault = 2;
    result(mutate(&tools, state, "f", NULL, "applied", 1), MU_ACTION_ERROR, 1, 0, "directory_sync"); contents(path, "applied");
    cancel_after_sync = 1;
    result(mutate(&tools, state, "f", NULL, "after-cancel", 1), MU_ACTION_ERROR, 1, 1, "cancelled_after_replace");
    contents(path, "after-cancel"); cancelled_flag = 0;
    CHECK(temporaries(root) == 0);
    create_race = 1;
    result(mutate(&tools, state, "link", NULL, "mine", 0), MU_ACTION_ERROR, 0, 0, "replace"); contents(link_path, "other");
    CHECK(unlink(link_path) == 0);
    uncertain_rename = 1;
    out = mutate(&tools, state, "link", NULL, "committed-but-unconfirmed", 0);
    {
        mu_json_t json = {0}; yyjson_val *value;
        CHECK(out.status == MU_ACTION_ERROR && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        value = yyjson_doc_get_root(json.doc);
        CHECK(yyjson_is_null(yyjson_obj_get(value, "applied")));
        CHECK(yyjson_equals_str(yyjson_obj_get(value, "error"), "replace"));
        CHECK(yyjson_is_false(yyjson_obj_get(value, "durability_confirmed")) && yyjson_is_false(yyjson_obj_get(value, "cleanup_pending")));
        mu_json_close(&json);
    }
    contents(link_path, "committed-but-unconfirmed"); CHECK(unlink(link_path) == 0);
    {
        char text[1024], actual[1024]; int fd;
        memset(text, 'a', sizeof(text)); save(path, text, sizeof(text));
        cancel_queries = 0; cancel_at = 100;
        result(mutate(&tools, state, "f", "b", "c", 1), MU_ACTION_ERROR, 0, 0, "cancelled");
        CHECK(cancel_queries >= cancel_at); cancel_at = 0;
        fd = open(path, O_RDONLY);
        CHECK(fd >= 0 && read(fd, actual, sizeof(actual)) == (ssize_t)sizeof(actual) && close(fd) == 0);
        CHECK(memcmp(actual, text, sizeof(text)) == 0 && temporaries(root) == 0);
    }
    {
        /* Linux POSIX ACL xattrs use a little-endian wire format. A named user
         * entry keeps the inherited ACL nontrivial even when masked by 0600. */
        unsigned char acl[] = {
            2,0,0,0,
            1,0,7,0,255,255,255,255,
            2,0,6,0,0,0,0,0,
            4,0,0,0,255,255,255,255,
            16,0,6,0,255,255,255,255,
            32,0,0,0,255,255,255,255
        };
        uint32_t uid = (uint32_t)geteuid(); size_t index;
        for (index = 0; index < 4; ++index) acl[16 + index] = (unsigned char)(uid >> (index * 8));
        save(path, "before-acl", 10); CHECK(chmod(path, 0660) == 0 && listxattr(path, NULL, 0) == 0);
        CHECK(setxattr(root, "system.posix_acl_default", acl, sizeof(acl), 0) == 0);
        write_fault = 1;
        result(mutate(&tools, state, "f", NULL, "forbidden", 1), MU_ACTION_ERROR, 0, 0, "temporary_attributes");
        CHECK(write_fault == 1); write_fault = 0;
        contents(path, "before-acl"); CHECK(listxattr(path, NULL, 0) == 0);
        result(mutate(&tools, state, "link", NULL, "forbidden", 0), MU_ACTION_ERROR, 0, 0, "temporary_attributes");
        CHECK(access(link_path, F_OK) != 0 && errno == ENOENT && temporaries(root) == 0);
        CHECK(removexattr(root, "system.posix_acl_default") == 0 && chmod(path, 0600) == 0);
    }
    {
        char *large = malloc(MU_LOCAL_FILE_CAP + 2u);
        char changed[6003];
        CHECK(large != NULL); memset(large, 'a', MU_LOCAL_FILE_CAP + 1u); large[MU_LOCAL_FILE_CAP + 1u] = 0;
        save(path, large, MU_LOCAL_FILE_CAP + 1u);
        result(mutate(&tools, state, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "file_capacity");
        CHECK(stat(path, &info) == 0 && info.st_size == (off_t)(MU_LOCAL_FILE_CAP + 1u));
        large[0] = 'b'; save(path, large, MU_LOCAL_FILE_CAP);
        result(mutate(&tools, state, "f", "b", "bb", 0), MU_ACTION_ERROR, 0, 0, "file_capacity");
        memset(large, 'a', 2047); large[2047] = (char)0xc3; large[2048] = (char)0xa9; large[3000] = 0;
        save(path, "old", 3);
        out = mutate(&tools, state, "f", NULL, large, 1);
        result(out, MU_ACTION_OK, 1, 1, "none");
        { mu_json_t json = {0}; yyjson_val *change;
          CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
          change = yyjson_obj_get(yyjson_doc_get_root(json.doc), "change");
          CHECK(yyjson_is_true(yyjson_obj_get(change, "preview_truncated")));
          CHECK(yyjson_get_len(yyjson_obj_get(change, "after_preview")) == 2047); mu_json_close(&json); }
        /* A late edit must be visible. Both naive 64-byte context edges
         * land inside multibyte characters shared by the two versions. */
        memset(large, 'x', 6000); large[6000] = 0;
        memcpy(large + 2935, "甲", 3);
        memcpy(large + 3000, "OLD", 3);
        memcpy(large + 3066, "乙", 3);
        save(path, large, 6000);
        memcpy(changed, large, 6001); memcpy(changed + 3000, "NEW", 3);
        check_preview(mutate(&tools, state, "f", "OLD", "NEW", 0), 2938, large, 128, changed, 128);
        contents(path, changed);
        memcpy(large, changed, 6000); memcpy(large + 6000, "!\n", 3);
        check_preview(mutate(&tools, state, "f", NULL, large, 1), 5936, changed, 64, large, 66);
        check_preview(mutate(&tools, state, "f", "!\n", "", 0), 5936, large, 66, changed, 64);
        large[6000] = 0; large[0] = 'z';
        check_preview(mutate(&tools, state, "f", NULL, large, 1), 0, changed, 65, large, 65);
        contents(path, large);
        free(large);
    }
    sync_fault = 1; unlink_fault = 2;
    out = mutate(&tools, state, "f", NULL, "failed", 1);
    result(out, MU_ACTION_ERROR, 0, 0, "file_sync");
    { mu_json_t json = {0};
      CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
      CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "temporary_cleanup"));
      CHECK(yyjson_is_true(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_pending"))); mu_json_close(&json); }
    CHECK(temporaries(root) == 1);
    result(mutate(&tools, state, "f", NULL, "blocked", 1), MU_ACTION_ERROR, 0, 0, "previous_temporary_cleanup_pending");
    CHECK(tools.close(state) != 0 && tools.close(state) == 0 && temporaries(root) == 0);
    CHECK(tools.open(tools.configuration, &state) == 0);
    directory_close_fault = 1;
    CHECK(tools.close(state) != 0);
    {
        int spare = open(root, O_RDONLY | O_DIRECTORY), reused;
        CHECK(spare >= 0);
        reused = spare == closed_directory ? spare : fcntl(spare, F_DUPFD_CLOEXEC, closed_directory);
        CHECK(reused == closed_directory && tools.close(state) == 0 && fcntl(reused, F_GETFD) >= 0);
        CHECK(close(reused) == 0);
        if (spare != reused) CHECK(close(spare) == 0);
    }
    config.process_timeout_ms = 0;
    CHECK(tools.open(tools.configuration, &bad) != 0 && bad == NULL);
    CHECK(unlink(path) == 0 && rmdir(root) == 0);
    puts("mutations: exact edits, boundaries, atomic creation, observed conflicts and post-effect failures passed");
    return 0;
}
