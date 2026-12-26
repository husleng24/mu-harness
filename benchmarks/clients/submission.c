/* Disposable Linux guest only. Exercise the unmodified application entry and
 * Chat adapter with a separate local process in place of the HTTP transport. */
#define _POSIX_C_SOURCE 200809L
#include "models/protocols/chat_completions/chat.h"
#include "submission.h"
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    const char *arguments;
    size_t actions;
} control_t;

static int equals(mu_bytes_t actual, const char *expected)
{
    return actual.size == strlen(expected) && !memcmp(actual.data, expected, actual.size);
}

static mu_host_authorization_t authorize(void *context, const mu_request_t *request)
{
    control_t *control = context;
    const mu_action_t *action = &request->data.action.action;
    if (++control->actions != 1 || !equals(action->name, "bash") ||
        !equals(action->arguments, control->arguments)) return MU_HOST_AUTH_DENY;
    return MU_HOST_AUTH_ALLOW;
}

/* One JSON object per line. The parent supervises the process deadline. */
static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    size_t used = 0;
    int ch;
    (void)context;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (puts(body) == EOF || fflush(stdout)) return MU_HTTP_ERROR;
    while ((ch = getchar()) != '\n') {
        if (ch == EOF || !ch) return MU_HTTP_ERROR;
        if (used == capacity) return MU_HTTP_CAPACITY;
        response[used++] = (char)ch;
    }
    *size = used;
    *status = 200;
    return MU_HTTP_OK;
}

static int inspect(const mu_submission_result_t *r, size_t limit)
{
    const mu_host_result_t *run = &r->session.main;
    const mu_record_t *last;
    size_t i, observations = 0;
    if (!r->dispatched || r->api != MU_OK || !r->session.has_main ||
        r->session.main_dispatches != limit || r->session.summary_dispatches) return 1;
    for (i = 0; i < run->context.count; ++i) {
        const mu_record_t *record = &run->context.records[i];
        if (record->kind != MU_RECORD_OBSERVATION) continue;
        if (record->data.observation.status != MU_ACTION_OK) return 1;
        ++observations;
    }
    if (observations != 1) return 1;
    if (limit == 1) return !r->ready && r->session.error == MU_SESSION_BUDGET ? 3 : 1;
    if (!r->ready || r->session.error != MU_SESSION_OK || run->finish != MU_COMPLETED) return 1;
    last = &run->context.records[run->context.count - 1];
    return last->kind == MU_RECORD_DECISION && equals(last->data.decision.text, "control-complete") ? 0 : 1;
}

int main(int argc, char **argv)
{
    mu_run_options_t options = mu_run_options_defaults();
    control_t control = {0};
    mu_submission_policy_t policy = {.context=&control, .authorize=authorize};
    mu_submission_t *owner = NULL;
    mu_chat_config_t chat = {0};
    mu_agent_model_t model = {0};
    const char *error;
    int rc = 1;
    if (argc != 5 || (getuid() != 1000 && getuid() != 1005) || access("/suite", R_OK) ||
        (strcmp(argv[1], "1") && strcmp(argv[1], "2"))) return 1;
    control.arguments = argv[4];
    options.task.requests = (size_t)(argv[1][0] - '0');
    options.task.model = argv[2];
    options.task.text = argv[3];
    options.task.provider = "stdio";
    options.task.workspace = "/src";
    options.task.allow_read = options.task.scope.exec = options.task.scope.write = 1;
    options.task.command_timeout_ms = 5000;
    chat.model = options.task.model;
    chat.instructions = mu_submission_instructions(&options);
    chat.max_tokens = 4096;
    chat.reasoning_effort = "high";
    chat.post = post;
    chat.transport = &control;
    model.adapter = mu_chat_model(&chat);
    error = mu_submission_open(&options, &policy, &owner);
    if (!error) error = mu_submission_run(owner, &model, NULL);
    if (error) fprintf(stderr, "submission error %.120s\n", error);
    else {
        const mu_submission_result_t *r = mu_submission_result(owner);
        if (control.actions == 1) rc = inspect(r, options.task.requests);
        if (rc == 1) fprintf(stderr, "actions=%zu api=%d dispatched=%zu session=%d ready=%d\n",
            control.actions, r->api, r->session.main_dispatches, r->session.error, r->ready);
    }
    if (owner && mu_submission_close(&owner)) return 1;
    if (!rc) fputs("control-complete\n", stderr);
    if (rc == 3) fputs("native-budget\n", stderr);
    return rc;
}
