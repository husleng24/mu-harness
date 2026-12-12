#define _POSIX_C_SOURCE 200809L
#include "run.h"
#include "provider.h"
#include "approval.h"
#include "task.h"
#include "shared/posix_output.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int say(FILE *stream, const char *text)
{
    uint64_t now = mu_posix_now_ms();
    return now < UINT64_MAX - 1000 && mu_posix_notice(stream, text, now + 1000, NULL) == MU_POSIX_OK;
}
static int cancelled(void *context)
{
    const mu_approval_t *approval = context;
    return approval->failed || (approval->cancel != NULL && *approval->cancel != 0);
}
static int answer(mu_bytes_t span)
{
    static const char hex[] = "0123456789abcdef";
    char *safe;
    size_t i, used = 0;
    int rc;
    if (span.size > ((size_t)-1 - 2) / 4) return 0;
    safe = malloc(span.size * 4 + 2);
    if (safe == NULL) return 0;
    for (i = 0; i < span.size; ++i) {
        unsigned char ch = span.data[i];
        if ((ch < 32 && ch != '\n' && ch != '\t') || ch == 127) {
            safe[used++] = '\\'; safe[used++] = 'x'; safe[used++] = hex[ch >> 4]; safe[used++] = hex[ch & 15];
        } else safe[used++] = (char)ch;
    }
    safe[used++] = '\n'; safe[used] = 0;
    rc = say(stdout, safe); free(safe); return rc;
}
int mu_run_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    const char *error;
    size_t i;
    int result = 1;
    char line[256];
    mu_provider_t *provider = NULL;
    mu_task_t *task = NULL;
    mu_task_options_t options;
    mu_approval_t approval = {0};
    mu_context_result_t context_result;
    mu_provider_options_t selection;
    mu_provider_report_t report;
    mu_host_config_t config;
    const mu_host_result_t *run;
    const mu_task_context_t *context;
    mu_model_adapter_t adapter;
    mu_result_t rc;
    if (!mu_task_options_parse(argc, argv, &options) || options.model == NULL || options.text == NULL) goto usage;
    if (*cancel) return 130;
    approval.allow_write = options.allow_write; approval.allow_exec = options.allow_exec;
    approval.input = stdin; approval.output = stderr; approval.cancel = cancel; approval.timeout_ms = 300000;
    selection = (mu_provider_options_t){ options.provider, options.model, mu_task_policy(),
        options.requests, (uint32_t)options.max_tokens, options.effort };
    provider = mu_provider_open(&selection, &adapter, &error);
    if (provider == NULL) { (void)say(stderr, error); (void)say(stderr, "\n"); goto done; }
    config = mu_task_host_config(options.steps);
    config.cancel = (mu_cancel_t){cancelled, &approval};
    config.authorize = mu_cli_authorize; config.authorization_context = &approval;
    context_result = mu_task_open(&options, &config, &task, &error);
    if (context_result != MU_CONTEXT_OK) {
        (void)say(stderr, error); (void)say(stderr, "\nmodel_http_attempts=0; workspace context not loaded\n");
        if (context_result == MU_CONTEXT_CANCELLED) result = 130;
        goto done;
    }
    context = mu_task_context(task);
    (void)snprintf(line, sizeof(line), "workspace_rules=%s source=workspace-root/AGENTS.md bytes=%zu\n",
                   context->rules_present ? "loaded" : "absent", context->rules_bytes);
    if (!say(stderr, line)) goto done;
    rc = mu_task_run(task, &adapter);
    run = mu_task_result(task);
    report = mu_provider_report(provider);
    (void)snprintf(line, sizeof(line), "model_http_attempts=%zu last_http_status=%ld host_api=%d\n",
                   report.attempts, report.status, (int)rc);
    if (!say(stderr, line) || rc != MU_OK) goto done;
    /* Diagnostics expose metadata, not native reasoning, credentials, task text
     * or file contents. Approval prompts separately display action parameters. */
    for (i = 0; i < run->context.count; ++i) {
        const mu_record_t *record = &run->context.records[i];
        if (record->kind == MU_RECORD_DECISION)
            (void)snprintf(line, sizeof(line), "decision request=%zu kind=%d bytes=%zu\n", record->request_id,
                           (int)record->data.decision.kind, record->data.decision.text.size);
        else if (record->kind == MU_RECORD_ACTION)
            (void)snprintf(line, sizeof(line), "proposed model_request=%zu action=%zu\n", record->request_id, record->data.action.id);
        else if (record->kind == MU_RECORD_OBSERVATION)
            (void)snprintf(line, sizeof(line), "observation request=%zu model_request=%zu action=%zu status=%d bytes=%zu\n",
                           record->request_id, record->data.observation.model_request_id, record->data.observation.action_id,
                           (int)record->data.observation.status, record->data.observation.output.size);
        else continue;
        if (!say(stderr, line)) goto done;
    }
    (void)snprintf(line, sizeof(line), "host_kind=%d host_error=%d stage=%d has_finish=%d finish=%d\n",
                   (int)run->kind, (int)run->error, (int)run->stage, run->has_finish, run->has_finish ? (int)run->finish : -1);
    if (!say(stderr, line)) goto done;
    if (run->context.count && run->context.records[run->context.count - 1].kind == MU_RECORD_DECISION &&
        !answer(run->context.records[run->context.count - 1].data.decision.text)) goto done;
    if (run->kind == MU_HOST_KERNEL_FINISH && run->has_finish) {
        if (run->finish == MU_COMPLETED) result = 0;
        else if (run->finish == MU_CANCELLED) result = 130;
    }
done:
    if (mu_task_close(task) != 0) {
        (void)say(stderr, "Task cleanup remains incomplete; resources and configuration retained until process exit.\n");
        provider = NULL; result = 1;
    }
    mu_provider_close(provider);
    if (approval.failed) { (void)say(stderr, "Authorization I/O failed; the run was stopped.\n"); result = 1; }
    if (result == 1) (void)say(stderr, "Task not verified as completed. No automatic retry.\n");
    return result;
usage:
    (void)say(stderr, "Usage: mu run [--provider codex|anthropic|kimi|glm|deepseek|doubao|gemini] --model ID --workspace /absolute/directory --allow-read [--allow-write] [--allow-exec] [--command-timeout-ms N] [--requests N] [--steps N] [--max-tokens N (not Codex)] [--reasoning-effort LEVEL (Codex or DeepSeek; see mu --help)] -- TASK\nWrite/exec flags enable per-action terminal prompts, not automatic approval. Noninteractive actions are denied. --allow-read also authorizes loading/sending workspace-root AGENTS.md (up to 16384 bytes) at task start.\n");
    return 2;
}
