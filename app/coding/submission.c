#include "submission.h"
#include "task_resources.h"
#include "decision_local.h"
#include "mcp/mcp.h"
#include "workspace/changes.h"
#include <stdlib.h>
#include <string.h>
#ifdef MU_WITH_STORE
#include "shared/json.h"
#include "mu_knowledge.h"
#include "store/receipt.h"
#include "actions/versions.h"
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
    size_t volatile_approval, steps_left;
    mu_receipt_effect_t volatile_operation;
#ifdef MU_WITH_STORE
    mu_store_t *store;
    mu_host_journal_t journal;
#endif
};

static mu_receipt_effect_t native_effect(mu_bytes_t name)
{
    return mu_local_observed(name) == MU_LOCAL_EDIT ? MU_RECEIPT_EDIT : MU_RECEIPT_EFFECT;
}

static mu_receipt_effect_t native_flash_effect(mu_bytes_t name)
{
    return mu_local_observed(name) == MU_LOCAL_PROCESS ? MU_RECEIPT_PROCESS : native_effect(name);
}

#ifdef MU_WITH_STORE
/* Only explicitly selected public data may enter the new USER. A note or
 * handoff never restores a live process, model configuration or authority. */
typedef struct {
    yyjson_mut_doc *doc;
    yyjson_mut_val *items;
    size_t used;
    int oversized, compact;
} handoff_t;

static int append_item(void *context, const char *json)
{
    handoff_t *h = context;
    size_t n = strlen(json);
    mu_json_t item = {0};
    yyjson_mut_val *copy;
    /* A single public JSON field can expand sixfold when quoted in the
     * record envelope. Isolated recovery may retain a reference instead. */
    const size_t staging = h->compact ? 6u * MU_STORE_TEXT_LIMIT + 4096u : MU_CONTEXT_ATTACHMENT_CAP;
    if (n >= staging || n >= SIZE_MAX - h->used || (!h->compact && n >= staging - h->used)) {
        h->oversized = 1;
        return 1;
    }
    if (!mu_json_read(&item, json, n, staging)) { mu_json_close(&item); return 1; }
    copy = yyjson_val_mut_copy(h->doc, yyjson_doc_get_root(item.doc));
    mu_json_close(&item);
    if (!copy || !yyjson_mut_arr_append(h->items, copy)) return 1;
    h->used += n + 1;
    return 0;
}

/* Drop complete optional bodies only, retaining the record identity,
 * published status, and full original in the task journal. No user goal,
 * pending attempt or version evidence can be removed to force a fit. */
static int fit_recovery(handoff_t *h)
{
    size_t i, count;
    yyjson_mut_val *item;
    if (h->used <= MU_CONTEXT_ATTACHMENT_CAP) return 1;
    yyjson_mut_arr_foreach(h->items, i, count, item) {
        yyjson_mut_val *body = yyjson_mut_obj_get(item, "body");
        size_t bytes = yyjson_mut_get_len(body);
        const char *kind = yyjson_mut_get_str(yyjson_mut_obj_get(item, "kind"));
        if (bytes < 256 || !kind || !yyjson_mut_is_str(body)) continue;
        if (!strcmp(kind, "observation") && yyjson_mut_equals_str(yyjson_mut_obj_get(item, "status"), "error")) {
            mu_json_t reply = {0};
            const char *error;
            int ok = 1;
            if (mu_json_read(&reply, yyjson_mut_get_str(body), bytes, bytes) &&
                (error = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(reply.doc), "error"))) &&
                strlen(error) < 128)
                ok = yyjson_mut_obj_add_strcpy(h->doc, item, "error", error);
            mu_json_close(&reply);
            if (!ok) return 0;
        }
        if (!yyjson_mut_obj_remove_key(item, "body") ||
            !yyjson_mut_obj_add_uint(h->doc, item, "omitted_body_bytes", bytes)) return 0;
    }
    {
        char *encoded = yyjson_mut_val_write(h->items, 0, &count);
        if (!encoded) return 0;
        free(encoded);
        if (count > MU_CONTEXT_ATTACHMENT_CAP) { h->oversized = 1; return 0; }
    }
    return 1;
}

static const char store_error[] = "Store or handoff refused. Check scope, private directory, lock, latest run and capacity. No inference sent.";

static const char *attach(mu_store_t *store, const mu_run_options_t *o, mu_task_context_t *task,
                          const mu_cancel_t *cancel)
{
    mu_json_t initial = {0};
    handoff_t h = {.compact=o->repository != NULL};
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
    if (o->memory.mode == MU_MEMORY_NATIVE && o->parent) {
        mu_versions_result_t review = mu_versions_review(o->task.workspace, &task->workspace_id, cancel,
                                                         mu_store_changes, store, append_item, &h);
        if (review == MU_VERSIONS_PATH_LIMIT)
            error = "Cannot resume. Published file replacements exceed the distinct path limit across runs. "
                    "Run 'mu memory inspect DIR' on the saved journal and review workspace changes "
                    "before starting a new task. No inference sent.";
        if (review != MU_VERSIONS_OK) goto done;
    }
    if (h.compact && !fit_recovery(&h)) goto done;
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

static mu_receipt_effect_t supervised_effect(mu_bytes_t name)
{
    return mu_local_observed(name) == MU_LOCAL_PROCESS ? MU_RECEIPT_CHECK : native_effect(name);
}

static const char *load_history(mu_submission_t *s, mu_task_context_t *context)
{
    const mu_run_options_t *o = &s->selection;
    mu_receipt_t *r = &s->receipt;
    if (o->recall) {
        if (mu_store_open_checked(o->recall, o->task.workspace, &context->workspace_id, 0, &s->store) ||
            attach(s->store, o, context, &s->policy.cancel))
            return "Required knowledge unavailable. Check scope, lock, key, version and expiry. No inference sent.";
    } else if (o->directory) {
        mu_changes_bind(mu_task_changes(s->task), r, o->task.snapshots);
        int failed = o->task.runtime ?
            mu_store_create_disposable(o->directory, o->task.workspace, &context->workspace_id, &s->store) :
            mu_store_open_checked(o->directory, o->task.workspace, &context->workspace_id, !o->parent, &s->store);
        if (failed) return store_error;
        if (o->parent) {
            const char *error = attach(s->store, o, context, &s->policy.cancel);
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
    mu_run_options_t o = {.task=mu_task_options_defaults(),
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
    int native = o->memory.mode == MU_MEMORY_NATIVE;
    /* Only an autonomous deployment supplies the execution guarantees
     * described in the Native repository context. */
    if (native && (t->runtime || (o->repository && !o->repository->autonomous))) return 0;
    if (o->input_selection && (!native || !o->directory || !o->repository))
        return 0;
    if ((o->parent || t->snapshots || t->check_fd) && !o->directory) return 0;
    if (native && (t->plan || t->parallel || t->candidate.output || o->recall || t->check_fd)) return 0;
    if (o->recall && (!o->key || !o->version || o->directory || t->scope.write || t->scope.exec)) return 0;
    if (t->candidate.output && (o->directory || o->recall)) return 0;
    if ((o->repository || t->runtime) && (o->recall || o->parent)) return 0;
    if (o->repository)
        return !t->runtime && !t->workspace && !t->workspace_id &&
            mu_task_repository_compatible(t, o->repository->full_build);
    return mu_task_candidate_scope(t);
}

/* Without a durable journal only this Run can be protected. Approval
 * identifies the request, not whether it ran. Observe local publication
 * before admitting a subsequent effect, including in the same batch. */
static mu_host_authorization_t authorize_volatile(void *context, const mu_request_t *request)
{
    mu_submission_t *s = context;
    mu_bytes_t name = request->data.action.action.name;
    int effect = !mu_local_is_reader(name);
    mu_host_authorization_t answer;
    if (!s->policy.authorize || (effect && s->receipt.uncertain)) return MU_HOST_AUTH_DENY;
    answer = s->policy.authorize(s->policy.context, request);
    if (answer == MU_HOST_AUTH_ALLOW && effect) {
        s->volatile_approval = request->id;
        s->volatile_operation = native_flash_effect(name);
        mu_receipt_prepare(&s->receipt, request->id, s->volatile_operation);
    }
    return answer;
}

static int observe_volatile(void *context, const mu_context_t *batch)
{
    mu_submission_t *s = context;
    mu_receipt_t *r = &s->receipt;
    const mu_record_t *record = batch->records;
    size_t id = s->volatile_approval;
    if (!id || record->kind != MU_RECORD_OBSERVATION || record->request_id != id) return 0;
    s->volatile_approval = 0;
    if (record->data.observation.status == MU_ACTION_ERROR ?
        !mu_receipt_failure(r, id, s->volatile_operation, s->selection.task.runtime != NULL) :
        mu_receipt_claims(r)) {
        r->uncertain = 1;
        r->local_run = record->run_id;
        r->local_request = id;
    }
    mu_receipt_reset_attempt(r);
    return 0;
}

/* At a settled model failure every retrieved step has published one
 * decision or observation. Proposals are not steps. Count before archival;
 * request IDs are correlation keys, not a remaining allowance. */
static int observe_repository(void *context, const mu_context_t *batch)
{
    mu_submission_t *s = context;
    size_t i;
    for (i = 0; i < batch->count; ++i) {
        const mu_record_t *r = batch->records + i;
        if (r->kind == MU_RECORD_DECISION || r->kind == MU_RECORD_OBSERVATION) {
            if (!s->steps_left) return 1;
            --s->steps_left;
        }
    }
    return s->policy.observe ? s->policy.observe(s->policy.context, batch, s->steps_left) : 0;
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
    s->receipt.native = o->memory.mode == MU_MEMORY_NATIVE;
    t->receipt = &s->receipt;
    s->result.receipt = &s->receipt;
    c->host = mu_task_host_config(t->steps);
    c->host.cancel = s->policy.cancel;
    c->host.authorize_request = s->policy.authorize;
    c->host.authorization_context = s->policy.context;
    if (s->receipt.native && !o->directory) {
        c->host.authorize_request = authorize_volatile;
        c->host.authorization_context = s;
        c->host.observe = observe_volatile;
        c->host.observer_context = s;
    }
    if (o->directory && s->receipt.native && o->repository && o->repository->autonomous) {
        s->steps_left = t->steps;
        c->host.observe = observe_repository;
        c->host.observer_context = s;
        c->host.reserve_model = s->policy.reserve_model;
        c->host.budget_context = s->policy.context;
    } else if (s->policy.observe || s->policy.reserve_model)
        return "Observation and dispatch callbacks require an isolated Native journal";
    c->policy = mu_summary_policy(&o->memory);
    c->model_requests = t->requests;
    if (o->memory.mode == MU_MEMORY_CAPACITY || s->receipt.native) {
        if (!s->policy.measure) return "Selected memory requires a model with request measurement.";
        c->measure = s->policy.measure;
    }
    if (o->memory.mode == MU_MEMORY_DECISION || o->memory.mode == MU_MEMORY_CHECKPOINT ||
        o->memory.mode == MU_MEMORY_CAPACITY || s->receipt.native) {
        if (mu_local_decision_init(&s->decision, t->text) != MU_OK) return "Cannot bind decision memory to this task.";
        mu_task_decision_config(c, &s->decision.memory);
        if (s->receipt.native) c->summary_input_bytes = MU_TASK_HISTORY_MAX;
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

static const char *prepare_task(mu_submission_t *s);

const char *mu_submission_open(const mu_run_options_t *options, const mu_submission_policy_t *policy,
                               mu_submission_t **owner)
{
    mu_submission_t *s = *owner = calloc(1, sizeof(*s));
    mu_run_options_t *o;
    const char *error;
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
    return prepare_task(s);
}

static const char *prepare_task(mu_submission_t *s)
{
    mu_run_options_t *o = &s->selection;
    const mu_submission_policy_t *policy = &s->policy;
    mu_task_context_t *context;
    mu_local_scope_t *scope;
    const char *error = NULL;
    mu_context_result_t opened;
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
    error = s->store ? attach(s->store, o, context, &policy->cancel) : load_history(s, context);
    if (error) return error;
    /* Keep the original selection across Runs. The goal, rules and any
     * handoff take priority within the journal's single USER payload. */
    if (o->input_selection) {
        const char *selection = o->input_selection;
        const size_t capacity = MU_STORE_TEXT_LIMIT - (sizeof(",\"input_selection\":") - 1);
        size_t room = context->input.size < capacity ? capacity - context->input.size : 0;
        size_t size = strlen(selection);
        if (size > MU_CONTEXT_ATTACHMENT_CAP || size > room)
            selection = "{\"unavailable\":\"Initial selection exceeds the attachment capacity\"}";
        if (strlen(selection) > room || !mu_task_context_add(context, "input_selection", selection))
            return "Cannot attach input selection";
    }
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

static const mu_record_t *failed_decision(const mu_host_result_t *run)
{
    const mu_record_t *last;
    if (run->kind != MU_HOST_KERNEL_FINISH || !run->has_finish || run->finish != MU_MODEL_FAILURE ||
        run->pending.count || !run->context.count) return NULL;
    last = &run->context.records[run->context.count - 1];
    return last->request_id == run->request_id && last->kind == MU_RECORD_DECISION &&
        last->data.decision.kind == MU_DECISION_FAILURE ? last : NULL;
}

int mu_submission_can_review(const mu_submission_t *s, int unsent, long rejection)
{
    const mu_submission_result_t *r = mu_submission_result(s);
    if (unsent ? rejection != 0 : rejection != 500) return 0;
    if (!r || !r->run || s->selection.parent || r->incomplete || r->cancelled || r->archive_error ||
        r->pending_unknown || r->pending.run || r->receipt->live || r->receipt->budget.held) return 0;
    if (!r->dispatched || r->api != MU_OK || !r->session.has_main || r->session.error != MU_SESSION_OK) return 0;
    return r->model_failure != NULL;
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
        if (s->repository && s->selection.parent) {
            if (mu_store_continue_disposable(s->store, s->selection.parent, options->text,
                                             &s->journal, &r->run)) return store_error;
        } else if (mu_store_start_task(s->store, s->selection.parent, s->selection.task.text,
                                mu_local_is_reader, options->runtime && !s->receipt.native ? NULL :
                                options->check_fd ? supervised_effect : s->receipt.native ? native_flash_effect : native_effect,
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
    if (s->receipt.native && !s->selection.directory) {
        if (s->volatile_approval && run->tool_executed && run->request_id == s->volatile_approval) {
            s->receipt.uncertain = 1;
            s->receipt.local_request = s->volatile_approval;
        }
        if (s->receipt.uncertain && !r->settlement)
            r->settlement = "Unconfirmed effect. Inspect the workspace before any further writes or execution.";
    }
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
    if (r->api != MU_OK || !r->session.has_main) return NULL;
    if (r->session.error == MU_SESSION_OK) r->model_failure = failed_decision(run);
    if (run->has_finish && run->finish == MU_CANCELLED) r->cancelled = 1;
    if (r->archive_error || r->pending_unknown || r->incomplete || r->cancelled ||
        ((s->selection.task.runtime || s->receipt.native) && r->pending.run)) return NULL;
    /* A failed generation and a budget stop supply no final answer. Only
     * a settled candidate can cross either the review or handoff boundary. */
    if (s->repository && s->selection.repository->autonomous && r->run &&
        !run->unclosed_tool && !run->unclosed_model && !run->pending.count &&
        !run->observation_missing && !s->receipt.uncertain && !s->receipt.live && !s->receipt.budget.held &&
        !stopped(s) &&
        (r->model_failure || (r->session.error == MU_SESSION_BUDGET &&
          (run->error == MU_HOST_ABORTED || (run->error == MU_HOST_BUDGET && s->receipt.budget.charged))) ||
         (r->session.error == MU_SESSION_OK && run->kind == MU_HOST_KERNEL_FINISH &&
          run->has_finish && run->finish == MU_BUDGET_EXHAUSTED))) {
        r->partial_review = 1;
        r->can_continue = r->model_failure && !s->selection.parent && s->receipt.native &&
            !s->report && s->steps_left && mu_budget_left(s->receipt.budget);
        return NULL;
    }
    if (run->kind != MU_HOST_KERNEL_FINISH || !run->has_finish ||
        run->finish != MU_COMPLETED || r->session.error != MU_SESSION_OK) return NULL;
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

const char *mu_submission_continue_repository(mu_submission_t *s, const char *instruction)
{
    mu_run_options_t *o;
    const char *error;
    if (!s || s->sealed || !s->result.can_continue) return "No settled repository task to continue";
    s->sealed = 1;
    if (!instruction || !*instruction || strlen(instruction) > MU_CONTEXT_TASK_CAP || stopped(s))
        return "Invalid or cancelled repository continuation";
    if (mu_task_close(s->task)) return "Task cleanup remains incomplete";
    s->task = NULL;
    o = &s->selection;
    o->parent = s->result.run;
    o->task.text = instruction;
    o->task.requests = s->config.model_requests = mu_budget_left(s->receipt.budget);
    o->task.steps = s->config.host.kernel.max_steps = s->steps_left;
    s->config.host.journal = NULL;
    s->result = (mu_submission_result_t){.receipt=&s->receipt, .summary_limit=s->config.summary_bytes};
    if (mu_local_decision_init(&s->decision, instruction) != MU_OK) return "Cannot bind continuation memory";
    error = prepare_task(s);
    if (!error) s->sealed = 0;
    return error;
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
    if (!s->repository || (!s->result.ready && !s->result.partial_review) || !argv ||
        (!argv[0] && !s->selection.repository->autonomous) || !expected)
        return "Require a reviewable repository submission and valid check selection";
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
