/* Disposable Harbor containers only. Never linked into the production CLI.
 * JSONL carries one complete Chat request and response per turn. The parent
 * owns transport and credentials; the worker never receives a provider key. */
#define _POSIX_C_SOURCE 200809L
#include "models/protocols/chat_completions/chat.h"
#include "decision_local.h"
#include "task.h"
#include "shared/json.h"
#include "actions/local_tools.h"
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

/* The long profile allows two actions per model turn on average. The
 * historical control retains its original independent limits. */
enum { LONG_REQUESTS = 256, LONG_STEPS = 3 * LONG_REQUESTS };

typedef struct {
    /* One published observation consumes one step. Never retain its payload. */
    const char *outcomes[LONG_STEPS];
    struct { size_t index; const char *out, *err; } streams[LONG_STEPS];
    mu_local_scope_t scope;
    size_t proposed, validated, authorized, executed, observations, errors, denied, invalid;
    size_t truncated, nonzero, launch, timeouts, incomplete, signals, not_started, tool_cleanup;
    size_t steps, validated_id, committed_id;
    mu_local_operation_t operation;
    const char *chat_error;
} diagnostics_t;

static mu_host_authorization_t sandbox_policy(void *ctx, const mu_request_t *request)
{
    diagnostics_t *counts = ctx;
    ++counts->validated;
    counts->validated_id = request->id;
    counts->operation = mu_local_observed(request->data.action.action.name);
    if (mu_local_request(request->data.action.action.name, counts->scope) != MU_LOCAL_UNAVAILABLE) {
        ++counts->authorized;
        return MU_HOST_AUTH_ALLOW;
    }
    return MU_HOST_AUTH_DENY;
}

/* Return only literals from this allowlist. Contents, file names and even
 * diagnostic strings stay in the task container. A replacement can precede
 * a durability error, so record the effect independently of success. */
static const char *outcome(yyjson_val *root, mu_action_status_t status)
{
    const char *const reads[] = {"read_open", "read_directory", "read_offset", "read_nul", "read_utf8", "read_changed"};
    yyjson_val *applied = yyjson_obj_get(root, "applied");
    size_t i;
    if (yyjson_is_true(applied)) return status == MU_ACTION_OK ? "replaced" : "replaced_error";
    if (yyjson_is_null(applied)) return "uncertain";
    if (status == MU_ACTION_OK) return yyjson_is_false(yyjson_obj_get(root, "complete")) ? "partial" : "ok";
    if (yyjson_is_false(yyjson_obj_get(root, "started"))) {
        yyjson_val *error = yyjson_obj_get(root, "error");
        if (yyjson_equals_str(error, "cwd_unavailable")) return "cwd_unavailable";
        if (yyjson_equals_str(error, "process_setup")) return "process_setup";
    }
    if (yyjson_equals_str(yyjson_obj_get(root, "error"), "process_exit") &&
        yyjson_is_uint(yyjson_obj_get(root, "exit_code"))) return "exit_nonzero";
    for (i = 0; i < sizeof(reads) / sizeof(*reads); ++i)
        if (yyjson_equals_str(yyjson_obj_get(root, "code"), reads[i])) return reads[i];
    return "error";
}

/* "clear" says only that the truncation flag is off. A killed process
 * can still have incomplete output. Never inspect stream contents. */
static const char *coverage(yyjson_val *root, const char *flag, const char *tail)
{
    yyjson_val *suffix = yyjson_obj_get(root, tail);
    if (!yyjson_is_true(yyjson_obj_get(root, flag))) return "clear";
    if (!suffix) return "prefix";
    return yyjson_get_uint(yyjson_obj_get(suffix, "omitted_bytes")) ? "gap" : "adjacent";
}

static const char *diagnose(diagnostics_t *counts, const mu_record_t *r)
{
    mu_json_t json = {0};
    mu_bytes_t output = r->data.observation.output;
    const char *result = "error";
    /* A retrieved observation can describe an earlier write or nonzero
     * exit. Its bytes say nothing about a new effect of this request. */
    if (counts->operation == MU_LOCAL_EVIDENCE || counts->operation == MU_LOCAL_LOG)
        return r->data.observation.status == MU_ACTION_OK ? "ok" : "error";
    if (mu_json_read(&json, output.data, output.size, MU_LOCAL_OUTPUT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        const char *error = mu_json_string(yyjson_obj_get(root, "error"));
        yyjson_val *cleanup = yyjson_obj_get(root, "cleanup_error");
        result = outcome(root, r->data.observation.status);
        if (counts->operation == MU_LOCAL_PROCESS &&
            (yyjson_is_true(yyjson_obj_get(root, "stdout_truncated")) ||
             yyjson_is_true(yyjson_obj_get(root, "stderr_truncated")))) {
            size_t i = counts->truncated++;
            counts->streams[i].index = counts->observations;
            counts->streams[i].out = coverage(root, "stdout_truncated", "stdout_tail");
            counts->streams[i].err = coverage(root, "stderr_truncated", "stderr_tail");
        }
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
    return result;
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
        if (counts->observations >= LONG_STEPS) return 1;
        if (r->data.observation.status == MU_ACTION_ERROR) ++counts->errors;
        if (r->request_id != counts->validated_id) {
            ++counts->invalid;
            counts->outcomes[counts->observations++] = "invalid";
        } else if (r->data.observation.status == MU_ACTION_DENIED) {
            ++counts->denied;
            counts->outcomes[counts->observations++] = "denied";
        } else {
            ++counts->executed;
            counts->outcomes[counts->observations] = diagnose(counts, r);
            ++counts->observations;
        }
    }
    return 0;
}

static mu_memory_options_t memory_profile(const char *profile)
{
    if (!strcmp(profile, "--long")) return (mu_memory_options_t){MU_MEMORY_DECISION, 0, 2};
    if (!strcmp(profile, "--native")) return (mu_memory_options_t){MU_MEMORY_DECISION, 0, LONG_REQUESTS};
    if (!strcmp(profile, "--checkpoint")) return (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 8, 2};
    if (!strcmp(profile, "--checkpoint=4,2")) return (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 4, 2};
    if (!strcmp(profile, "--checkpoint=3,1")) return (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 3, 1};
    if (!strcmp(profile, "--checkpoint=2,1")) return (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 2, 1};
    return (mu_memory_options_t){0};
}

int main(int argc, char **argv)
{
    const char *profile = argc == 5 ? argv[3] : "";
    mu_memory_options_t memory = memory_profile(profile);
    int extended = memory.mode != MU_MEMORY_KEEP;
    mu_local_decision_t decision;
    char workspace[1024];
    const char *error;
    mu_task_options_t options = mu_task_options_defaults();
    mu_session_config_t config = {0};
    mu_session_result_t result = {0};
    mu_task_t *task = NULL;
    mu_chat_config_t chat;
    mu_model_adapter_t model;
    diagnostics_t counts = {0};
    size_t i;
    int completed, cleanup_failed;
    /* This guard prevents accidental use on the runner. Only the external
     * orchestrator can ensure a fresh sandbox with no keys or host mounts. */
    if ((argc != 4 && !extended && strcmp(profile, "--search")) ||
        strcmp(argv[1], "--isolated-harbor") || access("/.dockerenv", F_OK) ||
        !getcwd(workspace, sizeof(workspace)) || !strcmp(workspace, "/")) return 2;
    options.workspace = workspace;
    options.text = argv[argc - 1];
    options.scope.search = argc == 5;
    options.allow_read = options.scope.write = options.scope.exec = 1;
    config.host = mu_task_host_config(extended ? LONG_STEPS : 64);
    if (extended) {
        if (mu_local_decision_init(&decision, options.text) != MU_OK) return 1;
        options.scope.evidence = &decision.evidence;
        mu_task_decision_config(&config, &decision.memory);
    }
    counts.scope = options.scope;
    config.host.authorization_context = &counts;
    config.host.observe = observe;
    config.host.observer_context = &counts;
    config.host.authorize_request = sandbox_policy;
    config.policy = mu_summary_policy(&memory);
    config.model_requests = extended ? LONG_REQUESTS : 20;
    chat = (mu_chat_config_t){.model = argv[2], .instructions = mu_task_policy(&memory),
        .max_tokens = 16384, .post = exchange,
        .reasoning_effort = extended && !strcmp(argv[2], "deepseek-ai/DeepSeek-V4.1-Flash") ? "high" : NULL};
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
    if (putchar('{') == EOF) return 1;
    if (counts.scope.evidence) {
        if (fputs("\"process_streams\":[", stdout) == EOF) return 1;
        for (i = 0; i < counts.truncated; ++i)
            if (printf("%s[%zu,\"%s\",\"%s\"]", i ? "," : "", counts.streams[i].index,
                       counts.streams[i].out, counts.streams[i].err) < 0) return 1;
        if (fputs("],", stdout) == EOF) return 1;
    }
    if (result.rejected_index_bytes &&
        printf("\"rejected_index_bytes\":%zu,", result.rejected_index_bytes) < 0) return 1;
    if (fputs("\"outcomes\":[", stdout) == EOF) return 1;
    for (i = 0; i < counts.observations; ++i)
        if (printf("%s\"%s\"", i ? "," : "", counts.outcomes[i]) < 0) return 1;
    if (printf("],\"dispatch_limit\":%zu,\"dispatches\":%zu,\"summary_dispatches\":%zu,\"proposed\":%zu,\"validated\":%zu,"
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
