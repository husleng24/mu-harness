/* Disposable Harbor containers only. Never linked into the production CLI.
 * JSONL carries one complete Chat request and response per turn. The parent
 * owns transport and credentials; the worker never receives a provider key. */
#define _POSIX_C_SOURCE 200809L
#include "models/protocols/chat_completions/chat.h"
#include "task.h"
#include "shared/json.h"
#include "tools/local_tools.h"
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static mu_http_result_t exchange(void *ctx, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    size_t used = 0;
    int ch;
    (void)ctx;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (puts(body) == EOF || fflush(stdout)) return MU_HTTP_ERROR;
    while ((ch = getchar()) != '\n') {
        if (ch == EOF || ch == 0) return MU_HTTP_ERROR;
        if (used == capacity) return MU_HTTP_CAPACITY;
        response[used++] = (char)ch;
    }
    *size = used;
    *status = 200;
    return MU_HTTP_OK;
}

static mu_host_authorization_t sandbox_policy(void *ctx, const mu_request_t *request)
{
    const char *const allowed[] = {"read_file", "edit_file", "write_file", "run_process"};
    mu_bytes_t name = request->data.action.action.name;
    size_t i;
    (void)ctx;
    for (i = 0; i < sizeof(allowed) / sizeof(*allowed); ++i)
        if (name.size == strlen(allowed[i]) && !memcmp(name.data, allowed[i], name.size))
            return MU_HOST_AUTH_ALLOW;
    return MU_HOST_AUTH_DENY;
}

/* Inspect only published records, after the last decision. No tool text or
 * command arguments escape the worker in the aggregate measurements. */
typedef struct {
    size_t invalid, truncated, nonzero, launch, timeouts;
} diagnostics_t;

static void diagnose(diagnostics_t *counts, const mu_record_t *record)
{
    const char invalid[] = "invalid tool or arguments";
    mu_bytes_t output = record->data.observation.output;
    mu_json_t json = {0};
    if (output.size == sizeof(invalid) - 1 && !memcmp(output.data, invalid, output.size)) {
        ++counts->invalid;
    } else if (mu_json_read(&json, output.data, output.size, MU_LOCAL_OUTPUT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        if (yyjson_is_true(yyjson_obj_get(root, "stdout_truncated")) ||
            yyjson_is_true(yyjson_obj_get(root, "stderr_truncated"))) ++counts->truncated;
        if (yyjson_is_true(yyjson_obj_get(root, "timed_out"))) ++counts->timeouts;
        if (yyjson_get_int(yyjson_obj_get(root, "launch_errno"))) ++counts->launch;
        else if (yyjson_get_int(yyjson_obj_get(root, "exit_code"))) ++counts->nonzero;
    }
    mu_json_close(&json);
}

int main(int argc, char **argv)
{
    char workspace[1024];
    const char *error;
    mu_task_options_t options = mu_task_options_defaults();
    mu_memory_options_t memory = {0};
    mu_session_config_t config = {0};
    mu_session_result_t result = {0};
    mu_task_t *task = NULL;
    mu_chat_config_t chat;
    mu_model_adapter_t model;
    diagnostics_t counts = {0};
    size_t i, observations = 0, errors = 0, denied = 0;
    int completed;
    /* This guard prevents accidental use on the runner. Only the external
     * orchestrator can ensure a fresh sandbox with no keys or host mounts. */
    if (argc != 4 || strcmp(argv[1], "--isolated-harbor") || access("/.dockerenv", F_OK) ||
        !getcwd(workspace, sizeof(workspace)) || !strcmp(workspace, "/")) return 2;
    options.workspace = workspace;
    options.text = argv[3];
    options.allow_read = options.allow_write = options.allow_exec = 1;
    config.host = mu_task_host_config(64);
    config.host.authorize_request = sandbox_policy;
    config.policy = mu_summary_policy(&memory);
    config.model_requests = 20;
    chat = (mu_chat_config_t){argv[2], mu_task_policy(&memory), 16384, "max", exchange, NULL};
    model = mu_chat_model(&chat);
    if (mu_task_open(&options, &config.host, &task, &error) != MU_CONTEXT_OK) {
        fprintf(stderr, "%s\n", error);
        return 1;
    }
    if (mu_task_run(task, &config, &model, NULL, &result) != MU_OK) {
        (void)mu_task_close(task);
        return 1;
    }
    for (i = 0; i < result.main.context.count; ++i) {
        const mu_record_t *record = &result.main.context.records[i];
        if (record->kind != MU_RECORD_OBSERVATION) continue;
        ++observations;
        diagnose(&counts, record);
        if (record->data.observation.status == MU_ACTION_ERROR) ++errors;
        if (record->data.observation.status == MU_ACTION_DENIED) ++denied;
    }
    completed = result.error == MU_SESSION_OK && result.has_main && result.main.kind == MU_HOST_KERNEL_FINISH &&
                result.main.has_finish && result.main.finish == MU_COMPLETED;
    if (mu_task_close(task)) return 1;
    if (printf("{\"dispatches\":%zu,\"observations\":%zu,\"tool_errors\":%zu,\"denied\":%zu,"
               "\"invalid\":%zu,\"truncated\":%zu,\"nonzero\":%zu,\"launch\":%zu,\"timeouts\":%zu,"
               "\"session_error\":%d,\"host_error\":%d,\"finish\":%d}\n",
               result.main_dispatches, observations, errors, denied, counts.invalid, counts.truncated,
               counts.nonzero, counts.launch, counts.timeouts, (int)result.error, (int)result.main.error,
               result.main.has_finish ? (int)result.main.finish : -1) < 0 || fflush(stdout)) return 1;
    return completed ? 0 : 1;
}
