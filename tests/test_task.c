#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "task.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct {
    int round, approvals, completed;
    mu_action_t actions[8];
} probe_t;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void put(const char *file, const char *value)
{
    FILE *f = fopen(file, "wb");
    CHECK(f && fputs(value, f) >= 0 && fclose(f) == 0);
}

static int open_probe(void *context, void **state) { *state = context; return 0; }
static int ok(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }

static const mu_record_t *from_end(const mu_context_t *context, size_t n, mu_action_status_t expected)
{
    const mu_record_t *r;
    CHECK(n && context->count >= n);
    r = context->records + context->count - n;
    CHECK(r->kind == MU_RECORD_OBSERVATION && r->data.observation.status == expected);
    return r;
}
static void expect_rules(const mu_context_t *context, size_t offset, size_t count, const char *last)
{
    mu_bytes_t raw = from_end(context, offset, MU_ACTION_ERROR)->data.observation.output;
    mu_json_t json = {0};
    yyjson_val *rules, *entry;
    CHECK(mu_json_read(&json, raw.data, raw.size, MU_LOCAL_OUTPUT_CAP));
    rules = yyjson_obj_get(yyjson_doc_get_root(json.doc), "directory_rules");
    CHECK(yyjson_arr_size(rules) == count);
    if (count > 1) CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get_first(rules), "source"), "a/AGENTS.md"));
    if (count) {
        entry = yyjson_arr_get_last(rules);
        CHECK(yyjson_equals_str(yyjson_obj_get(entry, "source"), "a/b/AGENTS.md"));
        CHECK(yyjson_equals_str(yyjson_obj_get(entry, "content"), last));
    }
    mu_json_close(&json);
}
static int plan_actions(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                        const mu_request_t *r, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    probe_t *p = state;
    const mu_context_t *ctx = input->context;
    mu_action_t read = {1, bytes("read_file"), bytes("{\"path\":\"a/b/new\",\"offset\":0,\"length\":20}")};
    mu_action_t write = {2, bytes("write_file"), bytes("{\"path\":\"a/b/new\",\"content\":\"good\",\"overwrite\":false}")};
    (void)cancel; (void)tools; (void)count;
    *out = (mu_model_output_t){.request_id=r->id,.decision={MU_DECISION_ACTIONS, p->actions, 1}};
    switch (p->round++) {
    case 0:
        p->actions[0] = write;
        break;
    case 1:
        CHECK(!p->approvals);
        (void)from_end(ctx, 1, MU_ACTION_DENIED);
        p->actions[0] = read; p->actions[1] = write;
        out->decision.count = 2;
        break;
    case 2:
        CHECK(!p->approvals);
        expect_rules(ctx, 2, 2, "nearest");
        (void)from_end(ctx, 1, MU_ACTION_DENIED);
        p->actions[0] = write;
        break;
    case 3:
        CHECK(p->approvals == 1 && access("a/b/new", F_OK));
        (void)from_end(ctx, 1, MU_ACTION_DENIED);
        p->actions[0] = read;
        break;
    case 4:
        expect_rules(ctx, 1, 1, "changed during approval");
        p->actions[0] = read; p->actions[1] = write;
        out->decision.count = 2;
        break;
    case 5:
        expect_rules(ctx, 2, 0, NULL);
        (void)from_end(ctx, 1, MU_ACTION_OK);
        CHECK(p->approvals == 2);
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes("checked");
        p->completed = 1;
        break;
    default: CHECK(0);
    }
    return 0;
}

static int violate(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *r, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    static const char *names[] = {"write_file", "edit_file", "run_process", "start_process", "send_job_input",
                                  "mcp_local_send", "delegate", "unknown_tool"};
    static const char *args[] = {"{\"path\":\"forbidden\",\"content\":\"BAD\",\"overwrite\":false}",
        "{\"path\":\"AGENTS.md\",\"old_text\":\"root\",\"new_text\":\"BAD\"}",
        "{\"argv\":[\"touch\",\"forbidden\"],\"cwd\":\".\"}",
        "{\"argv\":[\"touch\",\"forbidden\"],\"cwd\":\".\",\"pty\":false}",
        "{\"job\":\"1111111111111111\",\"text\":\"BAD\",\"eof\":true}", "{}", "{}", "{}"};
    probe_t *p = state;
    size_t i;
    (void)cancel;
    CHECK(count == 1 && tools[0].name.size == 9 && !memcmp(tools[0].name.data, "read_file", 9));
    *out = (mu_model_output_t){.request_id=r->id};
    if (!p->round++) {
        for (i = 0; i < 8; ++i) p->actions[i] = (mu_action_t){i+1,bytes(names[i]),bytes(args[i])};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, p->actions, 8};
    } else {
        for (i = 0; i < 8; ++i) (void)from_end(input->context, i + 1, MU_ACTION_ERROR);
        CHECK(!p->approvals && access("forbidden", F_OK));
        out->decision = (mu_decision_t){.kind=MU_DECISION_COMPLETE};
        out->text = bytes("No effects were available");
        p->completed = 1;
    }
    return 0;
}

static mu_host_authorization_t approve(void *owner, const mu_request_t *r)
{
    probe_t *p = owner;
    if (mu_local_is_reader(r->data.action.action.name)) return MU_HOST_AUTH_ALLOW;
    if (!p->approvals++) put("a/b/AGENTS.md", "changed during approval");
    return MU_HOST_AUTH_ALLOW;
}

static void exercise(mu_task_options_t *options, const mu_model_adapter_t *model, probe_t *probe)
{
    mu_host_storage_t storage = {0};
    mu_host_session_t session = {0};
    mu_host_result_t result;
    mu_host_config_t config = mu_task_host_config(32);
    mu_task_t *task;
    const char *error;
    config.authorization_context = probe;
    config.authorize_request = approve;
    CHECK(mu_task_storage_init(&storage, &config.kernel));
    CHECK(mu_host_session_init(&session, model, &storage) == MU_OK);
    CHECK(mu_task_open_turn(options, (mu_turn_input_t){.text="check"}, &config, &task, &error) == MU_CONTEXT_OK);
    CHECK(mu_task_run_session(task, &session, &result) == MU_OK);
    CHECK(result.error == MU_HOST_NO_ERROR && result.has_finish && result.finish == MU_COMPLETED && probe->completed);
    CHECK(!mu_task_close(task) && !mu_host_session_close(&session));
    mu_task_storage_close(&storage);
}

static void boundaries(const char *root)
{
    mu_local_selection_t s = {.config={root, 5000}, .directory_rules=1, .root_rules="root"};
    mu_tool_adapter_t t;
    struct stat st;
    mu_workspace_id_t id;
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    char *large;
    void *owner;
    CHECK(!stat(".", &st));
    id = (mu_workspace_id_t){st.st_dev, st.st_ino};
    s.expected = &id;
    t = mu_local_select(&s, (mu_local_scope_t){.write=1, .exec=1});
    CHECK(t.guard && !t.open(t.configuration, &owner));
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("run_process"),bytes("{\"argv\":[\"true\"],\"cwd\":\"a/b\"}")};
    CHECK(t.guard(owner, &r, &cancel).size);
    CHECK(!unlink("a/b/AGENTS.md") && !unlink("a/AGENTS.md"));
    CHECK(!t.guard(owner, &r, &cancel).size);
    CHECK(!unlink("AGENTS.md") && t.guard(owner, &r, &cancel).size);
    put("AGENTS.md", "root");
    CHECK(!symlink("../AGENTS.md", "a/AGENTS.md") && t.guard(owner, &r, &cancel).size);
    CHECK(!unlink("a/AGENTS.md"));
    large = malloc(16385);
    CHECK(large);
    memset(large, 'x', 16384); large[16384] = 0;
    put("a/AGENTS.md", large);
    put("a/b/AGENTS.md", "one too many");
    free(large);
    r.data.action.action = (mu_action_t){1,bytes("read_file"),bytes("{\"path\":\"a/b/new\",\"offset\":0,\"length\":2}")};
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(!unlink("a/b/AGENTS.md"));
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK && out.output.size > 16384);
    CHECK(!unlink("a/AGENTS.md"));
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    {
        mu_json_t doc = {0};
        yyjson_val *entry;
        CHECK(mu_json_read(&doc, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        entry = yyjson_arr_get_first(yyjson_obj_get(yyjson_doc_get_root(doc.doc), "directory_rules"));
        CHECK(yyjson_is_null(yyjson_obj_get(entry, "content")));
        mu_json_close(&doc);
    }
    CHECK(!t.close(owner));
}

static void decision_limits(void)
{
    mu_decision_memory_t memory = {0};
    mu_session_config_t session = {.host = mu_task_host_config(8), .model_requests = 4};
    mu_task_decision_config(&session, &memory);
    CHECK(session.decision == &memory && memory.detail_bytes == 8192);
    CHECK(session.summary_bytes == 65536 && session.summary_input_bytes == MU_TASK_BYTES);
    CHECK(session.host.kernel.max_steps == 8 && session.model_requests == 4);
    /* USER and eight pending proposals leave 119 slots for completed steps. */
    session.host.kernel.max_steps = 59;
    mu_task_decision_config(&session, &memory);
    CHECK(session.summary_input_bytes == MU_TASK_BYTES);
    session.host.kernel.max_steps = 60;
    mu_task_decision_config(&session, &memory);
    CHECK(session.summary_input_bytes == 2 * MU_TASK_BYTES);
    session.host.kernel.max_steps = (size_t)-1;
    mu_task_decision_config(&session, &memory);
    CHECK(session.summary_input_bytes == 8u * 1024u * 1024u);
    CHECK(session.host.kernel.max_steps == (size_t)-1 && session.model_requests == 4);
}

static void handoff_instructions(void)
{
    const mu_memory_mode_t modes[] = {
        MU_MEMORY_KEEP, MU_MEMORY_WINDOW, MU_MEMORY_SUMMARY,
        MU_MEMORY_ADAPTIVE, MU_MEMORY_DECISION, MU_MEMORY_CHECKPOINT
    };
    size_t i;
    for (i = 0; i < sizeof(modes) / sizeof(modes[0]); ++i) {
        mu_run_options_t cli = {0};
        const char *text;
        cli.memory.mode = modes[i];
        cli.task.scope.write = 1;
        text = mu_task_run_policy(&cli);
        CHECK(!strcmp(text, mu_task_policy(&cli.memory)));
        CHECK(strstr(text, "If paths are unknown") && strstr(text, "after the last change"));
        CHECK(strstr(text, "test or check script named by the project") &&
              strstr(text, "distinctive word") && strstr(text, "short search_text literal"));
        cli.parent = 1;
        text = mu_task_run_policy(&cli);
        CHECK(!strstr(text, "If paths are unknown") && strstr(text, "If the evidence answers the task"));
        CHECK(strstr(text, "verify current state") && strstr(text, "Host approval"));
        CHECK((strstr(text, "read_evidence") != NULL) ==
              (modes[i] == MU_MEMORY_CHECKPOINT || modes[i] == MU_MEMORY_DECISION));
        CHECK((strstr(text, "mu_progress") != NULL) == (modes[i] == MU_MEMORY_ADAPTIVE));
        cli.task.scope.write = 0;
        CHECK(!strcmp(text, mu_task_run_policy(&cli)));
        cli.task.plan = 1;
        CHECK(!strcmp(mu_task_run_policy(&cli), mu_task_plan_policy()));
    }
}

static void instructions(void)
{
    mu_turn_input_t input = {0};
    mu_memory_options_t memory = {.mode = MU_MEMORY_DECISION, .keep_groups = 2};
    const char *turn = mu_task_turn_policy(input, 0);
    const char *policy = mu_task_policy(NULL);
    const char *child = mu_task_child_policy();
    const char *run = mu_task_policy(&memory);
    CHECK(strstr(run, "read_evidence") && strstr(run, "Continue from the last observation"));
    CHECK(strstr(run, "if authorized") && strstr(run, "after the last change"));
    CHECK(strstr(run, "If paths are unknown") && strstr(run, "returned paths"));
    CHECK(strstr(run, "In edit_file") && !strstr(mu_task_plan_policy(), "In edit_file"));
    CHECK(!strstr(child, "In edit_file") && !strstr(policy, "In edit_file") && !strstr(turn, "In edit_file"));
    memory = (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 8, 2};
    CHECK(!strcmp(run, mu_task_policy(&memory)));
    CHECK(strstr(policy, "directory_rules") && strstr(policy, "Host approval"));
    CHECK(!strstr(policy, "skills.") && !strstr(policy, "plan") && !strstr(policy, "assignment"));
    CHECK(strstr(child, "assignment") && strstr(child, "Never delegate"));
    CHECK(strstr(turn, "steering=true") && !strstr(turn, "handoff") && !strstr(turn, "accepted plan"));
    CHECK(strstr(mu_task_turn_policy(input, 1), "accepted plan"));
    input.source = MU_INPUT_HANDOFF;
    CHECK(strstr(mu_task_turn_policy(input, 0), "handoff"));
    turn = mu_task_turn_policy(input, 1);
    CHECK(strstr(turn, "handoff") && strstr(turn, "accepted plan"));
}

int main(void)
{
    char saved[4096], root[] = MU_TEST_TMP "/mu-task-XXXXXX";
    probe_t probe = {0};
    mu_task_options_t o = mu_task_options_defaults();
    mu_model_adapter_t m = {.configuration=&probe, .max_actions=3, .max_bytes=1024, .open=open_probe,
        .prepare=plan_actions, .commit=ok, .discard=discard, .close=ok};
    instructions();
    handoff_instructions();
    decision_limits();
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(root) && !chdir(root));
    CHECK(!mkdir("a",0700) && !mkdir("a/b",0700));
    put("AGENTS.md", "root");
    put("a/AGENTS.md", "outer");
    put("a/b/AGENTS.md", "nearest");
    o.workspace = root;
    o.allow_read = o.scope.write = 1;
    exercise(&o, &m, &probe);
    CHECK(!access("a/b/new", F_OK));
    boundaries(root);
    probe = (probe_t){0};
    o.scope.exec = o.jobs = o.plan = 1;
    m.max_actions = 8; m.prepare = violate;
    exercise(&o, &m, &probe);
    {
        char *argv[] = {"--model","m","--workspace",root,"--allow-read","--allow-write","--allow-exec",
                        "--jobs","--requests","4","--plan","--","do not dispatch"};
        mu_run_options_t run;
        CHECK(mu_task_options_parse((int)(sizeof(argv)/sizeof(*argv)), argv, &run));
        CHECK(run.task.plan && !run.task.scope.write && !run.task.scope.exec && !run.task.jobs);
    }
    CHECK(!unlink("AGENTS.md") && !unlink("a/b/new") && !rmdir("a/b") && !rmdir("a"));
    CHECK(!chdir(saved) && !rmdir(root));
    return 0;
}
