#define _POSIX_C_SOURCE 200809L
#include "tools/read_file.h"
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

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int cancel_now(void *context) { (void)context; return 1; }
static mu_tool_output_t execute(mu_tool_adapter_t *tool, void *state, const char *arguments, int cancel)
{
    mu_request_t request = {0};
    mu_cancel_t query = {cancel ? cancel_now : NULL, NULL};
    mu_tool_output_t output;
    request.kind = MU_ACTION_REQUEST; request.id = 42;
    request.data.action.action = (mu_action_t){1, bytes("read_file"), bytes(arguments)};
    CHECK(tool->validate(state, &request.data.action.action) == 0);
    CHECK(tool->execute(state, &request, &query, &output) == 0);
    CHECK(output.request_id == 42 && output.output.size <= tool->max_output_bytes);
    return output;
}
static void save(const char *path, const void *data, size_t size)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    CHECK(fd >= 0 && write(fd, data, size) == (ssize_t)size && close(fd) == 0);
}
static void read_failure(mu_tool_output_t out, const char *code, const char *hint)
{
    mu_json_t json = {0};
    yyjson_val *root;
    const char *message;
    CHECK(out.status == MU_ACTION_ERROR);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(mu_json_object(root) && yyjson_equals_str(yyjson_obj_get(root, "code"), code));
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "cleanup_error"), "none"));
    CHECK(!yyjson_obj_get(root, "content") && !yyjson_obj_get(root, "path"));
    CHECK(!yyjson_obj_get(root, "next_offset"));
    message = mu_json_string(yyjson_obj_get(root, "error"));
    CHECK(message && strstr(message, hint));
    if (!strcmp(code, "read_offset")) CHECK(yyjson_get_uint(yyjson_obj_get(root, "size_bytes")) == 6);
    else CHECK(!yyjson_obj_get(root, "size_bytes"));
    mu_json_close(&json);
}
int main(void)
{
    char root[] = "/tmp/mu-read-test-XXXXXX", file[256], other[256], nested[256];
    mu_tool_adapter_t tool;
    void *state = NULL, *bad = (void *)1;
    mu_tool_output_t out;
    mu_json_t json = {0};
    yyjson_val *value;
    size_t i;
    const char *invalid[] = {
        "{}", "[]", "{\"path\":\"../outside\",\"offset\":0,\"length\":1}",
        "{\"path\":\"/etc/passwd\",\"offset\":0,\"length\":1}",
        "{\"path\":\"./f\",\"offset\":0,\"length\":1}",
        "{\"path\":\"a//f\",\"offset\":0,\"length\":1}",
        "{\"path\":\"f\",\"offset\":-1,\"length\":1}",
        "{\"path\":\"f\",\"offset\":-0,\"length\":1}",
        "{\"path\":\"f\",\"offset\":0.0,\"length\":1}",
        "{\"path\":\"f\",\"offset\":1e0,\"length\":1}",
        "{\"path\":\"f\",\"offset\":0,\"length\":0}",
        "{\"path\":\"f\",\"offset\":0,\"length\":4097}",
        "{\"path\":\"f\",\"offset\":18446744073709551615,\"length\":1}",
        "{\"path\":\"f\",\"path\":\"f\",\"offset\":0,\"length\":1}",
        "{\"path\":\"f\\u0000x\",\"offset\":0,\"length\":1}",
        "{\"path\":\"f\",\"offset\":0,\"length\":1,\"extra\":true}",
        "{\"path\":\"f\",\"offset\":0,\"length\":1} trailing"
    };
    CHECK(mkdtemp(root) != NULL);
    CHECK(snprintf(file, sizeof(file), "%s/f", root) > 0);
    save(file, "abcdef", 6);
    tool = mu_read_file_tools(root);
    CHECK(tool.open(tool.configuration, &state) == 0 && state != NULL);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        mu_action_t action = {1, bytes("read_file"), bytes(invalid[i])};
        CHECK(tool.validate(state, &action) != 0);
    }
    out = execute(&tool, state, "{\"path\":\"f\",\"offset\":1,\"length\":3}", 0);
    CHECK(out.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "content"), "bcd"));
    CHECK(yyjson_get_uint(yyjson_obj_get(value, "offset")) == 1 && yyjson_is_true(yyjson_obj_get(value, "more")));
    CHECK(yyjson_get_uint(yyjson_obj_get(value, "next_offset")) == 4);
    mu_json_close(&json);
    out = execute(&tool, state, "{\"path\":\"f\",\"offset\":6,\"length\":3}", 0);
    CHECK(out.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "content"), ""));
    CHECK(yyjson_is_false(yyjson_obj_get(yyjson_doc_get_root(json.doc), "more")));
    CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "next_offset"));
    mu_json_close(&json);
    read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":7,\"length\":3}", 0),
                 "read_offset", "offset");
    read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":3}", 1),
                 "read_cancelled", "cancelled");
    read_failure(execute(&tool, state, "{\"path\":\"absent\",\"offset\":0,\"length\":3}", 0),
                 "read_open", "regular");
    read_failure(execute(&tool, state, "{\"path\":\"unknown\",\"offset\":0,\"length\":3}", 0),
                 "read_open", "find_paths");
    CHECK(snprintf(other, sizeof(other), "%s/link", root) > 0);
    CHECK(symlink(file, other) == 0);
    read_failure(execute(&tool, state, "{\"path\":\"link\",\"offset\":0,\"length\":3}", 0),
                 "read_open", "regular");
    CHECK(unlink(other) == 0 && link(file, other) == 0);
    CHECK(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":3}", 0).status == MU_ACTION_ERROR);
    CHECK(unlink(other) == 0 && mkfifo(other, 0600) == 0);
    {
        unsigned char events[256];
        int watch = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
        CHECK(watch >= 0 && inotify_add_watch(watch, other, IN_OPEN) >= 0);
        CHECK(execute(&tool, state, "{\"path\":\"link\",\"offset\":0,\"length\":3}", 0).status == MU_ACTION_ERROR);
        /* Rejecting a FIFO must not briefly create a reader or emit IN_OPEN. */
        errno = 0;
        CHECK(read(watch, events, sizeof(events)) == -1 && errno == EAGAIN);
        CHECK(close(watch) == 0);
    }
    CHECK(unlink(other) == 0 && symlink(root, other) == 0);
    read_failure(execute(&tool, state, "{\"path\":\"link\",\"offset\":0,\"length\":3}", 0),
                 "read_open", "regular");
    CHECK(execute(&tool, state, "{\"path\":\"link/f\",\"offset\":0,\"length\":3}", 0).status == MU_ACTION_ERROR);
    CHECK(tool.open(other, &bad) != 0 && bad == NULL);
    CHECK(unlink(other) == 0);
    save(file, "a\0b", 3);
    read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":3}", 0),
                 "read_nul", "NUL");
    CHECK(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":1}", 0).status == MU_ACTION_OK);
    save(file, "\xc3\xa9", 2);
    read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":1}", 0),
                 "read_utf8", "UTF-8");
    read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":1,\"length\":1}", 0),
                 "read_utf8", "UTF-8");
    CHECK(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":2}", 0).status == MU_ACTION_OK);
    save(file, "中文!", 7);
    out = execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":6}", 0);
    CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "content"), "中文"));
    CHECK(yyjson_get_uint(yyjson_obj_get(value, "next_offset")) == 6);
    mu_json_close(&json);
    out = execute(&tool, state, "{\"path\":\"f\",\"offset\":6,\"length\":1}", 0);
    CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "content"), "!") && !yyjson_obj_get(value, "next_offset"));
    mu_json_close(&json);
    /* All six possible cuts inside a scalar must make progress, without
     * skipping or duplicating bytes when the caller follows next_offset. */
    {
        static const char *const scalars[] = {"\xc3\xa9", "中", "\xf0\x9f\x8c\x8d"};
        char text[MU_READ_RANGE_CAP + 4], args[80];
        size_t j, cut;
        for (j = 0; j < sizeof(scalars) / sizeof(*scalars); ++j) {
            size_t width = strlen(scalars[j]);
            for (cut = 1; cut < width; ++cut) {
                size_t start = MU_READ_RANGE_CAP - cut;
                memset(text, 'A', start);
                memcpy(text + start, scalars[j], width);
                save(file, text, start + width);
                out = execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":4096}", 0);
                CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
                value = yyjson_doc_get_root(json.doc);
                CHECK(yyjson_get_uint(yyjson_obj_get(value, "bytes")) == start);
                CHECK(yyjson_equals_strn(yyjson_obj_get(value, "content"), text, start));
                CHECK(yyjson_is_true(yyjson_obj_get(value, "more")));
                CHECK(yyjson_get_uint(yyjson_obj_get(value, "next_offset")) == start);
                CHECK(snprintf(args, sizeof(args), "{\"path\":\"f\",\"offset\":%zu,\"length\":4096}", start) > 0);
                mu_json_close(&json);
                out = execute(&tool, state, args, 0);
                CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_READ_OUTPUT_CAP));
                value = yyjson_doc_get_root(json.doc);
                CHECK(yyjson_equals_str(yyjson_obj_get(value, "content"), scalars[j]));
                CHECK(yyjson_is_false(yyjson_obj_get(value, "more")) && !yyjson_obj_get(value, "next_offset"));
                mu_json_close(&json);
            }
        }
    }
    /* A boundary is not permission to discard invalid input. */
    {
        static const char *const corrupt[] = {"a\xc0\x80", "a\xe0\x9f\xbf", "a\xed\xa0\x80",
            "a\xf0\x8f\xbf\xbf", "a\xf4\x90\x80\x80", "a\xf5\x80\x80\x80", "a\xe2!", "a\xe2\x82"};
        for (i = 0; i < sizeof(corrupt) / sizeof(*corrupt); ++i) {
            save(file, corrupt[i], strlen(corrupt[i]));
            read_failure(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":2}", 0),
                         "read_utf8", "UTF-8");
        }
    }
    CHECK(snprintf(nested, sizeof(nested), "%s/sub", root) > 0 && mkdir(nested, 0700) == 0);
    CHECK(snprintf(other, sizeof(other), "%s/sub/quote", root) > 0);
    save(other, "\"\\\n", 3);
    read_failure(execute(&tool, state, "{\"path\":\"sub\",\"offset\":0,\"length\":3}", 0),
                 "read_directory", "regular file");
    read_failure(execute(&tool, state, "{\"path\":\"sub/quote/sub\",\"offset\":0,\"length\":3}", 0),
                 "read_open", "regular");
    CHECK(execute(&tool, state, "{\"path\":\"sub/quote\",\"offset\":0,\"length\":3}", 0).status == MU_ACTION_OK);
    {
        unsigned char controls[MU_READ_RANGE_CAP];
        memset(controls, 1, sizeof(controls)); save(file, controls, sizeof(controls));
        CHECK(execute(&tool, state, "{\"path\":\"f\",\"offset\":0,\"length\":4096}", 0).status == MU_ACTION_OK);
    }
    CHECK(tool.close(state) == 0);
    CHECK(unlink(file) == 0 && unlink(other) == 0 && rmdir(nested) == 0 && rmdir(root) == 0);
    puts("read_file: range, permission boundary, binary/UTF-8, capacity and cancellation passed");
    return 0;
}
