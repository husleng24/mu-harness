#include "local_internal.h"
#include "read_file.h"
#include <stdlib.h>
#include <string.h>

/* One metadata table is the name authority for both advertisement and routing.
 * A fixed collection needs neither runtime registration nor nested adapters. */
#define TEXT(s) { (const unsigned char *)(s), sizeof(s) - 1u }
static const mu_tool_spec_t specifications[MU_LOCAL_COUNT] = {
    [MU_LOCAL_READ] = { TEXT("read_file"),
      TEXT("Read a UTF-8 text byte range in the authorized workspace. Output reports more=true if another range remains."),
      TEXT("{\"type\":\"object\",\"properties\":{\"path\":{\"type\":\"string\"},\"offset\":{\"type\":\"integer\",\"minimum\":0},\"length\":{\"type\":\"integer\",\"minimum\":1,\"maximum\":4096}},\"required\":[\"path\",\"offset\",\"length\"],\"additionalProperties\":false}") },
    [MU_LOCAL_WRITE] = { TEXT("write_file"),
      TEXT("Create a UTF-8 text file; overwrite=true explicitly permits replacement. Relative workspace path. No directories are created. JSON result reports applied (null if uncertain), durability, cleanup, and bounded before/after previews; failure can occur AFTER replacement. Never automatically retry an uncertain mutation. Maximum file size 262144 bytes; JSON arguments at most 65536 bytes. Requires separate Host authorization."),
      TEXT("{\"type\":\"object\",\"properties\":{\"path\":{\"type\":\"string\"},\"content\":{\"type\":\"string\"},\"overwrite\":{\"type\":\"boolean\"}},\"required\":[\"path\",\"content\",\"overwrite\"],\"additionalProperties\":false}") },
    [MU_LOCAL_EDIT] = { TEXT("edit_file"),
      TEXT("Replace one unique exact old_text match with new_text in an existing UTF-8 file. Zero/multiple matches, including overlapping matches, do not modify it. Relative workspace path; no fuzzy matching or automatic full rewrite. Same file/argument limits and result semantics as write_file. Requires separate Host authorization."),
      TEXT("{\"type\":\"object\",\"properties\":{\"path\":{\"type\":\"string\"},\"old_text\":{\"type\":\"string\",\"minLength\":1},\"new_text\":{\"type\":\"string\"}},\"required\":[\"path\",\"old_text\",\"new_text\"],\"additionalProperties\":false}") },
    [MU_LOCAL_PROCESS] = { TEXT("run_process"),
      TEXT("Run argv without an implicit shell, with cwd '.' or a relative workspace directory. No terminal input or background services. PATH=/usr/bin:/bin, LANG=C, LC_ALL=C only. Explicitly call bash for shell syntax. Host sets deadline. Captures 2048 bytes per stream, drains excess, and reports exit/signal, timeout, cancellation and truncation. Output encoding is escaped-bytes: backslashes doubled, non-ASCII/control bytes as \\xHH except LF/CR/TAB. NOT a sandbox; requires separate Host authorization."),
      TEXT("{\"type\":\"object\",\"properties\":{\"argv\":{\"type\":\"array\",\"minItems\":1,\"maxItems\":64,\"items\":{\"type\":\"string\"}},\"cwd\":{\"type\":\"string\"}},\"required\":[\"argv\",\"cwd\"],\"additionalProperties\":false}") }
};
#undef TEXT

typedef struct {
    mu_files_t *files;
    mu_process_t process;
    size_t count;
} local_t;

static int open_collection(const char *workspace, uint64_t timeout, size_t count, void **state)
{
    local_t *local;
    size_t i, j;
    *state = NULL;
    for (i = 0; i < count; ++i) for (j = 0; j < i; ++j)
        if (specifications[i].name.size == specifications[j].name.size &&
            memcmp(specifications[i].name.data, specifications[j].name.data, specifications[i].name.size) == 0) return 1;
    local = calloc(1, sizeof(*local));
    if (local == NULL) return 1;
    local->process.pid = -1;
    local->process.timeout_ms = timeout;
    local->count = count;
    /* Process resources are absent during open. Failure of the sole file owner
     * cannot strand another adapter whose close might itself fail. */
    if (mu_files_open(workspace, &local->files) != 0) { free(local); return 1; }
    *state = local;
    return 0;
}
static int open_read(void *configuration, void **state)
{
    return open_collection(configuration, 0, 1, state);
}
static int open_all(void *configuration, void **state)
{
    const mu_local_tools_config_t *config = configuration;
    *state = NULL;
    if (config == NULL || config->process_timeout_ms == 0 || config->process_timeout_ms > 3600000) return 1;
    return open_collection(config->workspace, config->process_timeout_ms,
                           sizeof(specifications) / sizeof(specifications[0]), state);
}
static int identify(const local_t *local, mu_bytes_t name)
{
    size_t i;
    if (name.data == NULL) return -1;
    for (i = 0; i < local->count; ++i)
        if (name.size == specifications[i].name.size && memcmp(name.data, specifications[i].name.data, name.size) == 0)
            return (int)i;
    return -1;
}
static int validate(void *state, const mu_action_t *action)
{
    local_t *local = state;
    int operation = identify(local, action->name);
    if (operation < 0) return 1;
    return operation == MU_LOCAL_PROCESS ? mu_process_validate(action) :
        mu_files_validate(action, (mu_local_operation_t)operation);
}
static int execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *output)
{
    local_t *local = state;
    int operation = identify(local, request->data.action.action.name);
    if (operation < 0) {
        static const unsigned char error[] = "unknown tool";
        *output = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {error, sizeof(error) - 1}};
        return 0;
    }
    return operation == MU_LOCAL_PROCESS ? mu_process_execute(&local->process, local->files, request, cancel, output) :
        mu_files_execute(local->files, (mu_local_operation_t)operation, request, cancel, output);
}
static int close_collection(void *state)
{
    local_t *local = state;
    int failed = mu_process_close(&local->process);
    if (local->files != NULL) {
        if (mu_files_close(local->files) != 0) failed = 1;
        else local->files = NULL;
    }
    if (failed) return 1;
    free(local);
    return 0;
}
mu_tool_adapter_t mu_read_file_tools(const char *workspace)
{
    mu_tool_adapter_t adapter = { (void *)workspace, specifications, 1, MU_READ_OUTPUT_CAP,
                                 open_read, validate, execute, close_collection };
    return adapter;
}
mu_tool_adapter_t mu_local_tools(const mu_local_tools_config_t *configuration)
{
    mu_tool_adapter_t adapter = { (void *)configuration, specifications,
        sizeof(specifications) / sizeof(specifications[0]), MU_LOCAL_OUTPUT_CAP,
        open_all, validate, execute, close_collection };
    return adapter;
}
