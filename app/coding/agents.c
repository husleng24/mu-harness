#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "agents.h"
#include "activity.h"
#include "workspace/worktrees.h"
#include "shared/json.h"
#include "platform/nonce.h"
#include "shared/text.h"
#include "workspace/changes.h"
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define CHILDREN 2u
#define GOAL 2048u
#define PRODUCT 512u
#define ANSWER 4096u
typedef struct pool pool_t;
typedef struct {
    pool_t *pool;
    char id[20], goal[GOAL+1], deliverable[PRODUCT+1];
    size_t grant, used, http, actions, denied, errors;
    int writing, complete, uncertain, omitted;
    const char *stop;
    char answer[ANSWER+1], base[65], changes[2048], activity[2048];
    mu_workspace_id_t checkout;
    size_t effect;
    mu_request_t proposal;
    unsigned char bytes[MU_TASK_ACTION_BYTES];
    int waiting;
    mu_host_authorization_t reply;
    mu_task_options_t options;
    mu_task_t *task;
    mu_agent_model_t model;
} child_t;

/* Each child record belongs to one lane from dequeue until settlement.
 * The parent is the sole reader/writer of its own budget and the only
 * consumer of the prompt slot. No parent journal is shared with a lane. */
struct pool {
    mu_delegation_t queue;
    mu_task_options_t options;
    mu_workspace_id_t identity;
    mu_trees_t *trees;
    mu_agent_factory_t factory;
    mu_agent_review_t review;
    void *user;
    mu_cancel_t cancel;
    size_t initial, limit;
    int durable, bound;
    pthread_mutex_t lock, assembly;
    pthread_cond_t wake;
    pthread_t lanes[CHILDREN];
    size_t slots, count, next, released, pending;
    int closing, active, cancelled;
    child_t children[CHILDREN];
    size_t requested, accepted;
    char preview[MU_AGENT_PREVIEW], output[MU_LOCAL_OUTPUT_CAP+1u];
};
static void sync_ok(int rc) { if (rc) abort(); }
static void lock(pool_t *p) { sync_ok(pthread_mutex_lock(&p->lock)); }
static void unlock(pool_t *p) { sync_ok(pthread_mutex_unlock(&p->lock)); }
static void notify(pool_t *p) { sync_ok(pthread_cond_broadcast(&p->wake)); }

static size_t available(const pool_t *p)
{
    mu_budget_t b = p->options.receipt->budget;
    size_t spent = b.charged - p->initial;
    size_t left = mu_budget_left(b);
    if (spent > p->limit || b.held > p->limit - spent) return 0;
    return left < p->limit - spent - b.held ? left : p->limit - spent - b.held;
}
static int reserve(void *context)
{
    pool_t *p = context;
    if (!available(p)) return 0;
    if (!p->durable) ++p->options.receipt->budget.charged;
    return 1;
}
void mu_agents_begin(mu_delegation_t *queue, mu_host_config_t *config, int durable)
{
    pool_t *p;
    if (!queue) return;
    p = queue->owner;
    p->user = config->authorization_context;
    p->cancel = config->cancel;
    p->durable = durable; p->bound = 1;
    config->reserve_model = reserve;
    config->budget_context = p;
}
static int release_trees(pool_t *p)
{
    size_t i;
    if (!p->trees) return 0;
    for (i=0; i<p->count; ++i) if (p->children[i].task) return 1;
    if (mu_trees_close(p->trees)) return 1;
    p->trees = NULL;
    return 0;
}
void mu_agents_end(mu_delegation_t *queue)
{
    pool_t *p;
    if (!queue) return;
    p = queue->owner;
    if (p->accepted) {
        /* Approval may be followed by cancellation or a failed ATTEMPT
         * before queue submission. No child could have run in that case. */
        p->options.receipt->budget.held -= p->requested;
        p->accepted = 0;
    }
    if (release_trees(p)) strcpy(p->output,"Worktree cleanup incomplete. Inspect the private directory");
    p->user = NULL; p->bound = 0;
    p->cancel = (mu_cancel_t){0};
}

static int field(yyjson_val *root, const char *key, char *out, size_t cap)
{
    const char *s = mu_json_string(yyjson_obj_get(root, key));
    if (!s || !s[strspn(s," \n\r\t")] || strlen(s) >= cap) return 0;
    strcpy(out, s);
    return 1;
}
static int validate(void *context, mu_bytes_t arguments)
{
    pool_t *p = context;
    mu_json_t json = {0};
    yyjson_val *root, *tasks, *entry;
    size_t i, n;
    int valid = 0;
    if (!p->bound || p->accepted) return 1;
    if (!mu_json_read(&json, arguments.data, arguments.size, MU_LOCAL_ARGUMENT_CAP)) goto done;
    root = yyjson_doc_get_root(json.doc);
    tasks = yyjson_obj_get(root,"tasks");
    if (!mu_json_tree(root) || yyjson_obj_size(root) != 1 || !yyjson_arr_size(tasks) ||
        yyjson_arr_size(tasks) > CHILDREN) goto done;
    p->requested = 0;
    yyjson_arr_foreach(tasks, i, n, entry) {
        child_t *c = p->children+i;
        yyjson_val *mode = yyjson_obj_get(entry,"mode"), *grant = yyjson_obj_get(entry,"requests");
        if (c->task) goto done;
        memset(c, 0, sizeof(*c));
        c->pool = p;
        c->writing = yyjson_equals_str(mode,"write");
        if (yyjson_obj_size(entry) != 4 || (!c->writing && !yyjson_equals_str(mode,"read")) ||
            !yyjson_is_uint(grant) || !yyjson_get_uint(grant) || yyjson_get_uint(grant) > 128 ||
            !field(entry,"goal",c->goal,sizeof(c->goal)) || !field(entry,"deliverable",c->deliverable,sizeof(c->deliverable)))
            goto done;
        c->grant = (size_t)yyjson_get_uint(grant);
        p->requested += c->grant;
    }
    p->count = yyjson_arr_size(tasks);
    valid = 1;
done:
    mu_json_close(&json);
    return !valid;
}
static const char *check(void *context)
{
    pool_t *p = context;
    size_t i;
    if (!p->bound || !p->requested) return "No active parent task";
    if (p->trees && !p->accepted) return "Worktree cleanup incomplete";
    for (i=0; i<p->count; ++i)
        if (p->children[i].writing && (!p->options.worktrees || !p->options.scope.write || !p->options.scope.exec))
            return "Writable children require approved Git worktrees and write/exec consent";
    if (!p->accepted && p->requested >= available(p))
        return "Delegation needs each grant plus one remaining parent request. No child started";
    return NULL;
}

mu_host_authorization_t mu_agents_authorize(mu_delegation_t *queue, const mu_request_t *request)
{
    pool_t *p = queue->owner;
    mu_text_t t = {p->preview, 0, sizeof(p->preview), 0};
    mu_host_authorization_t result;
    size_t i, writes = 0;
    const char *names[CHILDREN], *error;
    uint64_t nonce;
    if (check(p) || p->accepted || !mu_nonce(&nonce)) return MU_HOST_AUTH_ERROR;
    mu_text_add(&t, "Delegate %zu independent tasks   slots=%zu   reserve=%zu   remaining=%zu\nProvider ",
        p->count, p->slots, p->requested, available(p)-p->requested);
    mu_text_quote(&t, p->options.model ? p->options.provider : "offline");
    mu_text_add(&t, " / ");
    mu_text_quote(&t, p->options.model ? p->options.model : "demo");
    mu_text_add(&t, "\nRead scope ");
    mu_text_quote(&t, p->options.workspace);
    mu_text_add(&t, "   search=%s   no history, services or nested tasks\n",
        p->options.scope.search ? "on" : "off");
    for (i=0; i<p->count; ++i) {
        child_t *c = p->children+i;
        (void)snprintf(c->id,sizeof(c->id),"%016" PRIx64 "-%u",nonce,(unsigned)i+1);
        mu_text_add(&t,"Child %zu   id=%s   %s   requests=%zu\n",i+1,c->id,
            c->writing ? "worktree write + foreground exec (ask each)" : "read only",c->grant);
        if (c->writing) names[writes++] = c->id;
    }
    if (t.failed) return MU_HOST_AUTH_ERROR;
    if (writes) {
        p->trees = mu_trees_open(p->options.workspace,&p->identity,p->options.worktrees,
                                 p->options.command_timeout_ms,&error);
        if (!error) error = mu_trees_plan(p->trees,names,writes,p->options.include_path,
                                          &p->cancel,t.data+t.size,t.capacity-t.size);
        if (error) {
            (void)snprintf(p->output,sizeof(p->output),"Worktree preparation denied: %s",error);
            return release_trees(p) ? MU_HOST_AUTH_ERROR : MU_HOST_AUTH_DENY;
        }
    }
    result = p->review(p->user, p->preview, request);
    if (result == MU_HOST_AUTH_ALLOW) {
        p->options.receipt->budget.held += p->requested;
        p->accepted = request->id;
    } else if (release_trees(p)) return MU_HOST_AUTH_ERROR;
    return result;
}

static int stopped(void *context)
{
    child_t *c = context;
    int value;
    lock(c->pool); value = c->pool->cancelled; unlock(c->pool);
    return value;
}
static mu_host_authorization_t child_authorize(void *context, const mu_request_t *request)
{
    child_t *c = context;
    pool_t *p = c->pool;
    const mu_action_t *a = &request->data.action.action;
    mu_local_operation_t op = mu_local_request(a->name, c->options.scope);
    if (op == MU_LOCAL_READ) return MU_HOST_AUTH_ALLOW;
    if (!c->writing || c->effect || (c->uncertain && op != MU_LOCAL_LOG) ||
        (op != MU_LOCAL_WRITE && op != MU_LOCAL_EDIT && op != MU_LOCAL_PROCESS && op != MU_LOCAL_LOG))
        return MU_HOST_AUTH_DENY;
    if (a->name.size > sizeof(c->bytes) || a->arguments.size > sizeof(c->bytes)-a->name.size)
        return MU_HOST_AUTH_ERROR;
    c->proposal = *request;
    memcpy(c->bytes,a->name.data,a->name.size);
    memcpy(c->bytes+a->name.size,a->arguments.data,a->arguments.size);
    c->proposal.data.action.action.name.data = c->bytes;
    c->proposal.data.action.action.arguments.data = c->bytes+a->name.size;
    lock(p);
    c->waiting = 1;
    notify(p);
    while (c->waiting && !p->cancelled) sync_ok(pthread_cond_wait(&p->wake,&p->lock));
    if (p->cancelled) c->reply = MU_HOST_AUTH_DENY;
    c->waiting = 0;
    unlock(p);
    if (c->reply == MU_HOST_AUTH_ALLOW && op != MU_LOCAL_LOG) c->effect = request->id;
    return c->reply;
}

static void cancel_pending(pool_t *p);
/* Only the submitting thread can use the frontend. Each lane has one
 * immutable proposal and waits for its own answer or batch cancellation. */
static int review_child(pool_t *p)
{
    size_t i;
    for (i=0; i<p->count; ++i) {
        child_t *c = p->children+i;
        mu_text_t t = {p->preview,0,sizeof(p->preview),0};
        mu_host_authorization_t result;
        if (!c->waiting) continue;
        unlock(p);
        mu_text_add(&t,"Child %s   base %s\nGoal ",c->id,c->base);
        mu_text_quote(&t,c->goal);
        mu_text_add(&t,"\nCheckout ");
        mu_text_quote(&t,c->options.workspace);
        mu_text_add(&t,"\nShared Git metadata. Commands have system access. No sandbox.\n");
        result = t.failed ? MU_HOST_AUTH_ERROR : p->review(p->user,p->preview,&c->proposal);
        if (result == MU_HOST_AUTH_ALLOW &&
            mu_local_request(c->proposal.data.action.action.name,c->options.scope)==MU_LOCAL_PROCESS)
            mu_changes_untracked(p->options.scope.changes);
        lock(p);
        if (p->cancel.requested && p->cancel.requested(p->cancel.context)) cancel_pending(p);
        c->reply = result;
        c->waiting = 0;
        notify(p);
        return 1;
    }
    return 0;
}

static int child_observe(void *context, const mu_context_t *records)
{
    child_t *c = context;
    size_t i;
    for (i=0; i<records->count; ++i) {
        const mu_record_t *r = records->records+i;
        if (r->kind != MU_RECORD_OBSERVATION || r->request_id != c->effect) continue;
        if (r->data.observation.status == MU_ACTION_ERROR) c->uncertain = 1;
        c->effect = 0;
    }
    return 0;
}
static const char *reason(const mu_session_result_t *result)
{
    const mu_host_result_t *run = &result->main;
    if (result->error == MU_SESSION_BUDGET) return "request limit";
    if (result->error != MU_SESSION_OK || !result->has_main) return "session failure";
    if (run->error || !run->has_finish) return "host failure";
    switch (run->finish) {
    case MU_COMPLETED: return "completed";
    case MU_CANCELLED: return "cancelled";
    case MU_REFUSED: return "refused";
    case MU_MODEL_FAILURE: return "model failure";
    case MU_BUDGET_EXHAUSTED: return "step limit";
    case MU_CAPACITY_EXHAUSTED: return "capacity";
    default: return "runtime error";
    }
}

static int evidence(void *context, const char *line)
{
    mu_text_t *out = context;
    mu_text_add(out,"%s",line);
    return !out->failed;
}
static void collect(child_t *c, const mu_session_result_t *result)
{
    const mu_host_result_t *run = &result->main;
    size_t i;
    c->used = result->main_dispatches;
    c->stop = reason(result);
    c->complete = result->has_main && result->error == MU_SESSION_OK && !run->error &&
        run->has_finish && run->finish == MU_COMPLETED;
    if (c->effect || run->observation_missing || run->unclosed_tool) c->uncertain = 1;
    if (c->writing && result->has_main) {
        mu_text_t facts = {c->activity,0,sizeof(c->activity),0};
        if (!mu_activity_visit(run,NULL,evidence,&facts))
            strcpy(c->activity,"Incomplete activity evidence. Inspect the checkout");
    }
    for (i=0; i<run->context.count; ++i) {
        const mu_record_t *r = run->context.records+i;
        if (r->kind == MU_RECORD_OBSERVATION) {
            ++c->actions;
            if (r->data.observation.status == MU_ACTION_DENIED) ++c->denied;
            if (r->data.observation.status == MU_ACTION_ERROR) ++c->errors;
        } else if (r->kind == MU_RECORD_DECISION && i+1 == run->context.count) {
            mu_bytes_t answer = r->data.decision.text;
            if (answer.size > ANSWER || (answer.size && memchr(answer.data, 0, answer.size))) c->omitted = 1;
            else if (answer.size) memcpy(c->answer, answer.data, answer.size);
        }
    }
}

static int close_child(child_t *c)
{
    if (mu_task_close(c->task)) return 1;
    c->task = NULL;
    if (c->model.release) c->model.release(c->model.owner);
    c->model = (mu_agent_model_t){0};
    return 0;
}
static int assignment(child_t *c)
{
    yyjson_mut_doc *d = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *a;
    char *json = NULL;
    int ok;
    if (!d) return 0;
    a = yyjson_mut_obj(d);
    if (a && yyjson_mut_obj_add_str(d,a,"id",c->id) &&
        yyjson_mut_obj_add_str(d,a,"deliverable",c->deliverable) &&
        yyjson_mut_obj_add_str(d,a,"mode",c->writing ? "write" : "read") &&
        yyjson_mut_obj_add_uint(d,a,"requests",c->grant))
        json = yyjson_mut_val_write(a,0,NULL);
    ok = json && mu_task_context_add(mu_task_context(c->task),"assignment",json);
    free(json); yyjson_mut_doc_free(d);
    return ok;
}

static const char *assemble(child_t *c)
{
    pool_t *p = c->pool;
    const char *error;
    /* The private credential store has a nonblocking exclusive lock.
     * Model calls use independent owners after this point. */
    sync_ok(pthread_mutex_lock(&p->assembly));
    error = stopped(c) ? "cancelled before model" : p->factory(&c->options, &c->model);
    sync_ok(pthread_mutex_unlock(&p->assembly));
    return error;
}
static void run_child(child_t *c)
{
    pool_t *p = c->pool;
    mu_session_config_t config = {0};
    mu_memory_options_t memory = {.mode=MU_MEMORY_KEEP};
    mu_session_result_t result = {0};
    const char *error = NULL;
    if (stopped(c)) { c->stop = "cancelled before start"; return; }
    c->options = (mu_task_options_t){.workspace=p->options.workspace, .workspace_id=&p->identity,
        .allow_read=1, .provider=p->options.provider, .model=p->options.model, .text=c->goal,
        .effort=p->options.effort, .max_tokens=p->options.max_tokens, .steps=p->options.steps,
        .requests=c->grant, .command_timeout_ms=p->options.command_timeout_ms,
        .scope={.search=p->options.scope.search}};
    if (c->writing) {
        mu_cancel_t cancel = {stopped,c};
        sync_ok(pthread_mutex_lock(&p->assembly));
        strcpy(c->base,mu_trees_base(p->trees));
        error = stopped(c) ? "cancelled before checkout" :
            mu_trees_create(p->trees,c->id,&cancel,&c->options.workspace,&c->checkout);
        sync_ok(pthread_mutex_unlock(&p->assembly));
        if (error) { c->stop = error; c->uncertain = 1; return; }
        c->options.workspace_id = &c->checkout;
        c->options.scope.write = c->options.scope.exec = 1;
    }
    config.host = mu_task_host_config(c->options.steps);
    config.host.cancel = (mu_cancel_t){stopped,c};
    config.host.authorize_request = child_authorize;
    config.host.authorization_context = c;
    config.host.observe = child_observe;
    config.host.observer_context = c;
    config.model_requests = c->grant;
    config.policy = mu_memory_policy(&memory);
    if (mu_task_open(&c->options, &config.host, &c->task, &error) != MU_CONTEXT_OK) {
        c->stop = error ? error : "child context unavailable";
    }
    else if (stopped(c)) c->stop = "cancelled before model";
    else if (!assignment(c)) c->stop = "Cannot attach child assignment";
    else if ((error = assemble(c)) != NULL) c->stop = error;
    else if (mu_task_run(c->task, &config, &c->model.adapter, NULL, &result) == MU_OK) {
        collect(c, &result);
        if (c->model.attempts) c->http = c->model.attempts(c->model.owner);
        if (c->used > c->grant || c->http > c->used) {
            c->used = c->grant; c->http = 0; c->uncertain = 1; c->complete = 0;
            c->stop = "inconsistent provider accounting";
        }
    } else { c->used = c->grant; c->uncertain = 1; c->stop = "host API failure"; }
    if (close_child(c)) {
        c->uncertain = 1; c->complete = 0; c->stop = "cleanup incomplete";
    }
    if (c->writing) {
        sync_ok(pthread_mutex_lock(&p->assembly));
        error = mu_trees_changes(p->trees,c->id,&config.host.cancel,c->changes,sizeof(c->changes));
        sync_ok(pthread_mutex_unlock(&p->assembly));
        if (error) {
            (void)snprintf(c->changes,sizeof(c->changes),"Unknown: %s",error);
            c->uncertain = 1;
        }
    }
}

static void *drive(void *context)
{
    pool_t *p = context;
    lock(p);
    for (;;) {
        child_t *c;
        while (!p->closing && (!p->active || p->next >= p->released))
            sync_ok(pthread_cond_wait(&p->wake, &p->lock));
        if (p->closing) break;
        c = p->children + p->next++;
        unlock(p);
        run_child(c);
        lock(p);
        --p->pending;
        notify(p);
    }
    unlock(p);
    return NULL;
}

/* Only the parent queries its cancellation source. A long model call or
 * blocked child cannot prevent the queue from closing to new starts. */
static int wait_for_change(pool_t *p)
{
    struct timespec end;
#ifdef __APPLE__
    end = (struct timespec){0,20000000};
    return pthread_cond_timedwait_relative_np(&p->wake, &p->lock, &end);
#else
    if (clock_gettime(CLOCK_MONOTONIC, &end)) return EINVAL;
    end.tv_nsec += 20000000;
    if (end.tv_nsec >= 1000000000) { ++end.tv_sec; end.tv_nsec -= 1000000000; }
    return pthread_cond_timedwait(&p->wake, &p->lock, &end);
#endif
}
static void cancel_pending(pool_t *p)
{
    p->cancelled = 1;
    while (p->next < p->count) {
        p->children[p->next++].stop = "cancelled in queue";
        --p->pending;
    }
    notify(p);
}

static char *summary(pool_t *p, int include_answers, size_t *size)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root, *array;
    size_t i;
    char *text = NULL;
    if (!doc) return NULL;
    root = yyjson_mut_obj(doc);
    if (!root || !yyjson_mut_obj_add_bool(doc, root, "cancelled", p->cancelled != 0) ||
        !(array = yyjson_mut_obj_add_arr(doc, root, "children"))) goto done;
    for (i=0; i<p->count; ++i) {
        const child_t *c = p->children+i;
        yyjson_mut_val *item = yyjson_mut_arr_add_obj(doc, array);
        if (!item || !yyjson_mut_obj_add_str(doc,item,"id",c->id) ||
            !yyjson_mut_obj_add_str(doc,item,"goal",c->goal) ||
            !yyjson_mut_obj_add_str(doc,item,"deliverable",c->deliverable) ||
            !yyjson_mut_obj_add_str(doc,item,"base",c->writing ? c->base : "shared workspace, read only") ||
            (c->writing && (!yyjson_mut_obj_add_str(doc,item,"changes",c->changes) ||
                            !yyjson_mut_obj_add_str(doc,item,"activity",c->activity))) ||
            !yyjson_mut_obj_add_str(doc,item,"stop",c->stop) ||
            !yyjson_mut_obj_add_bool(doc,item,"completed",c->complete != 0) ||
            !yyjson_mut_obj_add_bool(doc,item,"verified",false) ||
            !yyjson_mut_obj_add_uint(doc,item,"granted",c->grant) ||
            !yyjson_mut_obj_add_uint(doc,item,"used",c->used) ||
            !yyjson_mut_obj_add_uint(doc,item,"http",c->http) ||
            !yyjson_mut_obj_add_uint(doc,item,"observations",c->actions) ||
            !yyjson_mut_obj_add_uint(doc,item,"denied",c->denied) ||
            !yyjson_mut_obj_add_uint(doc,item,"errors",c->errors) ||
            !yyjson_mut_obj_add_bool(doc,item,"uncertain",c->uncertain != 0) ||
            !yyjson_mut_obj_add_bool(doc,item,"answer_omitted",c->omitted || !include_answers) ||
            (include_answers && !c->omitted && !yyjson_mut_obj_add_str(doc,item,"answer",c->answer))) goto done;
    }
    text = yyjson_mut_val_write(root, 0, size);
done:
    yyjson_mut_doc_free(doc);
    return text;
}

static int submit(void *context, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    pool_t *p = context;
    mu_budget_t *b = &p->options.receipt->budget;
    size_t i, size;
    char *text;
    int failed = 0;
    if (!p->bound || !p->accepted || request->id != p->accepted || b->held < p->requested) return 1;
    p->accepted = 0;
    lock(p);
    p->active = 1; p->next = 0; p->pending = p->count; p->cancelled = 0;
    p->released = 0;
    while (p->pending) {
        int rc;
        if (!p->cancelled && cancel->requested && cancel->requested(cancel->context)) cancel_pending(p);
        if (!p->pending) break;
        if (!p->cancelled && review_child(p)) continue;
        if (!p->cancelled && p->released < p->count) {
            /* Only the parent releases the next serial slot, after
             * checking cancellation again at each completed boundary. */
            size_t ready = p->count - p->pending + p->slots;
            p->released = ready < p->count ? ready : p->count;
            notify(p);
        }
        rc = wait_for_change(p);
        if (rc && rc != ETIMEDOUT) {
            failed = 1; cancel_pending(p);
            while (p->pending) sync_ok(pthread_cond_wait(&p->wake,&p->lock));
        }
    }
    p->active = 0;
    unlock(p);
    b->held -= p->requested;
    for (i=0; i<p->count; ++i) {
        const child_t *c = p->children+i;
        b->charged += c->used;
        b->http += c->http;
        if (c->uncertain) failed = 1;
    }
    if (release_trees(p)) failed = 1;
    text = summary(p,1,&size);
    if (text && size > MU_LOCAL_OUTPUT_CAP) {
        free(text);
        text = summary(p,0,&size);
    }
    if (!text || size > MU_LOCAL_OUTPUT_CAP) {
        strcpy(p->output,"Child results unavailable. Check task receipts. Do not repeat the batch");
        size = strlen(p->output);
        failed = 1;
    } else memcpy(p->output,text,size+1);
    free(text);
    *out = (mu_tool_output_t){request->id, failed ? MU_ACTION_ERROR : MU_ACTION_OK,
        {(const unsigned char *)p->output,size}};
    return 0;
}
const char *mu_agents_report(const mu_delegation_t *queue)
{
    const pool_t *p = queue ? queue->owner : NULL;
    return p && p->output[0] ? p->output : NULL;
}

int mu_agents_close(mu_delegation_t *queue)
{
    pool_t *p;
    size_t i;
    if (!queue) return 0;
    p = queue->owner;
    if (p->bound) return 1;
    lock(p); p->closing = 1; notify(p); unlock(p);
    while (p->slots) {
        if (pthread_join(p->lanes[p->slots-1], NULL)) return 1;
        --p->slots;
    }
    for (i=0; i<CHILDREN; ++i) if (close_child(p->children+i)) return 1;
    if (release_trees(p)) return 1;
    sync_ok(pthread_cond_destroy(&p->wake));
    sync_ok(pthread_mutex_destroy(&p->assembly));
    sync_ok(pthread_mutex_destroy(&p->lock));
    free(p);
    return 0;
}

mu_delegation_t *mu_agents_open(const mu_task_options_t *options, const mu_workspace_id_t *workspace,
                                mu_agent_factory_t factory, mu_agent_review_t review, const char **error)
{
    pool_t *p;
    sigset_t previous, blocked;
    int rc;
#ifndef __APPLE__
    pthread_condattr_t attributes;
#endif
    *error = "Cannot initialize delegation queue";
    if (!workspace || !factory || !review || !options->allow_read || !options->workspace || options->plan ||
        !options->receipt || !options->requests || options->parallel < 1 || options->parallel > 2) return NULL;
    p = calloc(1,sizeof(*p));
    if (!p) return NULL;
    if (pthread_mutex_init(&p->lock,NULL)) { free(p); return NULL; }
#ifdef __APPLE__
    rc = pthread_cond_init(&p->wake,NULL);
#else
    rc = pthread_condattr_init(&attributes);
    if (!rc) {
        rc = pthread_condattr_setclock(&attributes,CLOCK_MONOTONIC);
        if (!rc) rc = pthread_cond_init(&p->wake,&attributes);
        sync_ok(pthread_condattr_destroy(&attributes));
    }
#endif
    if (rc) { sync_ok(pthread_mutex_destroy(&p->lock)); free(p); return NULL; }
    if (pthread_mutex_init(&p->assembly,NULL)) {
        sync_ok(pthread_cond_destroy(&p->wake));
        sync_ok(pthread_mutex_destroy(&p->lock)); free(p); return NULL;
    }
    p->factory = factory; p->review = review;
    p->queue = (mu_delegation_t){p,validate,check,submit};
    p->options = *options; p->identity = *workspace;
    p->initial = options->receipt->budget.charged;
    p->limit = options->requests;
    /* The frontend owns signal handling. Children observe only their
     * queue cancellation flag, including during terminal review. */
    if (sigemptyset(&blocked) || sigaddset(&blocked,SIGINT) || sigaddset(&blocked,SIGTERM) ||
        sigaddset(&blocked,SIGHUP) || sigaddset(&blocked,SIGTSTP) || sigaddset(&blocked,SIGWINCH) ||
        pthread_sigmask(SIG_BLOCK,&blocked,&previous)) goto fail;
    for (; p->slots < (size_t)options->parallel; ++p->slots)
        if (pthread_create(&p->lanes[p->slots],NULL,drive,p)) break;
    sync_ok(pthread_sigmask(SIG_SETMASK,&previous,NULL));
    if (p->slots != (size_t)options->parallel) goto fail;
    *error = NULL;
    return &p->queue;
fail:
    (void)mu_agents_close(&p->queue);
    return NULL;
}
