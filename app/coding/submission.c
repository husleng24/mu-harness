#include "submission.h"
#include "task_resources.h"
#include "decision_local.h"
#include "mcp/mcp.h"
#include "workspace/changes.h"
#include <stdlib.h>
#include <string.h>
#ifdef MU_WITH_STORE
#include "mu_knowledge.h"
#include "shared/json.h"
#include "store/receipt.h"
#include <time.h>
#endif

struct mu_submission {
    mu_run_options_t selection;
    mu_submission_policy_t policy;
    mu_session_config_t config;
    mu_local_decision_t decision;
    mu_task_t *task;
    mu_repository_t *repository;
    mu_receipt_t receipt;
    mu_model_adapter_t summary;
    mu_submission_result_t result;
    char *report, *preview;
    int prepared, sealed;
#ifdef MU_WITH_STORE
    mu_store_t *store;
    mu_host_journal_t journal;
#endif
};

#ifdef MU_WITH_STORE
/* Only explicitly selected public data may enter the new USER. A note or
 * handoff never restores a live process, model configuration or authority. */
typedef struct {
    yyjson_mut_doc *doc;
    yyjson_mut_val *items;
    size_t used;
    int oversized;
} handoff_t;

static int append_item(void *context, const char *json)
{
    handoff_t *h = context;
    size_t n = strlen(json);
    mu_json_t item = {0};
    yyjson_mut_val *copy;
    if (n >= MU_CONTEXT_ATTACHMENT_CAP - h->used) {
        h->oversized = 1;
        return 1;
    }
    if (!mu_json_read(&item, json, n, MU_CONTEXT_ATTACHMENT_CAP)) { mu_json_close(&item); return 1; }
    copy = yyjson_val_mut_copy(h->doc, yyjson_doc_get_root(item.doc));
    mu_json_close(&item);
    if (!copy || !yyjson_mut_arr_append(h->items, copy)) return 1;
    h->used += n + 1;
    return 0;
}

static const char store_error[] = "Store or handoff refused. Check scope, private directory, lock, latest run and capacity. No inference sent.";

static const char *attach(mu_store_t *store, const mu_run_options_t *o, mu_task_context_t *task)
{
    mu_json_t initial = {0};
    handoff_t h = {0};
    char *encoded;
    size_t size;
    const char *error = store_error;
    if (!mu_json_read(&initial, task->input.data, task->input.size, task->input.size)) goto done;
    h.doc = yyjson_doc_mut_copy(initial.doc, NULL);
    if (!h.doc || !(h.items = yyjson_mut_arr(h.doc)) ||
        !yyjson_mut_obj_add_val(h.doc, yyjson_mut_doc_get_root(h.doc), o->recall ? "knowledge" : "handoff", h.items)) goto done;
    if (o->recall) {
        time_t now = time(NULL);
        if (now < 0 || (uintmax_t)now > SIZE_MAX ||
            mu_knowledge_recall(store, o->key, o->version, (size_t)now, append_item, &h) != MU_KNOWLEDGE_OK) goto done;
    } else if (mu_store_visit(store, MU_STORE_HANDOFF, o->parent, 0, append_item, &h)) goto done;
    encoded = yyjson_mut_write(h.doc, 0, &size);
    if (!encoded) goto done;
    free((void *)task->input.data);
    task->input = (mu_bytes_t){(unsigned char *)encoded, size};
    error = NULL;
done:
    if (h.doc) yyjson_mut_doc_free(h.doc);
    mu_json_close(&initial);
    return h.oversized ? "Handoff exceeds 98304 bytes. Stop and inspect the saved Run. No inference sent." : error;
}

static mu_store_effect_t native_effect(mu_bytes_t name)
{
    return mu_local_observed(name) == MU_LOCAL_EDIT ? MU_STORE_EDIT : MU_STORE_EFFECT;
}

static mu_store_effect_t supervised_effect(mu_bytes_t name)
{
    return mu_local_observed(name) == MU_LOCAL_PROCESS ? MU_STORE_CHECK : native_effect(name);
}

static const char *load_history(mu_submission_t *s, mu_task_context_t *context)
{
    const mu_run_options_t *o = &s->selection;
    mu_receipt_t *r = &s->receipt;
    if (o->recall) {
        if (mu_store_open_checked(o->recall, o->task.workspace, &context->workspace_id, 0, &s->store) ||
            attach(s->store, o, context))
            return "Required knowledge unavailable. Check scope, lock, key, version and expiry. No inference sent.";
    } else if (o->directory) {
        mu_changes_bind(mu_task_changes(s->task), r, o->task.snapshots);
        int failed = o->task.runtime ?
            mu_store_create_disposable(o->directory, o->task.workspace, &context->workspace_id, &s->store) :
            mu_store_open_checked(o->directory, o->task.workspace, &context->workspace_id, !o->parent, &s->store);
        if (failed) return store_error;
        if (o->parent) {
            const char *error = attach(s->store, o, context);
            if (error) return error;
        }
        if (mu_store_fund(s->store, o->parent, o->task.requests, r)) return store_error;
        if (r->planning && !o->task.plan)
            return "Read-only plan. Continue with --plan or start a separate task. No inference sent.";
        if (o->task.plan) {
            if (r->planning == SIZE_MAX) return "Plan revision exhausted";
            ++r->planning;
        }
        if (o->parent) mu_changes_resume(mu_task_changes(s->task), r);
        if (s->result.scope.mcp) {
            s->result.pending_unknown = mu_store_pending(s->store, &s->result.pending);
            if (s->result.pending_unknown || s->result.pending.run) return "Cannot start a service with unresolved effects";
        }
    }
    return NULL;
}
#endif

static int stopped(const mu_submission_t *s)
{
    return s->policy.cancel.requested && s->policy.cancel.requested(s->policy.cancel.context);
}

mu_run_options_t mu_run_options_defaults(void)
{
    mu_run_options_t o = {.task=mu_task_options_defaults(), .mode="decision",
        .memory={.mode=MU_MEMORY_DECISION, .keep_groups=2}};
    return o;
}

const char *mu_submission_instructions(const mu_run_options_t *o)
{
    return o->task.plan ? mu_task_plan_policy() : mu_task_policy(&o->memory);
}

int mu_run_scope_compatible(const mu_run_options_t *o)
{
    const mu_task_options_t *t = &o->task;
    if ((o->parent || t->snapshots || t->check_fd) && !o->directory) return 0;
    if (o->recall && (!o->key || !o->version || o->directory || t->scope.write || t->scope.exec)) return 0;
    if (t->candidate.output && (o->directory || o->recall)) return 0;
    if ((o->repository || t->runtime) && (o->recall || o->parent)) return 0;
    if (o->repository)
        return !t->runtime && !t->workspace && !t->workspace_id &&
            mu_task_repository_compatible(t, o->repository->full_build);
    return mu_task_candidate_scope(t);
}

static const char *configure(mu_submission_t *s)
{
    mu_run_options_t *o = &s->selection;
    mu_task_options_t *t = &o->task;
    mu_session_config_t *c = &s->config;
    if (!t->text || !*t->text || !t->requests || !t->steps || !t->allow_read ||
        t->scope.evidence || t->scope.jobs || t->scope.mcp || t->scope.delegate || t->scope.changes ||
        t->scope.receipt || t->receipt || !mu_run_scope_compatible(o) || !mu_memory_options_valid(&o->memory))
        return "Invalid coding submission";
#ifndef MU_WITH_STORE
    if (o->directory || o->recall) return "History unavailable in this build";
#endif
    if (t->plan) mu_task_restrict_plan(t);
    if ((t->parallel && (!s->policy.child || !s->policy.review_child)) ||
        ((t->jobs || t->mcp_config) && !t->scope.exec) || (o->check_feedback && (!o->actual || !t->scope.write)) ||
        (!o->actual != !o->reference)) return "Incompatible task requirements";
    t->capture = t->capture || o->diff || o->track || o->actual || t->snapshots;
    t->receipt = &s->receipt;
    s->result.receipt = &s->receipt;
    c->host = mu_task_host_config(t->steps);
    c->host.cancel = s->policy.cancel;
    c->host.authorize_request = s->policy.authorize;
    c->host.authorization_context = s->policy.context;
    c->policy = mu_summary_policy(&o->memory);
    c->model_requests = t->requests;
    if (o->memory.mode == MU_MEMORY_DECISION || o->memory.mode == MU_MEMORY_CHECKPOINT) {
        if (mu_local_decision_init(&s->decision, t->text) != MU_OK) return "Cannot bind decision memory to this task.";
        mu_task_decision_config(c, &s->decision.memory);
    } else if (o->memory.mode == MU_MEMORY_SUMMARY || o->memory.mode == MU_MEMORY_ADAPTIVE) {
        /* Application byte limits, independent of the dispatch allowance. */
        s->result.summary_instructions = mu_session_summary_instructions();
        c->summary_bytes = 8192u;
        c->summary_input_bytes = 131072u;
        c->json_workspace_bytes = 8u * 1024u * 1024u;
    }
    s->result.summary_limit = c->summary_bytes;
    return NULL;
}

const char *mu_submission_open(const mu_run_options_t *options, const mu_submission_policy_t *policy,
                               mu_submission_t **owner)
{
    mu_submission_t *s = *owner = calloc(1, sizeof(*s));
    mu_run_options_t *o;
    mu_task_context_t *context;
    mu_local_scope_t *scope;
    const char *error;
    mu_context_result_t opened;
    if (!s) return "Cannot allocate coding submission";
    s->selection = *options;
    s->policy = *policy;
    o = &s->selection;
    error = configure(s);
    if (error) return error;
    if (o->repository) {
        mu_task_options_t *t = &o->task;
        t->require_runtime = 1;
        if (stopped(s)) {
            s->result.cancelled = 1;
            return "Submission cancelled before repository preparation";
        }
        error = mu_repository_open(o->repository, &s->policy.cancel, &s->repository);
        if (error) {
            s->result.cancelled = stopped(s);
            return error;
        }
        t->runtime = mu_repository_candidate(s->repository, &t->workspace, &t->workspace_id);
        if (!t->runtime) return "Cannot bind repository candidate";
    }
    if (o->task.runtime && o->directory && !mu_runtime_external(o->task.runtime, o->directory))
        return "Repository journal must be outside the lease and toolchain";
    opened = mu_task_open_bound(&o->task, &s->config.host, o->task.plan ? NULL : s->config.decision,
                                &s->task, &error);
    if (opened != MU_CONTEXT_OK) {
        s->result.cancelled = opened == MU_CONTEXT_CANCELLED;
        return error ? error : "Task context unavailable";
    }
    context = mu_task_context(s->task);
    if (policy->loaded && !policy->loaded(policy->context, context->rules_present, context->rules_bytes,
                                          mu_task_warnings(s->task))) return "Cannot display workspace metadata";
    scope = &s->result.scope;
    *scope = o->task.scope;
    if (!o->task.plan && s->config.decision) scope->evidence = &s->decision.evidence;
    scope->jobs = mu_task_jobs(s->task);
    scope->mcp = mu_task_mcp(s->task);
    scope->changes = mu_task_changes(s->task);
    if (mu_task_candidate(s->task)) s->result.isolated_output = mu_candidate_output(mu_task_candidate(s->task));
#ifdef MU_WITH_STORE
    error = load_history(s, context);
    if (error) return error;
#endif
    if (!o->directory) s->receipt.budget.granted = o->task.requests;
    if (o->task.parallel) {
        o->task.scope.changes = scope->changes;
        scope->delegate = mu_agents_open(&o->task, &context->workspace_id, policy->child, policy->review_child, &error);
        if (!scope->delegate || mu_task_attach_agents(s->task, scope->delegate)) return "Cannot bind child tasks. No inference sent.";
    }
    if (o->track || o->actual) {
        error = mu_task_require(s->task, o->track, o->actual, o->reference, o->check_feedback);
        if (error) return error;
    }
    if (scope->changes && !(s->report = malloc(MU_CONTEXT_ATTACHMENT_CAP))) return "Cannot allocate change report";
    if (o->task.candidate.destination && !(s->preview = malloc(MU_CONTEXT_ATTACHMENT_CAP))) return "Cannot allocate delivery preview";
    s->prepared = 1;
    return NULL;
}

const mu_submission_result_t *mu_submission_result(const mu_submission_t *s) { return s->sealed ? NULL : &s->result; }

int mu_submission_can_review(const mu_submission_t *s, int unsent, long rejection)
{
    const mu_submission_result_t *r = mu_submission_result(s);
    const mu_host_result_t *run;
    const mu_record_t *last;
    if (unsent ? rejection != 0 : rejection != 500) return 0;
    if (!r || !r->run || s->selection.parent || r->incomplete || r->cancelled || r->archive_error ||
        r->pending_unknown || r->pending.run || r->receipt->live || r->receipt->budget.held) return 0;
    if (!r->dispatched || r->api != MU_OK || !r->session.has_main || r->session.error != MU_SESSION_OK) return 0;
    run = &r->session.main;
    if (run->kind != MU_HOST_KERNEL_FINISH || !run->has_finish || run->finish != MU_MODEL_FAILURE ||
        run->pending.count || !run->context.count) return 0;
    last = &run->context.records[run->context.count - 1];
    return last->request_id == run->request_id && last->kind == MU_RECORD_DECISION &&
        last->data.decision.kind == MU_DECISION_FAILURE;
}

static const char *begin(mu_submission_t *s)
{
    mu_submission_result_t *r = &s->result;
    const mu_submission_policy_t *p = &s->policy;
    if (stopped(s)) return "Submission cancelled before dispatch";
    if (r->scope.mcp) {
        if (!p->launch || p->launch(p->context, mu_mcp_command(r->scope.mcp)) != MU_HOST_AUTH_ALLOW)
            return "MCP launch not confirmed. No inference sent.";
        s->receipt.live = 1;
        strcpy(s->receipt.resources, "MCP startup pending\n");
    }
    if (stopped(s)) return "Submission cancelled before dispatch";
#ifdef MU_WITH_STORE
    if (s->selection.directory) {
        const mu_task_options_t *options = &s->selection.task;
        if (mu_store_start_task(s->store, s->selection.parent, s->selection.task.text,
                                mu_local_is_reader, options->runtime ? NULL :
                                options->check_fd ? supervised_effect : native_effect,
                                &s->journal, &r->run)) return store_error;
        r->journal = s->config.host.journal = &s->journal;
    }
#endif
    if (r->scope.mcp) {
        char info[8192];
        const char *error = mu_task_start_service(s->task);
        if (!error && p->discovered) {
            error = mu_mcp_show(r->scope.mcp, 0, info, sizeof(info));
            if (!error && !p->discovered(p->context, info)) error = "Cannot display MCP discovery";
        }
        if (error && mu_task_resources_stop(r->scope.mcp, r->scope.jobs, &s->receipt))
            r->settlement = "Check MCP cleanup and task receipt.";
#ifdef MU_WITH_STORE
        if (r->run && mu_store_checkpoint(s->store)) return "Check MCP cleanup and task receipt.";
#endif
        if (error) return error;
    }
    return NULL;
}

static void account(mu_submission_t *s, const mu_agent_model_t *model, const mu_agent_model_t *summary, size_t previous)
{
    mu_submission_result_t *r = &s->result;
    mu_budget_t *b = &s->receipt.budget;
    size_t main = model->attempts ? model->attempts(model->owner) : 0;
    size_t aux = summary && summary->attempts ? summary->attempts(summary->owner) : 0;
    if (!r->run && !r->scope.delegate) b->charged = r->session.main_dispatches + r->session.summary_dispatches;
    if (b->http < previous || b->http > b->charged || main > r->session.main_dispatches ||
        aux > r->session.summary_dispatches || main > b->charged - b->http || aux > b->charged - b->http - main) {
        r->incomplete = 1;
        r->check_error = "Inconsistent model attempt count. Stop and inspect the task";
        return;
    }
    r->child_http = b->http - previous;
    b->http += main + aux;
    r->http = b->http - previous;
}

static void inspect(mu_submission_t *s)
{
    mu_submission_result_t *r = &s->result;
    const mu_host_result_t *run = &r->session.main;
    r->children = mu_agents_report(r->scope.delegate);
    r->settlement = mu_task_settlement(s->task);
    if (r->settlement) r->incomplete = 1;
    if (s->report && !r->settlement) {
        int complete = 0;
        if (stopped(s)) r->cancelled = 1;
        else {
            r->check_error = mu_task_inspect(s->task, s->selection.diff, s->report, MU_CONTEXT_ATTACHMENT_CAP, &complete);
            if (!r->check_error) {
                r->report = s->report;
                r->comparison = mu_changes_evidence(r->scope.changes, s->selection.actual, s->selection.reference);
            }
            if (!complete) r->incomplete = 1;
        }
    }
    if (s->selection.task.plan && run->has_finish && run->finish == MU_COMPLETED) {
        mu_plan_t plan = {.revision=1};
        if (mu_plan_capture(&plan, &run->context)) {
            r->check_error = "Read-only plan did not match the required format. No execution started.";
            r->incomplete = 1;
        }
        mu_plan_clear(&plan);
    }
}

const char *mu_submission_run(mu_submission_t *s, const mu_agent_model_t *model, const mu_agent_model_t *summary)
{
    mu_submission_result_t *r = &s->result;
    const mu_host_result_t *run = &r->session.main;
    mu_candidate_t *candidate;
    size_t previous;
    const char *error;
    if (!s->prepared) return "No prepared submission";
    s->prepared = 0;
    if (!model || (summary != NULL) != (r->summary_instructions != NULL)) return "Invalid model selection";
    if (summary) s->summary = summary->adapter;
    error = begin(s);
    if (error) { r->cancelled = stopped(s); return error; }
    previous = s->receipt.budget.http;
    r->dispatched = 1;
    r->api = mu_task_run(s->task, &s->config, &model->adapter, summary ? &s->summary : NULL, &r->session);
    inspect(s);
    account(s, model, summary, previous);
#ifdef MU_WITH_STORE
    if (r->run) {
        r->archive_error = r->api != MU_OK || mu_store_finish(s->store, &r->session);
        r->pending_unknown = r->api != MU_OK || mu_store_pending(s->store, &r->pending);
    }
#endif
    if (r->api != MU_OK || !r->session.has_main || run->kind != MU_HOST_KERNEL_FINISH || !run->has_finish) return NULL;
    if (run->finish == MU_CANCELLED) r->cancelled = 1;
    if (run->finish != MU_COMPLETED || r->session.error != MU_SESSION_OK || r->archive_error ||
        r->pending_unknown || (s->selection.task.runtime && r->pending.run) || r->incomplete || r->cancelled) return NULL;
    candidate = mu_task_candidate(s->task);
    if (candidate) {
        if (stopped(s)) { r->cancelled = 1; return NULL; }
        r->check_error = s->preview ? mu_candidate_review(candidate, &s->policy.cancel, s->preview, MU_CONTEXT_ATTACHMENT_CAP) :
            mu_candidate_check(candidate, &s->policy.cancel);
        if (stopped(s)) r->cancelled = 1;
        if (r->check_error || r->cancelled) return NULL;
        r->preview = s->preview;
    }
    r->ready = 1;
    return NULL;
}

const char *mu_submission_accept(mu_submission_t *s, char *receipt, size_t capacity)
{
    if (!s->result.preview) return "No pending delivery preview";
    s->result.preview = NULL;
    return mu_candidate_accept(mu_task_candidate(s->task), &s->policy.cancel, receipt, capacity);
}

/* The Task borrows the candidate through close. End that borrow and
 * finish the private journal before sealing the version for a verifier. */
static const char *release_task(mu_submission_t *s)
{
    s->prepared = 0;
    s->result.preview = NULL;
    if (s->result.session.unclosed_summary && s->summary.close(s->result.session.unclosed_summary))
        return "Summary cleanup remains incomplete";
    s->result.session.unclosed_summary = NULL;
    if (mu_task_close(s->task)) return "Task cleanup remains incomplete";
    s->task = NULL;
    if (mu_agents_close(s->result.scope.delegate)) return "Child cleanup incomplete";
    s->result.scope.delegate = NULL;
#ifdef MU_WITH_STORE
    if (s->store) {
        int failed = mu_store_close(s->store);
        s->store = NULL;
        if (failed) return "Store cleanup failed; verify persisted state.";
    }
#endif
    return NULL;
}

static void dispose(mu_submission_t **owner)
{
    mu_submission_t *s = *owner;
    free(s->preview);
    free(s->report);
    free(s);
    *owner = NULL;
}

const char *mu_submission_review_repository(mu_submission_t **owner, const char *const *argv,
    const char *expected, mu_execution_t *facts, const char **patch, mu_repository_t **review)
{
    mu_submission_t *s = *owner;
    const char *error;
    *review = NULL;
    *patch = NULL;
    *facts = (mu_execution_t){.code = -1, .error = "not_executed"};
    if (!s || s->sealed) return "No submission available for review";
    s->sealed = 1;
    s->prepared = 0;
    s->result.preview = NULL;
    if (!s->repository || !s->result.ready || !argv || !argv[0] || !expected)
        return "Require a ready repository submission and independent check";
    error = release_task(s);
    if (error) return error;
    if (stopped(s)) return "Repository review cancelled";
    error = mu_repository_review(s->repository, argv, expected, &s->policy.cancel, facts, patch);
    if (error) return error;
    *review = s->repository;
    dispose(owner);
    return NULL;
}

const char *mu_submission_close(mu_submission_t **owner)
{
    mu_submission_t *s = *owner;
    const char *error;
    if (!s) return NULL;
    s->sealed = 1;
    error = release_task(s);
    if (s->task || s->result.scope.delegate || s->result.session.unclosed_summary) return error;
    if (mu_repository_close(s->repository)) return error ? error : "Repository cleanup incomplete";
    dispose(owner);
    return error;
}
