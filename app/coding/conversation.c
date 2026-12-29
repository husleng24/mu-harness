#include "conversation.h"
#include "agents.h"
#include "task_resources.h"
#include "workspace/operations.h"
#include "evidence/log.h"
#include <stdlib.h>
#include <unistd.h>

struct mu_conversation {
    mu_task_options_t options;
    mu_workspace_id_t identity;
    mu_task_resources_t owned;
    mu_delegation_t *children;
    mu_host_storage_t storage;
    mu_host_session_t host;
    mu_task_t *retained;
    size_t attempts;
    mu_review_source_t blocked;
    int local_pending; /* Volatile session without an external receipt. */
#ifdef MU_WITH_STORE
    mu_history_t *history;
#endif
    int failed;
};
int mu_conversation_prepare(const mu_task_options_t *task, int metered, const mu_plan_t *accepted,
                            mu_task_options_t *instance)
{
    mu_task_options_t o = *task;
    mu_budget_t budget;
    if (!o.receipt || o.runtime || o.require_runtime) return 0;
    budget = o.receipt->budget;
    /* Funding belongs to the task, even if planning removes delegation. */
    if (metered || o.parallel || budget.granted) {
        if (!budget.granted && o.receipt->known) return 0;
        if (!budget.granted) budget.granted = o.requests;
        o.requests = mu_budget_left(budget);
        if (!o.requests) return 0;
    }
    if (o.plan || (o.receipt->planning && !accepted)) mu_task_restrict_plan(&o);
    else o.approved = accepted;
    o.receipt->budget = budget;
    *instance = o;
    return 1;
}
static mu_conversation_t *open_conversation(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const mu_turn_journal_t *journal, const char **error)
{
    mu_conversation_t *s;
    mu_host_config_t config = mu_task_host_config(options->steps);
    int root;
    *error = "Cannot allocate bounded session storage";
    s = calloc(1, sizeof(*s));
    if (s == NULL) return NULL;
    s->options = *options; s->options.text = NULL;
    if (s->options.plan) mu_task_restrict_plan(&s->options);
    root = mu_workspace_root(options->workspace, options->workspace_id, &s->identity);
    if (root < 0 || close(root)) {
        *error = "Cannot bind session workspace"; free(s); return NULL;
    }
    s->options.workspace_id = &s->identity;
    /* A narrower conversation needs its own foreground logs, not a fresh
     * one-turn owner or the caller's wider background inventory. */
    if (!s->options.jobs && mu_jobs_background(s->options.scope.jobs)) s->options.scope.jobs = NULL;
    *error = mu_task_resources_bind(&s->owned, &s->options, &s->identity, &s->options.scope);
    if (*error) { free(s); return NULL; }
    *error = "Cannot allocate bounded session storage";
    if (!mu_task_storage_init(&s->storage, &config.kernel) ||
        (journal ? mu_host_session_init_logged(&s->host, model, &s->storage, journal)
                 : mu_host_session_init(&s->host, model, &s->storage)) != MU_OK) {
        (void)mu_conversation_close(s); return NULL;
    }
    *error = NULL; return s;
}
#ifdef MU_WITH_STORE
/* A tracked live count is exempt from the pending-job check only for
 * resources actually owned by this instance. Check the saved revision
 * before attaching a new owner or accepting a larger grant. */
static const char *resume_receipt(mu_history_t *history, mu_history_ref_t revision, const mu_task_options_t *options)
{
    const mu_receipt_t *receipt = options->receipt;
    mu_receipt_t saved = {0};
    const char *error = mu_history_receipt(history, revision, &saved);
    if (error) return error;
    if (saved.live) return "Reconcile unconfirmed resources before resuming";
    if (!saved.known) return NULL;
    if (!receipt || !receipt->known || receipt->budget.granted < saved.budget.granted ||
        receipt->budget.charged != saved.budget.charged || receipt->budget.held ||
        receipt->budget.http != saved.budget.http)
        return "Reload the task receipt at the selected revision before resuming";
    if (saved.planning) {
        int revising = options->plan && receipt->planning >= saved.planning;
        int starting = !options->plan && options->approved && options->approved->accepted &&
            options->approved->revision == saved.planning;
        if (!revising && !starting) return "Resume the read-only plan or confirm its selected revision";
    }
    return NULL;
}
#endif
mu_conversation_t *mu_conversation_start(const mu_task_options_t *options, const mu_model_adapter_t *model,
    const mu_conversation_binding_t *binding, const char **error)
{
    mu_turn_journal_t *writer = NULL;
    mu_conversation_t *s;
#ifdef MU_WITH_STORE
    mu_turn_journal_t journal;
    mu_task_options_t selected;
#endif
    if (!options->allow_read) { *error = "Workspace read/send consent required"; return NULL; }
    if (options->runtime || options->require_runtime || options->candidate.output || !mu_task_candidate_scope(options)) {
        *error = "Restricted candidates require a one-shot task"; return NULL;
    }
    if (binding->revision && !binding->history) { *error = "Missing selected history"; return NULL; }
    if (binding->history) {
#ifdef MU_WITH_STORE
        selected = *options;
        selected.workspace_id = mu_history_workspace(binding->history, options->workspace, options->workspace_id);
        if (!selected.workspace_id) { *error = "History and task workspace differ"; return NULL; }
        options = &selected;
        if (binding->revision) {
            *error = resume_receipt(binding->history, *binding->revision, options);
            if (*error) return NULL;
        }
        *error = mu_history_bind(binding->history, binding->revision, options->model ? options->provider : "offline",
            options->model ? options->model : "demo", mu_local_is_reader, &journal);
        if (*error) return NULL;
        writer = &journal;
#else
        *error = "History unavailable in this build";
        return NULL;
#endif
    }
    s = open_conversation(options, model, writer, error);
    if (!s) return NULL;
    if (s->options.parallel && !s->options.scope.delegate) {
        s->children = mu_agents_open(&s->options, &s->identity, binding->child, binding->review, error);
        if (!s->children) { (void)mu_conversation_close(s); return NULL; }
        s->options.scope.delegate = s->children;
    }
#ifdef MU_WITH_STORE
    s->history = binding->history;
    if (s->history) mu_history_track(s->history, options->receipt);
#endif
    return s;
}
mu_conversation_t *mu_conversation_open(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const char **error)
{
    return mu_conversation_start(options, model, &(mu_conversation_binding_t){0}, error);
}
const char *mu_conversation_sync(mu_conversation_t *s, const mu_task_resources_t *resources,
    mu_receipt_t *receipt, int force, int *saved)
{
    size_t previous = receipt->live;
    *saved = 0;
    if (s && s->options.receipt != receipt) return "Mismatched session receipt";
    if (mu_task_resources_record(resources->mcp, resources->jobs, receipt)) return "Cannot collect process status";
#ifdef MU_WITH_STORE
    if ((force || previous != receipt->live) && s && s->history && mu_history_position(s->history).ref.session) {
        const char *error = mu_history_save(s->history);
        if (error) return error;
        *saved = 1;
    }
#else
    (void)force; (void)previous;
#endif
    return NULL;
}
#ifdef MU_WITH_STORE
mu_conversation_t *mu_conversation_open_saved(const mu_task_options_t *options,
    const mu_model_adapter_t *model, mu_history_t *history, const mu_history_ref_t *revision,
    const char **error)
{
    mu_conversation_binding_t binding = {.history=history, .revision=revision};
    if (!history) { *error = "Missing selected history"; return NULL; }
    return mu_conversation_start(options, model, &binding, error);
}
int mu_conversation_recording(const mu_conversation_t *s)
{
    return s && s->history;
}
#endif
static const char *pending(mu_conversation_t *s, mu_review_source_t *source)
{
    if (s->local_pending || (s->options.receipt && s->options.receipt->local_request)) {
        *source = MU_REVIEW_LOCAL;
        return NULL;
    }
#ifdef MU_WITH_STORE
    if (s->history) {
        mu_history_pending_t effect = {0};
        const char *error = mu_history_pending(s->history, &effect);
        if (!error) *source = effect.ref.session ? MU_REVIEW_HISTORY : MU_REVIEW_NONE;
        return error;
    }
#endif
    *source = MU_REVIEW_NONE;
    return NULL;
}
const char *mu_conversation_effects(mu_conversation_t *s, int *blocked)
{
    mu_review_source_t source;
    const char *error = pending(s, &source);
    if (!error) *blocked = source != MU_REVIEW_NONE;
    return error;
}
mu_review_source_t mu_conversation_blocked(const mu_conversation_t *s) { return s->blocked; }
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
/* One synchronous Host request can be awaiting settlement. Approval alone
 * is not dispatch: the second guard, cancellation or ATTEMPT can still fail. */
typedef struct {
    mu_conversation_t *session;
    const mu_host_config_t *client;
    size_t run, approved;
    const char *error;
} turn_t;

static void unresolved(turn_t *t)
{
    mu_conversation_t *s = t->session;
    mu_receipt_t *receipt = s->options.receipt;
    mu_changes_untracked(s->options.scope.changes);
#ifdef MU_WITH_STORE
    if (s->history) return; /* The journal already owns this attempt. */
#endif
    if (!receipt) s->local_pending = 1;
    else {
        receipt->uncertain = 1;
        receipt->local_run = t->run;
        receipt->local_request = t->approved;
    }
}
static mu_host_authorization_t authorize(void *context, const mu_request_t *request)
{
    turn_t *t = context;
    const mu_host_config_t *client = t->client;
    const mu_action_t *action = &request->data.action.action;
    int effect = !mu_local_is_reader(action->name);
    mu_host_authorization_t answer = MU_HOST_AUTH_DENY;
    if (mu_local_request(action->name, t->session->options.scope) == MU_LOCAL_UNAVAILABLE) return answer;
    if (effect) {
        t->error = pending(t->session, &t->session->blocked);
        if (t->error) return MU_HOST_AUTH_ERROR;
        if (t->session->blocked) return MU_HOST_AUTH_DENY;
    }
    if (client->authorize_request) answer = client->authorize_request(client->authorization_context, request);
    else if (client->authorize && client->authorize(client->authorization_context, action)) answer = MU_HOST_AUTH_ALLOW;
    if (effect && answer == MU_HOST_AUTH_ALLOW) t->approved = request->id;
    return answer;
}
static int observe(void *context, const mu_context_t *records)
{
    turn_t *t = context;
    size_t i;
    for (i = 0; i < records->count; ++i) {
        const mu_record_t *r = records->records + i;
        if (r->kind == MU_RECORD_USER && !t->run) t->run = r->run_id;
        if (r->kind == MU_RECORD_OBSERVATION && r->request_id == t->approved) {
            if (r->data.observation.status == MU_ACTION_ERROR) unresolved(t);
            t->approved = 0;
        }
    }
    return t->client->observe ? t->client->observe(t->client->observer_context, records) : 0;
}
static mu_conversation_result_t run_turn(mu_conversation_t *s, mu_turn_input_t input,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error)
{
    mu_task_t *task = NULL;
    mu_host_config_t host = *config;
    turn_t turn = {.session=s,.client=config,.run=input.review_run};
    int durable = 0;
    mu_context_result_t opened;
    mu_result_t rc;
    if (input.source == MU_INPUT_HANDOFF && mu_conversation_context(s).count) {
        *error = "Handoff requires a fresh session"; return MU_CONVERSATION_ERROR;
    }
#ifdef MU_WITH_STORE
    durable = s->history != NULL;
#endif
    if (s->options.scope.delegate) mu_agents_begin(s->options.scope.delegate, &host, durable);
    else if (s->options.receipt && s->options.receipt->budget.granted) {
        host.reserve_model = reserve_dispatch;
        host.budget_context = s;
    }
    /* Children retain the caller's original approval context. Never mask
     * the Host's rejection of two simultaneous authorization callbacks. */
    if (!host.authorize || !host.authorize_request) {
        host.authorize = NULL;
        host.authorize_request = authorize;
        host.authorization_context = &turn;
    }
    host.observe = observe;
    host.observer_context = &turn;
    opened = mu_task_open_turn(&s->options, input, &host, &task, error);
    if (opened != MU_CONTEXT_OK) {
        mu_agents_end(s->options.scope.delegate);
        return opened == MU_CONTEXT_CANCELLED ? MU_CONVERSATION_CANCELLED : MU_CONVERSATION_ERROR;
    }
    rc = mu_task_run_session(task, &s->host, result);
    if (rc == MU_OK && turn.approved && result->tool_executed && result->request_id == turn.approved)
        unresolved(&turn);
    mu_agents_end(s->options.scope.delegate);
    *error = turn.error;
    if (s->options.attempts && s->options.receipt) {
        mu_budget_t *b = &s->options.receipt->budget;
        size_t calls = s->options.attempts(s->options.meter);
        if (b->http > b->charged || calls < s->attempts || calls - s->attempts > b->charged - b->http) {
            *error = "Inconsistent model attempt count. Stop and inspect the task";
        } else {
            b->http += calls - s->attempts;
            s->attempts = calls;
        }
    }
    if (mu_task_close(task) != 0) {
        s->retained = task;
        *error = "Session task cleanup incomplete; owner retained";
    }
    if (rc != MU_OK) {
        *error = "Session Host API failed"; return MU_CONVERSATION_ERROR;
    }
    return MU_CONVERSATION_RESULT;
}

mu_conversation_result_t mu_conversation_run(mu_conversation_t *s, mu_turn_input_t input,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error)
{
    const mu_local_scope_t *scope;
    mu_conversation_result_t outcome;
    mu_receipt_t *receipt;
    const char *problem = NULL;
#ifdef MU_WITH_STORE
    size_t turns, live;
#endif
    *error = "Session stopped; use /new. No task was replayed";
    if (!mu_conversation_ready(s)) return MU_CONVERSATION_ERROR;
    s->blocked = MU_REVIEW_NONE;
    scope = &s->options.scope;
    receipt = s->options.receipt;
#ifdef MU_WITH_STORE
    turns = s->history ? mu_history_position(s->history).turns : 0;
    live = receipt ? receipt->live : 0;
#endif
    outcome = run_turn(s, input, config, result, error);
    s->failed = outcome != MU_CONVERSATION_RESULT || *error != NULL;

    /* The task can already have live processes when a follow-up fails to
     * load its context. Settle them before publishing the final receipt. */
    if (mu_conversation_ready(s) && mu_task_resources_record(scope->mcp, scope->jobs, receipt)) {
        s->failed = 1;
        problem = "Cannot collect process status";
    }
    if (!mu_conversation_ready(s) && mu_task_resources_stop(scope->mcp, scope->jobs, receipt))
        problem = "Cannot confirm process cleanup or status; inspect task resources";
#ifdef MU_WITH_STORE
    if (s->history) {
        const char *diagnostic = outcome == MU_CONVERSATION_RESULT ? mu_history_finish(s->history, result) : NULL;
        /* Without a new USER there is no turn writer. Update the previous
         * task at its checked revision, never invent a turn or a finish. */
        if (!diagnostic && !problem && turns && receipt && live != receipt->live &&
            mu_history_position(s->history).turns == turns)
            diagnostic = mu_history_save(s->history);
        if (diagnostic) {
            /* Finalization can itself freeze an otherwise successful Run.
             * Stop locally, but never retry a failed journal write. */
            if (mu_conversation_ready(s) && mu_task_resources_stop(scope->mcp, scope->jobs, receipt))
                problem = "History write failed and process cleanup is unconfirmed";
            if (!problem) problem = diagnostic;
        }
    }
#endif
    if (problem) {
        s->failed = 1;
        *error = problem;
        if (outcome != MU_CONVERSATION_RESULT) return MU_CONVERSATION_ERROR;
    }
    return outcome;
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
#ifdef MU_WITH_STORE
    int was_ready = mu_conversation_ready(s);
    size_t live = s && s->options.receipt ? s->options.receipt->live : 0;
#endif
    if (s == NULL) return 0;
    s->failed = 1;
    if (s->owned.mcp || mu_jobs_background(s->owned.jobs)) {
        mu_receipt_t *receipt = s->options.receipt;
        if (mu_task_resources_stop(s->owned.mcp, s->owned.jobs, NULL) ||
            mu_task_resources_record(s->options.scope.mcp, s->options.scope.jobs, receipt)) return 1;
#ifdef MU_WITH_STORE
        /* Closing a healthy session may be the first stop of its own jobs.
         * Do not synthesize a turn or retry a failed journal operation. */
        if (was_ready && receipt && live != receipt->live && s->history &&
            mu_history_position(s->history).turns && mu_history_save(s->history)) return 1;
#endif
    }
    if (mu_task_close(s->retained) != 0) return 1;
    s->retained = NULL;
    if (mu_host_session_close(&s->host) != 0 || mu_agents_close(s->children)) return 1;
    s->children = NULL;
    if (mu_task_resources_close(&s->owned)) return 1;
#ifdef MU_WITH_STORE
    if (s->history) mu_history_track(s->history, NULL);
#endif
    mu_task_storage_close(&s->storage);
    free(s);
    return 0;
}
