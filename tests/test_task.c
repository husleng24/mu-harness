#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "options.h"
#include "task_resources.h"
#include "workspace/changes.h"
#include "actions/jobs.h"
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
static void first_selection(void *context, size_t first, int full_prefix)
{
    int *seen = context;
    CHECK(!*seen && first == SIZE_MAX && full_prefix);
    *seen = 1;
}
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
    static const char *names[] = {"write_file", "apply_edits", "bash", "start_process", "send_job_input",
                                  "mcp_local_send", "delegate", "unknown_tool"};
    static const char *args[] = {"{\"path\":\"forbidden\",\"content\":\"BAD\",\"overwrite\":false}",
        "{\"path\":\"AGENTS.md\",\"edits\":[{\"old_text\":\"root\",\"new_text\":\"BAD\"}]}",
        "{\"command\":\"touch forbidden\",\"cwd\":\".\"}",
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

static int cancelled(void *state) { (void)state; return 1; }

typedef enum { CANCEL_AT_REVIEW, USER_SAVE, SAVE_AFTER_REVIEW } save_time_t;
typedef struct {
    save_time_t when;
    mu_action_t action;
    int models, approvals, attempts, stop;
} writer_t;

static int propose_overwrite(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
    const mu_request_t *r, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    writer_t *w = state;
    (void)tools; (void)count; (void)cancel;
    *out = (mu_model_output_t){.request_id=r->id};
    if (!w->models++) {
        w->action = (mu_action_t){1,bytes("write_file"),bytes("{\"path\":\"note\",\"content\":\"mine\",\"overwrite\":true}")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &w->action, 1};
    } else {
        CHECK(w->models == 2 && w->when != CANCEL_AT_REVIEW);
        (void)from_end(input->context, 1, w->when == USER_SAVE ? MU_ACTION_DENIED : MU_ACTION_ERROR);
        out->decision = (mu_decision_t){.kind=MU_DECISION_COMPLETE};
        out->text = bytes("no change");
    }
    return 0;
}
static mu_host_authorization_t approve_overwrite(void *state, const mu_request_t *r)
{
    writer_t *w = state;
    CHECK(r->id == 2 && !w->approvals++);
    if (w->when == USER_SAVE) put("note", "user");
    w->stop = w->when == CANCEL_AT_REVIEW;
    return MU_HOST_AUTH_ALLOW;
}
static int after_review(void *state, const mu_journal_entry_t *entry)
{
    writer_t *w = state;
    if (entry->phase == MU_JOURNAL_ATTEMPT && entry->request->kind == MU_ACTION_REQUEST) {
        CHECK(w->when == SAVE_AFTER_REVIEW && entry->request->id == 2 && !w->attempts++);
        put("note", "user");
    }
    return 0;
}
static int should_stop(void *state) { return ((writer_t *)state)->stop; }

static void overwrite_lifecycle(const char *root)
{
    writer_t writer = {0};
    mu_local_selection_t s = {.workspace = root, .process_timeout_ms = 5000};
    mu_tool_adapter_t t = mu_local_select(&s, (mu_local_scope_t){.write=1});
    mu_model_adapter_t model = {&writer, 1, 1024, open_probe, propose_overwrite, ok, discard, ok};
    mu_host_storage_t storage = {0};
    mu_host_journal_t journal = {.context=&writer, .write=after_review};
    mu_host_config_t config = mu_task_host_config(5);
    config.authorization_context = &writer;
    config.authorize_request = approve_overwrite;
    config.cancel = (mu_cancel_t){should_stop, &writer};
    config.journal = &journal;
    CHECK(mu_task_storage_init(&storage, &config.kernel));
    for (save_time_t n = CANCEL_AT_REVIEW; n <= SAVE_AFTER_REVIEW; ++n) {
        mu_host_result_t result;
        char text[12] = {0};
        FILE *f;
        writer = (writer_t){.when=n};
        put("note", "base");
        CHECK(mu_host_run(&config, &model, &t, &storage, bytes("write"), &result) == MU_OK);
        CHECK(result.error == MU_HOST_NO_ERROR && result.has_finish);
        CHECK(result.finish == (writer.stop ? MU_CANCELLED : MU_COMPLETED));
        CHECK(writer.models == (writer.stop ? 1 : 2) && writer.approvals == 1);
        CHECK(writer.attempts == (n == SAVE_AFTER_REVIEW));
        f = fopen("note", "rb");
        CHECK(f && fread(text, 1, sizeof(text), f) == 4 && !fclose(f));
        CHECK(!strcmp(text, writer.stop ? "base" : "user") && !unlink("note"));
    }
    mu_task_storage_close(&storage);
}

static void overwrite_limits(const char *root)
{
    mu_local_selection_t s = {.workspace = root, .process_timeout_ms = 5000};
    mu_tool_adapter_t t = mu_local_select(&s, (mu_local_scope_t){.write=1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    mu_json_t json = {0};
    char *data = malloc(MU_LOCAL_FILE_CAP + 2u);
    char name[64] = "initial", previous[64], args[160];
    size_t n;
    void *owner;
    FILE *f;
    CHECK(data && t.guard && !t.open(t.configuration, &owner));
    memset(data, 'x', MU_LOCAL_FILE_CAP);
    data[MU_LOCAL_FILE_CAP] = '!';
    data[MU_LOCAL_FILE_CAP+1] = 0;
    put(name, data);
    r.data.action.action = (mu_action_t){1,bytes("write_file"),
        bytes("{\"path\":\"initial\",\"content\":\"mine\",\"overwrite\":true}")};
    CHECK(t.guard(owner, &r, &cancel).size);
    data[MU_LOCAL_FILE_CAP] = 0;
    data[MU_LOCAL_FILE_CAP-1] = '!';
    put(name, data);
    free(data);
    ++r.id;
    CHECK(!t.guard(owner, &r, &cancel).size);
    /* A fresh owner can still review an unchanged, partially read file
     * as long as there is no earlier conflict or retirement. */
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("read_file"),
        bytes("{\"path\":\"initial\",\"offset\":0,\"length\":4096}")};
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("write_file"),
        bytes("{\"path\":\"initial\",\"content\":\"mine\",\"overwrite\":true}")};
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    /* Keep the disk footprint constant. Each distinct observed path
     * consumes at least the actual range, plus its private metadata. */
    for (n = 0; n <= MU_LOCAL_VERSION_CAP / 4096u; ++n) {
        strcpy(previous, name);
        snprintf(name, sizeof(name), "item-%zu", n);
        CHECK(!rename(previous, name));
        snprintf(args, sizeof(args), "{\"path\":\"%s\",\"offset\":0,\"length\":4096}", name);
        ++r.id;
        r.data.action.action = (mu_action_t){1,bytes("read_file"),bytes(args)};
        CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    }
    /* An unknown path may be a retired conflict. A short read cannot
     * restore its eligibility. A full read across pages can. */
    snprintf(args, sizeof(args), "{\"path\":\"%s\",\"content\":\"fresh\",\"overwrite\":true}", name);
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("write_file"),bytes(args)};
    CHECK(t.guard(owner, &r, &cancel).size);
    for (n = 4096u; n < MU_LOCAL_FILE_CAP; n += 4096u) {
        snprintf(args, sizeof(args), "{\"path\":\"%s\",\"offset\":%zu,\"length\":4096}", name, n);
        ++r.id;
        r.data.action.action = (mu_action_t){1,bytes("read_file"),bytes(args)};
        CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    }
    ++r.id;
    snprintf(args, sizeof(args), "{\"path\":\"%s\",\"content\":\"fresh\",\"overwrite\":true}", name);
    r.data.action.action = (mu_action_t){1,bytes("write_file"),bytes(args)};
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    CHECK(!rename(name, "item-0"));
    ++r.id;
    r.data.action.action.arguments = bytes("{\"path\":\"item-0\",\"content\":\"stale\",\"overwrite\":true}");
    CHECK(t.guard(owner, &r, &cancel).size);
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("read_file"),
        bytes("{\"path\":\"item-0\",\"offset\":0,\"length\":4096}")};
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("apply_edits"),
        bytes("{\"path\":\"item-0\",\"edits\":[{\"old_text\":\"!\",\"new_text\":\"?\"}]}")};
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "error"), "none"));
    CHECK(yyjson_is_true(yyjson_obj_get(yyjson_doc_get_root(json.doc), "applied")));
    mu_json_close(&json);
    f = fopen("item-0","rb");
    CHECK(f && !fseek(f, -1, SEEK_END) && fgetc(f) == '?' && !fclose(f));
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("write_file"),
        bytes("{\"path\":\"item-0\",\"content\":\"fresh\",\"overwrite\":true}")};
    CHECK(t.guard(owner, &r, &cancel).size);
    for (n = 0; n < MU_LOCAL_FILE_CAP; n += 4096u) {
        snprintf(args, sizeof(args), "{\"path\":\"item-0\",\"offset\":%zu,\"length\":4096}", n);
        ++r.id;
        r.data.action.action = (mu_action_t){1,bytes("read_file"),bytes(args)};
        CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    }
    ++r.id;
    r.data.action.action = (mu_action_t){1,bytes("write_file"),
        bytes("{\"path\":\"item-0\",\"content\":\"fresh\",\"overwrite\":true}")};
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(!unlink("item-0") && !t.close(owner));
}

static void observe_target(mu_tool_adapter_t *t, void *owner, mu_request_t *r, mu_action_status_t status)
{
    mu_action_t write = r->data.action.action;
    mu_tool_output_t out;
    ++r->id;
    ++r->data.action.model_request_id;
    r->data.action.action = (mu_action_t){1,bytes("read_file"),
        bytes("{\"path\":\"dir/target\",\"offset\":0,\"length\":4096}")};
    CHECK(!t->execute(owner, r, &(mu_cancel_t){0}, &out) && out.status == status);
    r->data.action.action = write;
    ++r->id;
    ++r->data.action.model_request_id;
}

/* The two guard calls straddle authorization. Mutate the actual directory
 * between them and after the second call, before dispatch. */
static void overwrite_review(const char *root)
{
    mu_local_selection_t s = {.workspace = root, .process_timeout_ms = 5000};
    mu_tool_adapter_t t = mu_local_select(&s, (mu_local_scope_t){.write=1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    void *owner;
    char text[16] = {0};
    FILE *f;
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("write_file"),
        bytes("{\"path\":\"dir/target\",\"content\":\"mine\",\"overwrite\":true}")};
    CHECK(t.guard && !t.open(t.configuration, &owner));
    CHECK(!mkdir("dir",0700) && !t.validate(owner, &r.data.action.action));
    CHECK(!t.guard(owner, &r, &cancel).size);
    CHECK(!rename("dir", "previous") && !mkdir("dir",0700));
    CHECK(t.guard(owner, &r, &cancel).size && !rmdir("previous"));
    ++r.id;
    CHECK(!t.guard(owner, &r, &cancel).size);
    put("dir/target", "other");
    CHECK(t.guard(owner, &r, &cancel).size);
    ++r.id;
    CHECK(t.guard(owner, &r, &cancel).size);
    observe_target(&t, owner, &r, MU_ACTION_OK);
    CHECK(!t.guard(owner, &r, &cancel).size);
    CHECK(!chmod("dir/target", 0600) && !chmod("dir/target", 0640));
    CHECK(t.guard(owner, &r, &cancel).size);
    observe_target(&t, owner, &r, MU_ACTION_OK);
    CHECK(!t.guard(owner, &r, &cancel).size);
    CHECK(!unlink("dir/target") && t.guard(owner, &r, &cancel).size);
    ++r.id;
    CHECK(!symlink("../AGENTS.md", "dir/target"));
    CHECK(t.guard(owner, &r, &cancel).size && !unlink("dir/target"));
    observe_target(&t, owner, &r, MU_ACTION_ERROR);
    for (int mismatch = 0; mismatch < 3; ++mismatch) {
        mu_request_t other;
        ++r.id;
        CHECK(!t.guard(owner, &r, &cancel).size);
        other = r;
        if (mismatch == 0) ++other.data.action.model_request_id;
        if (mismatch == 1) ++other.data.action.action.id;
        if (mismatch == 2) other.data.action.action.arguments =
            bytes("{\"path\":\"dir/target\",\"content\":\"edit\",\"overwrite\":true}");
        CHECK(t.guard(owner, &other, &cancel).size);
        CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
        CHECK(access("dir/target", F_OK) != 0);
    }
    ++r.id;
    put("dir/target", "start");
    observe_target(&t, owner, &r, MU_ACTION_OK);
    CHECK(!t.guard(owner, &r, &cancel).size);
    CHECK(t.guard(owner, &r, &(mu_cancel_t){cancelled, NULL}).size);
    ++r.id;
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    put("dir/target", "later");
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(out.request_id == r.id && out.output.size > 0);
    f = fopen("dir/target", "rb");
    CHECK(f && fread(text, 1, sizeof(text), f) == 5 && !fclose(f) && !strcmp(text, "later"));
    ++r.id;
    CHECK(t.guard(owner, &r, &cancel).size);
    observe_target(&t, owner, &r, MU_ACTION_OK);
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    ++r.id;
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(!t.close(owner));
    t = mu_local_select(&s, (mu_local_scope_t){.exec=1});
    CHECK(!t.open(t.configuration, &owner));
    CHECK(!unlink("dir/target") && !rmdir("dir"));
    CHECK(!t.guard || !t.guard(owner, &r, &cancel).size);
    CHECK(!t.close(owner));
}

static void task_resources(const char *root)
{
    const char *error;
    mu_task_resources_t resources = {0};
    mu_task_options_t o = mu_task_options_defaults();
    mu_host_config_t config = mu_task_host_config(o.steps);
    mu_task_t *task;
    mu_receipt_t receipt = {0};
    struct stat st;
    mu_workspace_id_t id;
    CHECK(!stat(root, &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    o.workspace = root; o.workspace_id = &id; o.text = "inspect";
    o.receipt = &receipt; o.jobs = o.capture = 1;
    o.mcp_config = "not valid JSON";
    CHECK(mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(!resources.changes && !resources.jobs && !resources.mcp);
    o.allow_read = 1;
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(resources.changes && o.scope.changes == resources.changes && !o.scope.jobs && !o.scope.mcp);
    CHECK(!mu_changes_track(resources.changes, "AGENTS.md"));

    /* Failed expansion must neither publish a provisional job owner nor
     * invalidate the report already in use by the workbench. */
    o.scope.exec = 1;
    CHECK(mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(!resources.jobs && !resources.mcp && !o.scope.jobs && !o.scope.mcp);
    CHECK(resources.changes == o.scope.changes && !mu_changes_track(resources.changes, "AGENTS.md"));
    o.mcp_config = "{\"name\":\"local\",\"argv\":[\"false\"],\"cwd\":\".\"}";
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(resources.mcp && resources.jobs && o.scope.mcp == resources.mcp && o.scope.jobs == resources.jobs);
    CHECK(mu_task_open_turn(&o, (mu_turn_input_t){.text=o.text}, &config, &task, &error) == MU_CONTEXT_OK);
    CHECK(!mu_task_changes(task) && !mu_task_jobs(task) && !mu_task_mcp(task));
    CHECK(!mu_task_close(task));
    o.candidate.output = "result";
    CHECK(mu_task_open_turn(&o, (mu_turn_input_t){.text=o.text}, &config, &task, &error) == MU_CONTEXT_ERROR);
    CHECK(!task && strstr(error, "one-shot"));
    CHECK(mu_task_open(&o, &config, &task, &error) == MU_CONTEXT_ERROR && !task && strstr(error, "Incompatible"));
    CHECK(o.scope.mcp == resources.mcp && o.scope.jobs == resources.jobs);
    o.candidate.output = NULL;
    o.scope.exec = 0;
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(!o.scope.jobs && !o.scope.mcp && resources.jobs && resources.mcp);
    CHECK(!mu_task_resources_record(resources.mcp, resources.jobs, &receipt));
    CHECK(!receipt.live && strstr(receipt.resources, "MCP local stopped"));
    CHECK(!mu_task_resources_close(&resources) && !resources.jobs && !resources.mcp && !resources.changes);

    /* Inspection can bind logs before the operator enables jobs. The
     * background capability must not leak through a failed expansion. */
    o.scope = (mu_local_scope_t){.exec=1};
    o.jobs = 0;
    o.mcp_config = NULL;
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope));
    CHECK(resources.jobs && o.scope.jobs == resources.jobs && !mu_jobs_background(resources.jobs));
    CHECK(mu_local_request(bytes("read_job"), o.scope) == MU_LOCAL_LOG);
    CHECK(mu_local_request(bytes("start_process"), o.scope) == MU_LOCAL_UNAVAILABLE);
    o.jobs = 1;
    o.mcp_config = "{";
    CHECK(mu_task_resources_bind(&resources, &o, &id, &o.scope) && !mu_jobs_background(resources.jobs));
    o.mcp_config = "{\"name\":\"local\",\"argv\":[\"false\"],\"cwd\":\".\"}";
    CHECK(mu_task_open(&o, &config, &task, &error) == MU_CONTEXT_ERROR && !task);
    CHECK(!mu_jobs_background(resources.jobs)); /* Cannot upgrade a borrowed log owner. */
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope) && mu_jobs_background(resources.jobs));
    CHECK(mu_local_request(bytes("start_process"), o.scope) == MU_LOCAL_START);
    o.jobs = 0;
    CHECK(!mu_task_resources_bind(&resources, &o, &id, &o.scope) && !o.scope.jobs && mu_jobs_background(resources.jobs));
    CHECK(mu_local_request(bytes("start_process"), o.scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(!mu_task_resources_close(&resources));
    o.jobs = 1;

    /* A one-shot CLI task instead owns all three resources itself. */
    o.scope = (mu_local_scope_t){.exec=1};
    CHECK(mu_task_open(&o, &config, &task, &error) == MU_CONTEXT_OK);
    CHECK(mu_task_changes(task) && mu_task_jobs(task) && mu_task_mcp(task));
    CHECK(mu_task_settlement(task));
    CHECK(mu_task_start_service(task) && !receipt.live);
    CHECK(strstr(mu_task_start_service(task), "No pending"));
    {
        char text[512];
        int complete = 1;
        CHECK(mu_task_inspect(task, 0, text, sizeof(text), &complete) && !complete);
        CHECK(mu_task_require(task, NULL, "new", "AGENTS.md", 1)); /* No write grant. */
        CHECK(!mu_task_require(task, NULL, "new", "AGENTS.md", 0));
        CHECK(mu_task_require(task, NULL, "other", "AGENTS.md", 0));
    }
    CHECK(!mu_task_close(task));

    /* No CLI or cleanup callback: the one-shot owner must settle its own
     * processes even when the first model dispatch cannot be funded. */
    {
        mu_memory_options_t memory = {0};
        int selected = 0;
        mu_session_config_t session = {.host=config, .policy=mu_memory_policy(&memory),
            .selected=first_selection, .selection_context=&selected};
        mu_session_result_t result;
        probe_t probe = {0};
        mu_model_adapter_t model = {&probe, 8, 4096, open_probe, violate, ok, discard, ok};
        const char *argv[] = {"sleep", "30", NULL};
        char handle[MU_JOB_HANDLE];
        mu_job_status_t status;
        o.mcp_config = NULL;
        CHECK(mu_task_open(&o, &config, &task, &error) == MU_CONTEXT_OK);
        CHECK(!mu_jobs_launch(mu_task_jobs(task), ".", argv, 0, &config.cancel, handle));
        /* An unchanged task may attach a journal, not swap the policy that
         * admitted its environment. Rejections must not consume the Run. */
        session.host.authorize_request = approve;
        CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_INVALID_ARGUMENT);
        session.host = config;
        session.host.cancel.requested = cancelled;
        CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_INVALID_ARGUMENT);
        session.host = config;
        ++session.host.kernel.max_steps;
        CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_INVALID_ARGUMENT);
        CHECK(!mu_jobs_status(mu_task_jobs(task), handle, &status) && !status.done && !probe.round);
        CHECK(!selected);
        session.host = config;
        CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_OK);
        CHECK(selected && !probe.round && result.error == MU_SESSION_BUDGET);
        CHECK(!mu_jobs_status(mu_task_jobs(task), handle, &status) && status.done && status.stopped);
        CHECK(!mu_task_settlement(task) && !receipt.live && strstr(receipt.resources, handle));
        CHECK(!mu_task_close(task));
    }
}

static void boundaries(const char *root)
{
    mu_local_selection_t s = {.workspace = root, .process_timeout_ms = 5000, .directory_rules=1, .root_rules="root"};
    mu_tool_adapter_t t;
    struct stat st;
    mu_workspace_id_t id;
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    char *large;
    void *owner;
    CHECK(!stat(".", &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    s.expected = &id;
    s.env = mu_env_open(&(mu_env_config_t){.workspace=root, .identity=&id});
    CHECK(s.env);
    t = mu_local_select(&s, (mu_local_scope_t){.write=1});
    CHECK(t.open(t.configuration, &owner) && !owner);
    t = mu_local_select(&s, (mu_local_scope_t){0});
    CHECK(!t.open(t.configuration, &owner) && !t.close(owner));
    CHECK(mu_env_matches(s.env, &(mu_env_config_t){.workspace=root, .identity=&id}));
    CHECK(!mu_env_close(s.env));
    s.env = NULL;
    t = mu_local_select(&s, (mu_local_scope_t){.write=1,.exec=1});
    CHECK(t.guard && !t.open(t.configuration, &owner));
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("bash"),bytes("{\"command\":\"true\",\"cwd\":\"a/b\"}")};
    CHECK(!t.validate(owner, &r.data.action.action) && t.guard(owner, &r, &cancel).size);
    r.data.action.action = (mu_action_t){1,bytes("apply_edits"),
        bytes("{\"path\":\"a/b/new\",\"edits\":[{\"old_text\":\"abc\",\"new_text\":\"def\"}]}")};
    CHECK(!t.validate(owner, &r.data.action.action) && t.guard(owner, &r, &cancel).size);
    r.data.action.action = (mu_action_t){1,bytes("bash"),bytes("{\"command\":\"true\",\"cwd\":\"a/b\"}")};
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

static void instructions(void)
{
    mu_turn_input_t input = {0};
    mu_memory_options_t memory = {.mode = MU_MEMORY_DECISION, .keep_groups = 2};
    const char *turn = mu_task_turn_policy(input, 0);
    const char *policy = mu_task_policy(NULL);
    const char *child = mu_task_child_policy();
    const char *run = mu_task_policy(&memory);
    CHECK(strstr(run, "read_evidence") && strstr(run, "Continue from the last observation"));
    memory = (mu_memory_options_t){MU_MEMORY_CHECKPOINT, 8, 2};
    CHECK(!strcmp(run, mu_task_policy(&memory)));
    memory = (mu_memory_options_t){MU_MEMORY_CAPACITY, 0, 2};
    CHECK(!strcmp(run, mu_task_policy(&memory)));
    memory = (mu_memory_options_t){.mode=MU_MEMORY_NATIVE};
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
    decision_limits();
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(root) && !chdir(root));
    CHECK(!mkdir("a",0700) && !mkdir("a/b",0700));
    put("AGENTS.md", "root");
    task_resources(root);
    overwrite_review(root);
    overwrite_lifecycle(root);
    overwrite_limits(root);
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
        argv[7] = "--coding-tools";
        CHECK(!mu_task_options_parse((int)(sizeof(argv)/sizeof(*argv)), argv, &run));
    }
    CHECK(!unlink("AGENTS.md") && !unlink("a/b/new") && !rmdir("a/b") && !rmdir("a"));
    CHECK(!chdir(saved) && !rmdir(root));
    return 0;
}
