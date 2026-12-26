#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "submission.h"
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
static void put(const char *path, const char *value)
{
    FILE *f = fopen(path, "w");
    CHECK(f && fputs(value, f) >= 0 && !fclose(f));
}
static void trial(int store, int failing, int deny, size_t limit)
{
    char root[] = MU_TEST_TMP "/mu-submission-XXXXXX", journal[] = MU_TEST_TMP "/mu-submit-journal-XXXXXX";
    char path[256], value[16];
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
    CHECK(!mu_submission_open(&o, &p, &owner));
    CHECK(!mu_submission_run(owner, &model, NULL));
    r = mu_submission_result(owner);
    CHECK(r->dispatched && r->api == MU_OK && !r->settlement && r->session.has_main && !r->preview);
    CHECK(r->http == calls(&t) && r->receipt->budget.charged == calls(&t));
    if (store && failing) {
        CHECK(!r->ready && r->archive_error && !r->pending_unknown && r->pending.run == 1 && r->pending.request == 2 &&
              r->pending.published && r->pending.blocked_request == 6 && t.calls == 3 && t.approvals == 2);
    } else if (deny) CHECK(!r->ready && r->session.main.finish == MU_REFUSED && t.calls == 4 && t.approvals == 2);
    else if (limit < 5) CHECK(!r->ready && r->session.error == MU_SESSION_BUDGET && calls(&t) == limit);
    else CHECK(r->ready && !r->pending.run && r->session.main.finish == MU_COMPLETED && t.calls == 5 && t.approvals == 3);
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
    trial(0,1,0,7);
    trial(0,1,1,7);
    trial(0,1,0,1);
    trial(1,1,0,7);
    trial(1,0,0,7);
    return 0;
}
