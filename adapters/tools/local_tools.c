#include "local_internal.h"
#include "read_file.h"
#include <stdlib.h>
#include <string.h>

/* One metadata table is the name authority for both advertisement and routing.
 * A fixed collection needs neither runtime registration nor nested adapters. */
#define TEXT(s) { (const unsigned char *)(s), sizeof(s) - 1u }
static const mu_tool_spec_t specifications[MU_LOCAL_COUNT] = {
    [MU_LOCAL_SEARCH] = { TEXT("search_text"),
      TEXT("Search non-hidden workspace text files recursively, starting at directory '.' or a subdirectory. Use one case-sensitive literal query (1..256 UTF-8 bytes, no CR/LF). Matches give path, one-based line, snippet, absolute match_offset, and offset/length for read_file. If complete=false report the gap and narrow the search."),
      TEXT("{\"type\":\"object\",\"properties\":{\"directory\":{\"type\":\"string\"},\"query\":{\"type\":\"string\"}},\"required\":[\"directory\",\"query\"],\"additionalProperties\":false}") },
    [MU_LOCAL_FIND] = { TEXT("find_paths"),
      TEXT("Find non-hidden workspace files and directories. Use directory '.' for root, pattern '*' to list one level or '**/*.c' to search recursively. Only * is a wildcard. Check complete before claiming absence. Narrow the directory when partial."),
      TEXT("{\"type\":\"object\",\"properties\":{\"directory\":{\"type\":\"string\"},\"pattern\":{\"type\":\"string\"}},\"required\":[\"directory\",\"pattern\"],\"additionalProperties\":false}") },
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
      TEXT("{\"type\":\"object\",\"properties\":{\"argv\":{\"type\":\"array\",\"minItems\":1,\"maxItems\":64,\"items\":{\"type\":\"string\"},\"description\":\"For checks, test the requested result directly. Report mismatches briefly and exit nonzero.\"},\"cwd\":{\"type\":\"string\"}},\"required\":[\"argv\",\"cwd\"],\"additionalProperties\":false}") }
};
#undef TEXT

typedef struct {
    mu_files_t *files;
    mu_process_t process;
    mu_local_scope_t registered;
} local_t;

static int open_collection(const mu_local_tools_config_t *config, const mu_workspace_id_t *expected,
                           mu_local_scope_t registered, void **state)
{
    local_t *local;
    size_t i, j;
    *state = NULL;
    if (!config || ((registered.write || registered.exec) &&
        (!config->process_timeout_ms || config->process_timeout_ms > 3600000))) return 1;
    for (i = 0; i < MU_LOCAL_COUNT; ++i) for (j = 0; j < i; ++j)
        if (specifications[i].name.size == specifications[j].name.size &&
            memcmp(specifications[i].name.data, specifications[j].name.data, specifications[i].name.size) == 0) return 1;
    local = calloc(1, sizeof(*local));
    if (local == NULL) return 1;
    local->process.pid = -1;
    local->process.timeout_ms = config->process_timeout_ms;
    local->registered = registered;
    /* Process resources are absent during open. Failure of the sole file owner
     * cannot strand another adapter whose close might itself fail. */
    if (mu_files_open(config->workspace, expected, &local->files)) { free(local); return 1; }
    *state = local;
    return 0;
}
static int open_read(void *configuration, void **state)
{
    const mu_local_tools_config_t config = {configuration, 0};
    return open_collection(&config, NULL, (mu_local_scope_t){0}, state);
}
static int open_all(void *configuration, void **state)
{
    return open_collection(configuration, NULL, (mu_local_scope_t){.write = 1, .exec = 1}, state);
}
static int open_selection(void *configuration, void **state)
{
    const mu_local_selection_t *s = configuration;
    return open_collection(&s->config, s->expected, s->private_registered, state);
}
static int enabled(mu_local_operation_t op, mu_local_scope_t scope)
{
    switch (op) {
    case MU_LOCAL_READ: return 1;
    case MU_LOCAL_FIND:
    case MU_LOCAL_SEARCH: return scope.search;
    case MU_LOCAL_WRITE:
    case MU_LOCAL_EDIT: return scope.write;
    case MU_LOCAL_PROCESS: return scope.exec;
    default: return 0;
    }
}
static mu_local_operation_t identify(mu_bytes_t name, mu_local_scope_t scope)
{
    size_t i;
    if (name.data == NULL) return MU_LOCAL_UNAVAILABLE;
    for (i = 0; i < MU_LOCAL_COUNT; ++i)
        if (name.size == specifications[i].name.size && !memcmp(name.data, specifications[i].name.data, name.size) &&
            enabled((mu_local_operation_t)i, scope)) return (mu_local_operation_t)i;
    return MU_LOCAL_UNAVAILABLE;
}
mu_local_operation_t mu_local_request(mu_bytes_t name, mu_local_scope_t scope)
{
    mu_local_operation_t op = identify(name, scope);
    return op == MU_LOCAL_FIND || op == MU_LOCAL_SEARCH ? MU_LOCAL_READ : op;
}
int mu_local_is_reader(mu_bytes_t name)
{
    return mu_local_request(name, (mu_local_scope_t){.search = 1}) == MU_LOCAL_READ;
}
static int validate(void *state, const mu_action_t *action)
{
    local_t *local = state;
    mu_local_operation_t operation = identify(action->name, local->registered);
    if (operation == MU_LOCAL_UNAVAILABLE) return 1;
    return operation == MU_LOCAL_PROCESS ? mu_process_validate(action) :
        mu_files_validate(action, operation);
}
static int execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *output)
{
    local_t *local = state;
    mu_local_operation_t operation = identify(request->data.action.action.name, local->registered);
    if (operation == MU_LOCAL_UNAVAILABLE) {
        static const unsigned char error[] = "unknown tool";
        *output = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {error, sizeof(error) - 1}};
        return 0;
    }
    return operation == MU_LOCAL_PROCESS ? mu_process_execute(&local->process, local->files, request, cancel, output) :
        mu_files_execute(local->files, operation, request, cancel, output);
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
    mu_tool_adapter_t adapter = { .configuration = (void *)workspace, .tools = specifications,
        .tool_count = 1, .max_output_bytes = MU_READ_OUTPUT_CAP,
        .open = open_read, .validate = validate, .execute = execute, .close = close_collection };
    return adapter;
}
mu_tool_adapter_t mu_local_tools(const mu_local_tools_config_t *configuration)
{
    mu_tool_adapter_t adapter = { .configuration = (void *)configuration, .tools = specifications,
        .tool_count = MU_LOCAL_PROCESS + 1, .max_output_bytes = MU_LOCAL_OUTPUT_CAP,
        .open = open_all, .validate = validate, .execute = execute, .close = close_collection };
    return adapter;
}
mu_tool_adapter_t mu_local_select(mu_local_selection_t *selection, mu_local_scope_t scope)
{
    mu_tool_adapter_t adapter = { .configuration = selection, .tools = selection->private_specs,
        .max_output_bytes = MU_LOCAL_OUTPUT_CAP, .open = open_selection,
        .validate = validate, .execute = execute, .close = close_collection };
    mu_local_scope_t registered = scope;
    size_t i;

    /* Effects share one validation surface. Disabled effects follow the
     * visible prefix, while discovery outside the grant is never registered. */
    registered.write = registered.exec = scope.write || scope.exec;
    selection->private_registered = registered;
    for (i = 0; i < MU_LOCAL_COUNT; ++i)
        if (enabled((mu_local_operation_t)i, scope))
            selection->private_specs[adapter.tool_count++] = specifications[i];
    for (i = 0; i < MU_LOCAL_COUNT; ++i)
        if (enabled((mu_local_operation_t)i, registered) && !enabled((mu_local_operation_t)i, scope)) {
            selection->private_specs[adapter.tool_count++] = specifications[i];
            ++adapter.hidden_count;
        }
    return adapter;
}
