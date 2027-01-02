#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "submission.h"
#include "activity.h"
#include "shared/json.h"
#include <string.h>
#include <unistd.h>

typedef struct {
    int failing, deny, cancel, calls, approvals, launches;
    mu_action_t proposal;
} trial_t;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int open_model(void *config, void **state) { *state = config; return 0; }
static int ok(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static int cancelled(void *state) { return ((trial_t *)state)->cancel; }
static size_t calls(void *state) { return (size_t)((trial_t *)state)->calls; }
static mu_host_authorization_t authorize(void *state, const mu_request_t *request)
{
    trial_t *t = state;
    if (mu_local_is_reader(request->data.action.action.name)) return MU_HOST_AUTH_ALLOW;
    ++t->approvals;
    return t->deny && request->id == 6 ? MU_HOST_AUTH_DENY : MU_HOST_AUTH_ALLOW;
}
static mu_host_authorization_t launch(void *state, const char *command)
{
    CHECK(command);
    ++((trial_t *)state)->launches;
    return MU_HOST_AUTH_DENY;
}
static int prepare(void *state, const mu_model_input_t *in, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    trial_t *t = state;
    const mu_record_t *last = in->context->records + in->context->count - 1;
    static const char check[] = "{\"cwd\":\".\",\"command\":\"grep -qx new sample.txt\"}";
    mu_json_t json = {0};
    yyjson_val *root = NULL;
    (void)tools; (void)count; (void)cancel;
    if (t->calls) {
        mu_bytes_t raw;
        CHECK(last->kind == MU_RECORD_OBSERVATION);
        raw = last->data.observation.output;
        if (last->data.observation.status != MU_ACTION_DENIED) {
            CHECK(mu_json_read(&json, raw.data, raw.size, MU_LOCAL_OUTPUT_CAP));
            root = yyjson_doc_get_root(json.doc);
        }
    }
    *out = (mu_model_output_t){.request_id=request->id, .decision={MU_DECISION_ACTIONS, &t->proposal, 1}};
    switch (++t->calls) {
    case 1:
        t->proposal = (mu_action_t){1, bytes("bash"), bytes(t->failing ? check :
            "{\"cwd\":\".\",\"command\":\"grep -qx old sample.txt\"}")};
        break;
    case 2:
        CHECK(last->data.observation.status == (t->failing ? MU_ACTION_ERROR : MU_ACTION_OK));
        CHECK(yyjson_is_int(yyjson_obj_get(root, "exit_code")) && yyjson_get_int(yyjson_obj_get(root, "exit_code")) == t->failing);
        t->proposal = (mu_action_t){1, bytes("read_file"), bytes("{\"path\":\"sample.txt\",\"offset\":0,\"length\":80}")};
        break;
    case 3:
        CHECK(yyjson_equals_str(yyjson_obj_get(root, "content"), "old\n"));
        t->proposal = (mu_action_t){1, bytes("apply_edits"), bytes("{\"path\":\"sample.txt\",\"edits\":[{\"old_text\":\"old\",\"new_text\":\"new\"}]}")};
        break;
    case 4:
        if (last->data.observation.status == MU_ACTION_DENIED) {
            out->decision = (mu_decision_t){.kind=MU_DECISION_REFUSE};
            out->text = bytes("denied");
        } else {
            CHECK(last->data.observation.status == MU_ACTION_OK);
            t->proposal = (mu_action_t){1, bytes("bash"), bytes(check)};
        }
        break;
    case 5:
        CHECK(last->data.observation.status == MU_ACTION_OK && yyjson_is_int(yyjson_obj_get(root, "exit_code")) &&
              !yyjson_get_int(yyjson_obj_get(root, "exit_code")));
        out->decision = (mu_decision_t){.kind=MU_DECISION_COMPLETE};
        out->text = bytes("public check passed");
        break;
    default: CHECK(0);
    }
    mu_json_close(&json);
    return 0;
}
static int collect(void *context, const char *line)
{
    char *text = context;
    CHECK(strlen(text) + strlen(line) < 4096);
    strcat(text,line);
    return 1;
}

static void correlations(void)
{
    static const char first[] = "{\"cwd\":\".\",\"command\":\"SECRET\",\"evidence\":{\"job\":\"0123456789abcdef\","
        "\"stream\":\"stdout\",\"offset\":3,\"length\":5}}";
    static const char response[] = "{\"started\":true,\"exit_code\":2,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"error\":\"process_exit\",\"disclosure\":{\"job\":\"0123456789abcdef\",\"stream\":\"stdout\","
        "\"offset\":3,\"length\":5,\"sampled\":true,\"prepared\":true,\"incomplete\":false,\"retained_from\":1,\"end\":8}}";
    mu_record_t rows[5] = {0};
    mu_host_result_t result = {.context={rows,5}};
    size_t i;
    rows[0].kind = MU_RECORD_USER;
    for (i = 1; i < 5; i += 2) {
        rows[i].kind = MU_RECORD_ACTION; rows[i].request_id = i;
        rows[i].data.action = (mu_action_t){1,bytes("bash"),bytes(first)};
        rows[i+1].kind = MU_RECORD_OBSERVATION; rows[i+1].request_id = i+1;
        rows[i+1].data.observation.model_request_id = i;
        rows[i+1].data.observation.action_id = 1;
        rows[i+1].data.observation.status = MU_ACTION_ERROR;
        rows[i+1].data.observation.output = bytes(response);
    }
    for (i = 0; i < 7; ++i) {
        char report[4096] = "", args[256], output[512];
        strcpy(args,first); strcpy(output,response);
        if (!i) strcpy(args,"{\"evidence\":{\"offset\":3,\"length\":5,\"stream\":\"stdout\",\"job\":\"0123456789abcdef\"},"
            "\"command\":\"SECRET\",\"cwd\":\".\"}");
        if (i == 1) *strstr(args,"3,") = *strstr(output,"3,") = '2';
        if (i == 2) { memcpy(strstr(args,"stdout"),"stderr",6); memcpy(strstr(output,"stdout"),"stderr",6); }
        if (i == 3) *strstr(output,"3,") = '1';
        if (i == 4) *strstr(output,"8}") = '7';
        if (i == 5) strcpy(args,"{\"cwd\":\".\",\"command\":\"SECRET\"}");
        if (i == 6) strcpy(output,"{\"started\":true,\"exit_code\":2,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
            "\"cancelled\":false,\"error\":\"process_exit\"}");
        rows[3].data.action.arguments = bytes(args);
        rows[4].data.observation.output = bytes(output);
        CHECK(mu_activity_visit(&result,NULL,collect,report) && !strstr(report,"SECRET"));
        CHECK(strstr(report,i ? "last_rerun=0" : "last_rerun=4 rerun_exit=2"));
        CHECK(i || strstr(report,"prior_same_command=2"));
    }
}

static void put(const char *path, const char *value)
{
    FILE *f = fopen(path, "w");
    CHECK(f && fputs(value, f) >= 0 && !fclose(f));
}
static void execution_scopes(void)
{
    mu_run_options_t o = mu_run_options_defaults();
    mu_repository_config_t repository = {.full_build=1, .autonomous=1};
    o.task.allow_read = o.task.scope.exec = 1;
    o.task.check_fd = 3;
    CHECK(!mu_run_scope_compatible(&o));
    o.directory = "/journal";
    CHECK(mu_run_scope_compatible(&o));
    o.task.jobs = 1;
    CHECK(!mu_run_scope_compatible(&o));
    o.task.jobs = 0;
    o.task.candidate.output = "result";
    CHECK(!mu_task_candidate_scope(&o.task));
    o.task.check_fd = 0;
    CHECK(mu_task_candidate_scope(&o.task) && !mu_run_scope_compatible(&o));
    o.directory = NULL;
    CHECK(mu_run_scope_compatible(&o));
    o.task.parallel = 1;
    CHECK(!mu_run_scope_compatible(&o));
    o.task.candidate.output = NULL;
    CHECK(mu_run_scope_compatible(&o));
    o.input_selection = "{}";
    CHECK(!mu_run_scope_compatible(&o));
    o.task.parallel = 0;
    o.task.scope.write = 1;
    o.repository = &repository;
    o.directory = "/journal";
    CHECK(!mu_run_scope_compatible(&o));
    o.memory.mode = MU_MEMORY_NATIVE;
    CHECK(mu_run_scope_compatible(&o));
    repository.autonomous = 0;
    CHECK(!mu_run_scope_compatible(&o));
    o.input_selection = NULL;
    CHECK(!mu_run_scope_compatible(&o));
    repository.autonomous = 1;
    CHECK(mu_run_scope_compatible(&o));
    o.input_selection = "{}";
    o.directory = NULL;
    CHECK(!mu_run_scope_compatible(&o));
}

static void trial(int store, int failing, int deny, size_t limit)
{
    char root[] = MU_TEST_TMP "/mu-submission-XXXXXX", journal[] = MU_TEST_TMP "/mu-submit-journal-XXXXXX";
    char path[256], value[16], reference[256];
    mu_run_options_t o = mu_run_options_defaults();
    trial_t t = {.failing=failing, .deny=deny};
    mu_submission_policy_t p = {.context=&t, .authorize=authorize, .launch=launch, .cancel={cancelled,&t}};
    mu_agent_model_t model = {.adapter={&t,1,512,open_model,prepare,ok,discard,ok}, .owner=&t, .attempts=calls};
    mu_submission_t *owner = NULL;
    const mu_submission_result_t *r;
    FILE *f;
    CHECK(mkdtemp(root) && snprintf(path, sizeof(path), "%s/sample.txt", root) > 0);
    put(path, "old\n");
    o.task.workspace = root;
    o.task.text = "change the sample";
    o.task.allow_read = o.task.scope.exec = o.task.scope.write = 1;
    o.task.steps = 18; o.task.requests = limit;
    CHECK(o.memory.mode == MU_MEMORY_DECISION && o.memory.keep_groups == 2 && !o.memory.trigger_groups);
    o.task.require_runtime = 1;
    CHECK(mu_submission_open(&o, &p, &owner) && !t.calls && !t.launches);
    CHECK(!mu_submission_result(owner)->dispatched && !mu_submission_close(&owner));
    o.task.require_runtime = 0;
    o.memory.mode = MU_MEMORY_CAPACITY;
    CHECK(mu_submission_open(&o, &p, &owner) && !t.calls && !t.launches);
    CHECK(!mu_submission_result(owner)->dispatched && !mu_submission_close(&owner));
    o.memory = (mu_memory_options_t){.mode=MU_MEMORY_NATIVE};
    CHECK(mu_submission_open(&o, &p, &owner) && !t.calls && !t.launches);
    CHECK(!mu_submission_result(owner)->dispatched && !mu_submission_close(&owner));
    o.memory = mu_run_options_defaults().memory;
    o.memory.mode = MU_MEMORY_CHECKPOINT;
    o.task.mcp_config = "{\"name\":\"local\",\"argv\":[\"false\"],\"cwd\":\".\"}";
    CHECK(mu_submission_open(&o, &p, &owner) && !t.launches && !t.calls);
    CHECK(!mu_submission_close(&owner) && !owner);
    o.memory = mu_run_options_defaults().memory;
    CHECK(!mu_submission_open(&o, &p, &owner) && mu_submission_result(owner)->scope.evidence);
    CHECK(mu_submission_run(owner, &model, NULL) && t.launches == 1 && !t.calls && !mu_submission_result(owner)->dispatched);
    CHECK(!mu_submission_close(&owner));
    o.task.mcp_config = NULL;
    t.cancel = 1;
    CHECK(mu_submission_open(&o, &p, &owner) && !t.calls && mu_submission_result(owner)->cancelled);
    CHECK(!mu_submission_close(&owner));
    t.cancel = 0;
    o.memory = (mu_memory_options_t){.mode=MU_MEMORY_KEEP};
    if (store) { CHECK(mkdtemp(journal)); o.directory = journal; }
#ifndef MU_WITH_STORE
    if (store) {
        CHECK(mu_submission_open(&o, &p, &owner) && !t.calls && !mu_submission_close(&owner));
        CHECK(!rmdir(journal) && !unlink(path) && !rmdir(root));
        return;
    }
#endif
    if (limit > 1) {
        CHECK(snprintf(reference,sizeof(reference),"%s/ref",root) > 0);
        put(reference,"new\n");
        o.actual = "sample.txt"; o.reference = "ref";
    }
    CHECK(!mu_submission_open(&o, &p, &owner));
    CHECK(!mu_submission_run(owner, &model, NULL));
    r = mu_submission_result(owner);
    CHECK(r->dispatched && r->api == MU_OK && !r->settlement && r->session.has_main && !r->preview);
    CHECK(r->http == calls(&t) && r->receipt->budget.charged == calls(&t));
    CHECK(!mu_submission_can_review(owner, 1, 0) && !mu_submission_can_review(owner, 0, 500));
    if (store && failing) {
        CHECK(!r->ready && r->archive_error && !r->pending_unknown && r->pending.run == 1 && r->pending.request == 2 &&
              r->pending.published && r->pending.blocked_request == 6 && t.calls == 3 && t.approvals == 2);
    } else if (deny) CHECK(!r->ready && r->session.main.finish == MU_REFUSED && t.calls == 4 && t.approvals == 2);
    else if (limit < 5) CHECK(!r->ready && r->session.error == MU_SESSION_BUDGET && calls(&t) == limit);
    else CHECK(r->ready && !r->pending.run && r->session.main.finish == MU_COMPLETED && t.calls == 5 && t.approvals == 3);
    if (o.actual) {
        CHECK(r->comparison.current == (r->ready ? MU_CHECK_PASS : MU_CHECK_FAIL));
        CHECK(r->comparison.tested && r->comparison.tested > r->comparison.version);
        if (r->ready) CHECK(r->comparison.run == 1 && r->comparison.request == 6 && r->comparison.version &&
                            r->report && strstr(r->report,"matches_version="));
        else CHECK(!r->comparison.version);
        CHECK(!unlink(reference));
    } else CHECK(!r->comparison.tested && r->comparison.current == MU_CHECK_UNKNOWN);
    f = fopen(path, "r");
    CHECK(f && fgets(value, sizeof(value), f) && !strcmp(value, r->ready ? "new\n" : "old\n") && !fclose(f));
    CHECK(mu_submission_run(owner, &model, NULL) && mu_submission_accept(owner, value, sizeof(value)));
    CHECK(!mu_submission_close(&owner) && !owner && !unlink(path) && !rmdir(root));
    if (store) {
        CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", journal) > 0 && !unlink(path) && !rmdir(journal));
    }
}
int main(void)
{
    execution_scopes();
    correlations();
    trial(0,1,0,7);
    trial(0,1,1,7);
    trial(0,1,0,1);
    trial(1,1,0,7);
    trial(1,0,0,7);
    return 0;
}
