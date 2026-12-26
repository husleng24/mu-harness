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
    o.workspace = root; o.allow_read = o.scope.exec = 1;
    host.authorize = approve; host.authorization_context = &p;
    s = mu_conversation_open(&o, &model, &error);
    CHECK(s && !error);
    for (i = 0; i < 2; ++i) {
        CHECK(mu_conversation_run(s, input, &host, &result, &error) == MU_CONVERSATION_RESULT);
        CHECK(!error && result.has_finish && result.finish == MU_COMPLETED && mu_conversation_ready(s));
    }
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
