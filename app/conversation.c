#include "conversation.h"
#include "agents.h"
#include "tools/jobs.h"
#include "tools/mcp.h"
#include <stdlib.h>

struct mu_conversation {
    mu_task_options_t options;
    mu_host_storage_t storage;
    mu_host_session_t host;
    mu_task_t *retained;
    size_t attempts;
#ifdef MU_WITH_STORE
    mu_history_t *history;
#endif
    int failed;
};
static mu_conversation_t *open_conversation(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const mu_turn_journal_t *journal, const char **error)
{
    mu_conversation_t *s;
    mu_host_config_t config = mu_task_host_config(options->steps);
    if (!options->allow_read) { *error = "Workspace read/send consent required"; return NULL; }
    *error = "Cannot allocate bounded session storage";
    s = calloc(1, sizeof(*s));
    if (s == NULL) return NULL;
    s->options = *options; s->options.text = NULL;
    if (!mu_task_storage_init(&s->storage, &config.kernel) ||
        (journal ? mu_host_session_init_logged(&s->host, model, &s->storage, journal)
                 : mu_host_session_init(&s->host, model, &s->storage)) != MU_OK) {
        (void)mu_conversation_close(s); return NULL;
    }
    *error = NULL; return s;
}
mu_conversation_t *mu_conversation_open(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const char **error)
{
    return open_conversation(options, model, NULL, error);
}
#ifdef MU_WITH_STORE
mu_conversation_t *mu_conversation_open_saved(const mu_task_options_t *options,
    const mu_model_adapter_t *model, mu_history_t *history, const mu_history_ref_t *revision,
    const char **error)
{
    mu_turn_journal_t journal;
    mu_conversation_t *s;
    *error = mu_history_bind(history, revision, options->model ? options->provider : "offline",
        options->model ? options->model : "demo", mu_local_is_reader, &journal);
    if (*error) return NULL;
    s = open_conversation(options, model, &journal, error);
    if (s) {
        s->history = history;
        mu_history_track(history, options->receipt);
    }
    return s;
}
int mu_conversation_recording(const mu_conversation_t *s)
{
    return s && s->history;
}
const char *mu_conversation_effects(mu_conversation_t *s, int *blocked)
{
    mu_history_pending_t pending = {0};
    const char *error = s->history ? mu_history_pending(s->history, &pending) : NULL;
    if (!error) *blocked = pending.ref.session != 0;
    return error;
}
#endif
const mu_task_options_t *mu_conversation_options(const mu_conversation_t *s) { return &s->options; }
/* A local adapter failure can consume a dispatch without issuing HTTP.
 * Charge before prepare. With a journal, ATTEMPT owns the durable charge. */
static int reserve_dispatch(void *context)
{
    mu_conversation_t *s = context;
    mu_budget_t *b = &s->options.receipt->budget;
    if (!mu_budget_left(*b)) return 0;
#ifdef MU_WITH_STORE
    if (s->history) return 1;
#endif
    ++b->charged;
    return 1;
}
mu_conversation_result_t mu_conversation_run(mu_conversation_t *s, mu_turn_input_t input,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error)
{
    mu_task_t *task = NULL;
    mu_host_config_t host = *config;
    int durable = 0;
    mu_context_result_t opened;
    mu_result_t rc;
    *error = "Session stopped; use /new. No task was replayed";
    if (!mu_conversation_ready(s)) return MU_CONVERSATION_ERROR;
    if (input.source == MU_INPUT_HANDOFF && mu_conversation_context(s).count) {
        s->failed = 1; *error = "Handoff requires a fresh session"; return MU_CONVERSATION_ERROR;
    }
#ifdef MU_WITH_STORE
    durable = s->history != NULL;
#endif
    if (s->options.scope.delegate) mu_agents_begin(s->options.scope.delegate, &host, durable);
    else if (s->options.receipt && s->options.receipt->budget.granted) {
        host.reserve_model = reserve_dispatch;
        host.budget_context = s;
    }
    opened = mu_task_open_turn(&s->options, input, &host, &task, error);
    if (opened != MU_CONTEXT_OK) {
        mu_agents_end(s->options.scope.delegate);
        s->failed = 1;
        return opened == MU_CONTEXT_CANCELLED ? MU_CONVERSATION_CANCELLED : MU_CONVERSATION_ERROR;
    }
    rc = mu_task_run_session(task, &s->host, result);
    mu_agents_end(s->options.scope.delegate);
    *error = NULL;
    if (s->options.attempts && s->options.receipt) {
        mu_budget_t *b = &s->options.receipt->budget;
        size_t calls = s->options.attempts(s->options.meter);
        if (b->http > b->charged || calls < s->attempts || calls - s->attempts > b->charged - b->http) {
            *error = "Inconsistent model attempt count. Stop and inspect the task";
            s->failed = 1;
        } else {
            b->http += calls - s->attempts;
            s->attempts = calls;
        }
    }
    if (mu_task_close(task) != 0) {
        s->retained = task; s->failed = 1;
        *error = "Session task cleanup incomplete; owner retained";
    }
    if (rc != MU_OK) {
        s->failed = 1; *error = "Session Host API failed"; return MU_CONVERSATION_ERROR;
    }
    if (s->options.scope.jobs || s->options.scope.mcp) {
        mu_jobs_t *jobs = s->options.scope.jobs;
        mu_mcp_t *mcp = s->options.scope.mcp;
        int failed = 0;
        if (!mu_conversation_ready(s)) {
            if (mu_mcp_stop(mcp)) failed = 1;
            if (mu_jobs_stop_all(jobs)) failed = 1;
        }
        if (mu_mcp_record(mcp, s->options.receipt) || mu_jobs_record(jobs, s->options.receipt) || failed) {
            s->failed = 1; *error = "Cannot confirm job cleanup or status";
        }
    }
#ifdef MU_WITH_STORE
    if (s->history) {
        const char *diagnostic = mu_history_finish(s->history, result);
        if (diagnostic) {
            s->failed = 1;
            if (!*error) *error = diagnostic;
        }
    }
#endif
    return MU_CONVERSATION_RESULT;
}
int mu_conversation_ready(const mu_conversation_t *s)
{
    return s != NULL && !s->failed && mu_host_session_ready(&s->host);
}
mu_context_t mu_conversation_context(const mu_conversation_t *s)
{
    return mu_host_session_context(s == NULL ? NULL : &s->host);
}
int mu_conversation_close(mu_conversation_t *s)
{
    if (s == NULL) return 0;
    s->failed = 1;
    if (mu_task_close(s->retained) != 0) return 1;
    s->retained = NULL;
    if (mu_host_session_close(&s->host) != 0) return 1;
#ifdef MU_WITH_STORE
    if (s->history) mu_history_track(s->history, NULL);
#endif
    mu_task_storage_close(&s->storage);
    free(s);
    return 0;
}
