#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "conversation.h"
#include "evidence/log.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct {
    mu_action_t action;
    char page[128];
    int calls, commands;
} probe_t;
static mu_bytes_t text(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int start(void *p, void **state) { *state = p; return 0; }
static int ok(void *p) { (void)p; return 0; }
static void discard(void *p) { (void)p; }
static int approve(void *p, const mu_action_t *a)
{
    probe_t *probe = p;
    if (mu_local_is_reader(a->name)) return 1;
    CHECK(a->name.size == 4 && !memcmp(a->name.data, "bash", 4));
    return ++probe->commands == 1;
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t n,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    probe_t *p = state;
    const mu_record_t *last = input->context->records + input->context->count - 1;
    (void)tools; (void)n; (void)cancel;
    *out = (mu_model_output_t){.request_id=request->id};
    ++p->calls;
    if (last->kind == MU_RECORD_USER) {
        p->action = p->page[0] ? (mu_action_t){1, text("read_job"), text(p->page)} :
            (mu_action_t){1, text("bash"), text("{\"cwd\":\".\",\"command\":\"printf %03000d 0; printf DONE\"}")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &p->action, 1};
    } else {
        mu_json_t json = {0};
        yyjson_val *root;
        mu_bytes_t raw;
        CHECK(last->kind == MU_RECORD_OBSERVATION);
        raw = last->data.observation.output;
        if (last->data.observation.status != MU_ACTION_OK)
            fprintf(stderr, "prepare=%d unexpected observation: %.*s\n", p->calls, (int)raw.size, raw.data);
        CHECK(last->data.observation.status == MU_ACTION_OK);
        CHECK(mu_json_read(&json, raw.data, raw.size, MU_LOCAL_OUTPUT_CAP));
        root = yyjson_doc_get_root(json.doc);
        if (!p->page[0]) {
            const char *id = mu_json_string(yyjson_obj_get(root, "log_job"));
            int len;
            CHECK(id && yyjson_is_true(yyjson_obj_get(root, "stdout_truncated")));
            len = snprintf(p->page, sizeof(p->page),
                "{\"job\":\"%s\",\"stream\":\"stdout\",\"offset\":3000,\"limit\":4}", id);
            CHECK(len > 0 && (size_t)len < sizeof(p->page));
            out->text = text("retained");
        } else {
            CHECK(yyjson_equals_str(yyjson_obj_get(root, "escaped_bytes"), "DONE"));
            out->text = text("found");
        }
        mu_json_close(&json);
        out->decision.kind = MU_DECISION_COMPLETE;
    }
    return 0;
}
typedef struct {
    mu_action_t action;
    int prepares, approvals, reads, cancel_before, cancel_after, observed, fail_observer, resumed;
    char marker[256];
} effect_t;
static int cancel_effect(void *context)
{
    effect_t *e = context;
    return (e->cancel_before && e->approvals) || (e->cancel_after && !access(e->marker,F_OK));
}
static int allow_action(void *context, const mu_action_t *action)
{
    effect_t *e = context;
    if (mu_local_is_reader(action->name)) ++e->reads;
    else ++e->approvals;
    return 1;
}
static mu_host_authorization_t allow_effect(void *context, const mu_request_t *request)
{
    CHECK(allow_action(context, &request->data.action.action));
    return MU_HOST_AUTH_ALLOW;
}
static int count_records(void *context, const mu_context_t *records)
{
    effect_t *e = context;
    size_t i;
    for (i = 0; i < records->count; ++i)
        if (records->records[i].kind == MU_RECORD_OBSERVATION) ++e->observed;
    return e->fail_observer && e->observed;
}
static int propose_effect(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t n,
                          const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    effect_t *e = state;
    const mu_record_t *last = input->context->records + input->context->count - 1;
    (void)tools; (void)n; (void)cancel;
    *out = (mu_model_output_t){.request_id=request->id,.decision={MU_DECISION_ACTIONS,&e->action,1}};
    ++e->prepares;
    if (e->resumed && last->kind == MU_RECORD_OBSERVATION) {
        CHECK(last->data.observation.status == MU_ACTION_DENIED);
        out->decision = (mu_decision_t){.kind=MU_DECISION_COMPLETE};
        out->text = text("review interrupted effect");
    } else if (last->kind == MU_RECORD_USER && last->run_id == 1) {
        e->action = (mu_action_t){1,text("bash"),text("{\"cwd\":\".\",\"command\":\"printf X >> marker; exit 1\"}")};
    } else if (last->kind == MU_RECORD_OBSERVATION && last->run_id == 1 && last->request_id == 2) {
        CHECK(last->data.observation.status == MU_ACTION_ERROR);
        e->action = (mu_action_t){1,text("read_file"),text("{\"path\":\"marker\",\"offset\":0,\"length\":2}")};
    } else if (last->kind == MU_RECORD_USER || last->request_id == 4) {
        if (last->kind != MU_RECORD_USER) {
            mu_bytes_t raw = last->data.observation.output;
            mu_json_t json = {0};
            CHECK(last->data.observation.status == MU_ACTION_OK && mu_json_read(&json,raw.data,raw.size,MU_LOCAL_OUTPUT_CAP));
            CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc),"content"),"X"));
            mu_json_close(&json);
        }
        e->action = (mu_action_t){1,text("bash"),text("{\"cwd\":\".\",\"command\":\"printf Y >> marker\"}")};
    } else {
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_DENIED);
        out->decision = (mu_decision_t){.kind=MU_DECISION_COMPLETE};
        out->text = text("requires review");
    }
    return 0;
}
enum interruption { NONE, BEFORE, AFTER, OBSERVER };
static void effect_trial(const char *root, int external, enum interruption stop)
{
    effect_t e = {.cancel_before=stop == BEFORE,.cancel_after=stop == AFTER,.fail_observer=stop == OBSERVER};
    int blocked = -1;
    mu_task_options_t o = mu_task_options_defaults();
    mu_receipt_t receipt = {0};
    mu_host_config_t host = mu_task_host_config(12);
    mu_host_result_t r;
    mu_turn_input_t input = {.text="inspect failure"};
    mu_model_adapter_t model = {&e,1,512,start,propose_effect,ok,discard,ok};
    mu_conversation_t *s;
    const char *error;
    CHECK(snprintf(e.marker,sizeof(e.marker),"%s/marker",root) > 0);
    o.workspace = root; o.allow_read = o.scope.exec = 1; o.steps = 12;
    if (external) o.receipt = &receipt;
    if (external && stop == AFTER) {
        o.requests = 3;
        CHECK(mu_conversation_prepare(&o, 1, NULL, &o));
    }
    host.authorization_context = &e;
    if (external) {
        host.authorize_request = allow_effect;
        host.observe = count_records; host.observer_context = &e;
    } else host.authorize = allow_action;
    host.cancel = (mu_cancel_t){cancel_effect,&e};
    s = mu_conversation_open(&o,&model,&error);
    CHECK(s && !error && !mu_conversation_effects(s,&blocked) && !blocked);
    CHECK(mu_conversation_run(s,input,&host,&r,&error) == MU_CONVERSATION_RESULT && !error);
    if (stop == OBSERVER) {
        CHECK(!r.has_finish && r.error == MU_HOST_OBSERVER && r.tool_executed && e.observed == 1);
        CHECK(!mu_conversation_ready(s) && e.prepares == 1 && receipt.uncertain);
    } else if (stop != NONE) {
        CHECK(r.has_finish && r.finish == MU_CANCELLED && !mu_conversation_ready(s) && e.prepares == 1);
        CHECK(r.tool_executed == e.cancel_after && !e.observed && receipt.uncertain == e.cancel_after);
    } else {
        CHECK(r.has_finish && r.finish == MU_COMPLETED && e.reads == 1 && e.approvals == 1 && e.observed == 3*external);
        CHECK(mu_conversation_blocked(s) == MU_REVIEW_LOCAL);
        CHECK(mu_conversation_run(s,input,&host,&r,&error) == MU_CONVERSATION_RESULT && !error);
        CHECK(r.finish == MU_COMPLETED && e.approvals == 1 && e.observed == 4*external);
    }
    CHECK(mu_conversation_blocked(s) == (stop == NONE ? MU_REVIEW_LOCAL : MU_REVIEW_NONE));
    CHECK(!mu_conversation_effects(s,&blocked) && blocked == (stop != BEFORE));
    if (external) CHECK(receipt.local_request == (stop == BEFORE ? 0u : 2u) && receipt.local_run == (stop == BEFORE ? 0u : 1u));
    CHECK(!mu_conversation_close(s));
    if (external && stop == AFTER) {
        /* A new native instance cannot erase the failed command, acquire
         * more dispatches from requests, or replay a historical proposal. */
        mu_task_options_t instance = {0};
        e.cancel_after = 0; e.resumed = 1;
        CHECK(receipt.budget.charged == 1 && !receipt.budget.http);
        CHECK(mu_conversation_prepare(&o, 1, NULL, &instance) && instance.requests == 2);
        s = mu_conversation_open(&instance, &model, &error);
        CHECK(s && !error && !mu_conversation_context(s).count && e.prepares == 1);
        CHECK(!mu_conversation_effects(s, &blocked) && blocked);
        CHECK(mu_conversation_run(s, input, &host, &r, &error) == MU_CONVERSATION_RESULT && !error);
        CHECK(r.has_finish && r.finish == MU_COMPLETED && mu_conversation_blocked(s) == MU_REVIEW_LOCAL);
        CHECK(e.prepares == 3 && e.approvals == 1 && e.observed == 1 && receipt.local_request == 2);
        CHECK(!mu_conversation_close(s) && !mu_conversation_prepare(&o, 1, NULL, &instance));
        CHECK(receipt.budget.granted == 3 && receipt.budget.charged == 3 && !receipt.budget.http);
    }
    if (stop == BEFORE) CHECK(access(e.marker,F_OK));
    else {
        FILE *f = fopen(e.marker,"r");
        CHECK(f && fgetc(f) == 'X' && fgetc(f) == EOF && !ferror(f) && !fclose(f) && !unlink(e.marker));
    }
}

static void policy_errors(const char *root)
{
    mu_task_options_t o = mu_task_options_defaults();
    mu_host_config_t host = mu_task_host_config(2);
    mu_host_result_t r;
    effect_t e = {0};
    mu_model_adapter_t model = {&e,1,512,start,propose_effect,ok,discard,ok};
    mu_turn_input_t input = {.text="no permission"};
    mu_conversation_t *s;
    const char *error;
    int blocked;
    o.workspace = root; o.allow_read = o.scope.exec = 1;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s && mu_conversation_run(s, input, &host, &r, &error) == MU_CONVERSATION_RESULT && !error);
    CHECK(r.has_finish && r.finish == MU_BUDGET_EXHAUSTED && !r.tool_executed && e.prepares == 1);
    CHECK(r.context.records[r.context.count-1].data.observation.status == MU_ACTION_DENIED);
    CHECK(!mu_conversation_effects(s, &blocked) && !blocked && !mu_conversation_close(s));
    host.authorize = allow_action; host.authorize_request = allow_effect; host.authorization_context = &e;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s && mu_conversation_run(s, input, &host, &r, &error) == MU_CONVERSATION_ERROR && error);
    CHECK(e.prepares == 1 && !e.approvals && !mu_conversation_ready(s) && !mu_conversation_close(s));
}

int main(void)
{
    char root[] = MU_TEST_TMP "/mu-conversation-XXXXXX", moved[128];
    mu_task_options_t o = mu_task_options_defaults();
    mu_host_config_t host = mu_task_host_config(o.steps);
    mu_host_result_t result;
    mu_turn_input_t input = {.text="read tail"};
    mu_receipt_t receipt = {0};
    probe_t p = {0};
    mu_model_adapter_t model = {&p, 1, 512, start, prepare, ok, discard, ok};
    mu_conversation_t *s;
    const mu_task_options_t *bound;
    const char *error;
    int i;
    CHECK(mkdtemp(root) && snprintf(moved, sizeof(moved), "%s-old", root) > 0);
    policy_errors(root);
    effect_trial(root,1,NONE);
    effect_trial(root,0,NONE);
    effect_trial(root,1,BEFORE);
    effect_trial(root,1,AFTER);
    effect_trial(root,1,OBSERVER);
    o.workspace = root; o.allow_read = o.scope.exec = 1; o.receipt = &receipt;
    host.authorize = approve; host.authorization_context = &p;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s && !error);
    for (i = 0; i < 2; ++i) {
        /* Reviewing a previous effect still permits a separately authorized log read. */
        if (i) receipt.local_request = 7;
        CHECK(mu_conversation_run(s, input, &host, &result, &error) == MU_CONVERSATION_RESULT);
        CHECK(!error && result.has_finish && result.finish == MU_COMPLETED && mu_conversation_ready(s));
    }
    CHECK(receipt.local_request == 7 && mu_conversation_blocked(s) == MU_REVIEW_NONE);
    receipt.local_request = 0;
    bound = mu_conversation_options(s);
    CHECK(p.calls == 4 && p.commands == 1 && bound->workspace_id && bound->scope.jobs && !mu_jobs_background(bound->scope.jobs));
    CHECK(!rename(root, moved) && !mkdir(root, 0700));
    CHECK(mu_conversation_run(s, input, &host, &result, &error) == MU_CONVERSATION_ERROR);
    CHECK(error && p.calls == 4 && !mu_conversation_ready(s) && !mu_conversation_close(s));
    CHECK(!rmdir(root) && !rename(moved, root));
    {
        mu_task_options_t task = o, instance = {0};
        mu_receipt_t funded = {.planning=1};
        mu_history_ref_t missing = {0};
        mu_conversation_binding_t invalid = {.revision=&missing};
        task.receipt = &funded;
        task.parallel = 1;
        task.requests = 3;
        funded.known = 1;
        CHECK(!mu_conversation_prepare(&task, 1, NULL, &instance) && !funded.budget.granted);
        funded.known = 0;
        task.require_runtime = 1;
        CHECK(!mu_conversation_prepare(&task, 1, NULL, &instance) && !funded.budget.granted);
        CHECK(!mu_conversation_open(&task, &model, &error) && error);
        task.require_runtime = 0;
        task.parallel = 0;
        task.check_fd = 3;
        CHECK(!mu_conversation_prepare(&task, 1, NULL, &instance) && !funded.budget.granted);
        CHECK(!mu_conversation_open(&task, &model, &error) && error);
        task.check_fd = 0;
        task.candidate.destination = "isolated";
        CHECK(!mu_conversation_prepare(&task, 1, NULL, &instance) && !funded.budget.granted);
        CHECK(!mu_conversation_open(&task, &model, &error) && error);
        task.candidate.destination = NULL;
        task.parallel = 1;
        CHECK(mu_conversation_prepare(&task, 0, NULL, &instance));
        CHECK(instance.plan && !instance.parallel && !instance.scope.exec && funded.budget.granted == 3);
        funded.planning = 0;
        funded.budget.charged = 2;
        CHECK(mu_conversation_prepare(&task, 1, NULL, &instance) && instance.requests == 1 && instance.parallel);
        CHECK(!mu_conversation_start(&instance, &model, &invalid, &error) && error);
        CHECK(!mu_conversation_open(&instance, &model, &error) && error);
        funded.budget.charged = 3;
        CHECK(!mu_conversation_prepare(&task, 1, NULL, &instance) && instance.requests == 1 && funded.budget.granted == 3);
    }
    o.jobs = o.plan = 1;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s && !mu_conversation_options(s)->scope.exec && !mu_conversation_options(s)->scope.jobs);
    CHECK(!mu_conversation_close(s));
    o.plan = 0; o.receipt = &receipt;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s);
    {
        const char *cmd[] = {"sleep", "30", NULL};
        char job[MU_JOB_HANDLE];
        CHECK(!mu_jobs_launch(mu_conversation_options(s)->scope.jobs, ".", cmd, 0, &host.cancel, job));
        CHECK(!mu_conversation_close(s) && !receipt.live && strstr(receipt.resources, job) && strstr(receipt.resources, "cleanup=done"));
    }
    o.candidate.output = "result";
    CHECK(!mu_conversation_open(&o, &model, &error) && error && !rmdir(root));
    return 0;
}
