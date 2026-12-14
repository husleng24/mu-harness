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

typedef struct {
    size_t proposed, validated, authorized, executed, observations, errors, denied, invalid;
    size_t truncated, nonzero, launch, timeouts, incomplete, signals, not_started, tool_cleanup;
    size_t steps, validated_id, committed_id;
    const char *chat_error;
} diagnostics_t;

static mu_host_authorization_t sandbox_policy(void *ctx, const mu_request_t *request)
{
    const char *const allowed[] = {"read_file", "edit_file", "write_file", "run_process"};
    mu_bytes_t name = request->data.action.action.name;
    diagnostics_t *counts = ctx;
    size_t i;
    ++counts->validated;
    counts->validated_id = request->id;
    for (i = 0; i < sizeof(allowed) / sizeof(*allowed); ++i)
        if (name.size == strlen(allowed[i]) && !memcmp(name.data, allowed[i], name.size)) {
            ++counts->authorized;
            return MU_HOST_AUTH_ALLOW;
        }
    return MU_HOST_AUTH_DENY;
}

static void diagnose(diagnostics_t *counts, mu_bytes_t output)
{
    mu_json_t json = {0};
    if (mu_json_read(&json, output.data, output.size, MU_LOCAL_OUTPUT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        const char *error = mu_json_string(yyjson_obj_get(root, "error"));
        yyjson_val *cleanup = yyjson_obj_get(root, "cleanup_error");
        if (yyjson_is_true(yyjson_obj_get(root, "stdout_truncated")) ||
            yyjson_is_true(yyjson_obj_get(root, "stderr_truncated"))) ++counts->truncated;
        if (yyjson_is_true(yyjson_obj_get(root, "output_incomplete"))) ++counts->incomplete;
        if (yyjson_is_true(yyjson_obj_get(root, "timed_out"))) ++counts->timeouts;
        if (yyjson_get_int(yyjson_obj_get(root, "signal"))) ++counts->signals;
        if (yyjson_is_false(yyjson_obj_get(root, "started"))) ++counts->not_started;
        if (yyjson_get_int(yyjson_obj_get(root, "launch_errno"))) ++counts->launch;
        else if (yyjson_get_int(yyjson_obj_get(root, "exit_code"))) ++counts->nonzero;
        /* A failed temporary file close can be the primary mutation error.
         * Inspect only top-level tool fields, never nested content. */
        if ((cleanup && !yyjson_equals_str(cleanup, "none")) ||
            (error && strstr(error, "_close"))) ++counts->tool_cleanup;
    }
    mu_json_close(&json);
}

/* Count deltas once even when old records leave hot history. Correlate a
 * rejection by request ID, never by comparing user-controlled output text. */
static int observe(void *ctx, const mu_context_t *delta)
{
    diagnostics_t *counts = ctx;
    size_t i;
    for (i = 0; i < delta->count; ++i) {
        const mu_record_t *r = &delta->records[i];
        if (r->kind == MU_RECORD_ACTION) ++counts->proposed;
        if (r->kind == MU_RECORD_DECISION || r->kind == MU_RECORD_OBSERVATION) {
            ++counts->steps;
            counts->committed_id = r->request_id;
        }
        if (r->kind == MU_RECORD_DECISION && r->data.decision.kind == MU_DECISION_FAILURE)
            counts->chat_error = mu_chat_failure_code(r->data.decision.text);
        if (r->kind != MU_RECORD_OBSERVATION) continue;
        ++counts->observations;
        if (r->data.observation.status == MU_ACTION_ERROR) ++counts->errors;
        if (r->request_id != counts->validated_id) ++counts->invalid;
        else if (r->data.observation.status == MU_ACTION_DENIED) ++counts->denied;
        else {
            ++counts->executed;
            diagnose(counts, r->data.observation.output);
        }
    }
    return 0;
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
    int completed, cleanup_failed;
    /* This guard prevents accidental use on the runner. Only the external
     * orchestrator can ensure a fresh sandbox with no keys or host mounts. */
    if (argc != 4 || strcmp(argv[1], "--isolated-harbor") || access("/.dockerenv", F_OK) ||
        !getcwd(workspace, sizeof(workspace)) || !strcmp(workspace, "/")) return 2;
    options.workspace = workspace;
    options.text = argv[3];
    options.allow_read = options.scope.write = options.scope.exec = 1;
    config.host = mu_task_host_config(64);
    config.host.authorization_context = &counts;
    config.host.observe = observe;
    config.host.observer_context = &counts;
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
    /* One last retrieval can lack a public decision or observation. In
     * particular, a model boundary costs a step even if dispatch is refused. */
    if (result.main.request_id && result.main.request_id != counts.committed_id) {
        ++counts.steps;
        if (result.main.tool_executed) ++counts.executed;
    }
    cleanup_failed = result.main.unclosed_model || result.main.unclosed_tool || result.unclosed_summary;
    if (mu_task_close(task)) cleanup_failed = 1;
    completed = !cleanup_failed && result.error == MU_SESSION_OK && result.has_main &&
                result.main.kind == MU_HOST_KERNEL_FINISH && result.main.has_finish && result.main.finish == MU_COMPLETED;
    if (printf("{\"dispatch_limit\":%zu,\"dispatches\":%zu,\"summary_dispatches\":%zu,\"proposed\":%zu,\"validated\":%zu,"
               "\"authorized\":%zu,\"executed\":%zu,\"observations\":%zu,\"tool_errors\":%zu,\"denied\":%zu,"
               "\"invalid\":%zu,\"truncated\":%zu,\"nonzero\":%zu,\"launch\":%zu,\"timeouts\":%zu,"
               "\"steps\":%zu,\"not_started\":%zu,\"tool_cleanup\":%zu,"
               "\"incomplete\":%zu,\"signals\":%zu,\"cleanup_failed\":%d,\"observation_missing\":%d,"
               "\"last_request_id\":%zu,\"chat_error\":\"%s\",\"session_error\":%d,\"host_error\":%d,\"finish\":%d}\n",
               config.model_requests, result.main_dispatches, result.summary_dispatches, counts.proposed, counts.validated,
               counts.authorized, counts.executed, counts.observations, counts.errors, counts.denied,
               counts.invalid, counts.truncated, counts.nonzero, counts.launch, counts.timeouts,
               counts.steps, counts.not_started, counts.tool_cleanup,
               counts.incomplete, counts.signals, cleanup_failed, result.main.observation_missing,
               result.main.request_id, counts.chat_error ? counts.chat_error : "none",
               (int)result.error, (int)result.main.error, result.main.has_finish ? (int)result.main.finish : -1) < 0 ||
        fflush(stdout)) return 1;
    return completed ? 0 : 1;
}
