#define _XOPEN_SOURCE 700
#include "tools/local_tools.h"
#include "tools/shell.h"
#include "shared/json.h"
#include "check.h"
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static mu_bytes_t bytes(const char *s)
{
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}
static void put(const char *path, const void *data, size_t size)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    CHECK(fd >= 0 && write(fd, data, size) == (ssize_t)size && !close(fd));
}
static void check_stream(yyjson_val *value, const unsigned char *data, size_t size, int text)
{
    static const char hex[] = "0123456789abcdef";
    char expected[MU_PROCESS_CAPTURE_CAP * 4u + 1u];
    size_t i, used = 0;
    if (size > MU_PROCESS_CAPTURE_CAP) size = MU_PROCESS_CAPTURE_CAP;
    for (i = 0; i < size; ++i) {
        unsigned char ch = data[i];
        if (text || (ch >= 32 && ch < 127 && ch != '\\') || ch == '\n' || ch == '\r' || ch == '\t')
            expected[used++] = (char)ch;
        else if (ch == '\\') { expected[used++] = '\\'; expected[used++] = '\\'; }
        else {
            expected[used++] = '\\'; expected[used++] = 'x';
            expected[used++] = hex[ch >> 4]; expected[used++] = hex[ch & 15];
        }
    }
    CHECK(yyjson_is_str(value) && yyjson_get_len(value) == used);
    CHECK(!memcmp(yyjson_get_str(value), expected, used));
}
static void exercise(mu_tool_adapter_t *tool, void *owner, const void *out, size_t out_size,
                     const void *err, size_t err_size, int code, int text)
{
    mu_request_t request = {.kind = MU_ACTION_REQUEST, .id = 2};
    mu_tool_output_t observation;
    mu_json_t json = {0};
    yyjson_val *root;
    mu_cancel_t cancel = {0};
    int truncated = out_size > MU_PROCESS_CAPTURE_CAP || err_size > MU_PROCESS_CAPTURE_CAP;
    put("input", out, out_size); put("error", err, err_size);
    request.data.action.action = (mu_action_t){1, bytes("bash"), bytes(code ?
        "{\"command\":\"cat input; cat error >&2; exit 7\",\"cwd\":\".\"}" :
        "{\"command\":\"cat input && cat error >&2\",\"cwd\":\".\"}")};
    CHECK(!tool->validate(owner, &request.data.action.action));
    CHECK(!tool->execute(owner, &request, &cancel, &observation));
    CHECK(observation.request_id == 2 && observation.status == (code ? MU_ACTION_ERROR : MU_ACTION_OK));
    CHECK(observation.output.size <= MU_LOCAL_OUTPUT_CAP);
    CHECK(mu_json_read(&json, observation.output.data, observation.output.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "encoding"), text ? "utf-8" : "escaped-bytes"));
    CHECK(yyjson_get_int(yyjson_obj_get(root, "exit_code")) == code);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "error"), code ? "process_exit" : "none"));
    CHECK(yyjson_is_false(yyjson_obj_get(root, "output_incomplete")));
    CHECK(yyjson_get_bool(yyjson_obj_get(root, "stdout_truncated")) == (out_size > MU_PROCESS_CAPTURE_CAP));
    CHECK(yyjson_get_bool(yyjson_obj_get(root, "stderr_truncated")) == (err_size > MU_PROCESS_CAPTURE_CAP));
    CHECK((yyjson_obj_get(root, "log_job") != NULL) == truncated);
    check_stream(yyjson_obj_get(root, "stdout"), out, out_size, text);
    check_stream(yyjson_obj_get(root, "stderr"), err, err_size, text);
    if (text) CHECK(!yyjson_obj_get(root, "stdout_tail") && !yyjson_obj_get(root, "stderr_tail"));
    mu_json_close(&json);
}
int main(void)
{
    static const unsigned char utf8[] = "中文 μ 😀 \"quoted\" \\x41\n\t\r";
    static const unsigned char invalid[][4] = {
        {0xc0, 0xaf, 0, 0}, {0xed, 0xa0, 0x80, 0}, {0xf4, 0x90, 0x80, 0x80}, {0xe4, 0xb8, 0, 0}
    };
    static const size_t sizes[] = {2, 3, 4, 2};
    unsigned char boundary[MU_PROCESS_CAPTURE_CAP + 1u];
    char saved[4096], temporary[] = "/tmp/mu-process-text-XXXXXX", *root;
    mu_local_selection_t selection = {.process_timeout_ms = 3000};
    mu_tool_adapter_t tool;
    void *owner = NULL;
    size_t i;
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(temporary));
    root = realpath(temporary, NULL);
    CHECK(root && !chdir(root));
    selection.workspace = root;
    tool = mu_local_select(&selection, (mu_local_scope_t){.exec = 1});
    CHECK(!tool.open(tool.configuration, &owner));
    exercise(&tool, owner, "", 0, "", 0, 0, 1);
    exercise(&tool, owner, utf8, sizeof(utf8) - 1, "", 0, 0, 1);
    exercise(&tool, owner, "", 0, utf8, sizeof(utf8) - 1, 7, 1);
    exercise(&tool, owner, utf8, sizeof(utf8) - 1, utf8, sizeof(utf8) - 1, 7, 1);
    exercise(&tool, owner, "literal \\x41", 12, "warning", 7, 0, 1);
    /* One binary stream selects a single reversible encoding for both. */
    for (i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
        exercise(&tool, owner, invalid[i], sizes[i], utf8, sizeof(utf8) - 1, 0, 0);
        exercise(&tool, owner, utf8, sizeof(utf8) - 1, invalid[i], sizes[i], 7, 0);
    }
    for (i = 0; i <= 127; ++i) {
        unsigned char control = (unsigned char)i;
        if (i >= 32 && i != 127) continue;
        if (i == '\n' || i == '\r' || i == '\t') continue;
        exercise(&tool, owner, utf8, sizeof(utf8) - 1, &control, 1, 0, 0);
    }
    /* At the original capture boundary, text stays complete or explicitly
     * byte-oriented. A split code point never becomes malformed JSON. */
    memset(boundary, 'a', sizeof(boundary));
    memcpy(boundary + MU_PROCESS_CAPTURE_CAP - 3u, "中", 3);
    exercise(&tool, owner, boundary, MU_PROCESS_CAPTURE_CAP, "", 0, 0, 1);
    exercise(&tool, owner, boundary, sizeof(boundary), "", 0, 0, 0);
    memcpy(boundary + MU_PROCESS_CAPTURE_CAP - 2u, "中", 3);
    exercise(&tool, owner, boundary, sizeof(boundary), "", 0, 7, 0);
    memset(boundary, '"', MU_PROCESS_CAPTURE_CAP);
    exercise(&tool, owner, boundary, MU_PROCESS_CAPTURE_CAP, boundary, MU_PROCESS_CAPTURE_CAP, 0, 1);
    memset(boundary, '\\', MU_PROCESS_CAPTURE_CAP);
    exercise(&tool, owner, boundary, MU_PROCESS_CAPTURE_CAP, boundary, MU_PROCESS_CAPTURE_CAP, 7, 1);
    CHECK(!tool.close(owner));
    /* Explicit user shell and internal capture retain their byte contract. */
    {
        struct stat st;
        mu_shell_config_t config = {root, 3000, {0}};
        mu_shell_t *shell = NULL;
        mu_bytes_t report;
        mu_json_t json = {0};
        mu_cancel_t cancel = {0};
        CHECK(!stat(root, &st));
        config.identity = (mu_workspace_id_t){st.st_dev, st.st_ino};
        put("input", utf8, sizeof(utf8) - 1);
        CHECK(!mu_shell_run(&config, "cat input", &cancel, &shell, &report));
        CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "encoding"), "escaped-bytes"));
        check_stream(yyjson_obj_get(yyjson_doc_get_root(json.doc), "stdout"), utf8, sizeof(utf8) - 1, 0);
        mu_json_close(&json);
        CHECK(!mu_shell_close(shell));
    }
    CHECK(!unlink("input") && !unlink("error") && !chdir(saved) && !rmdir(root));
    free(root);
    return 0;
}
