#define _XOPEN_SOURCE 700
#include "check.h"
#include "conversation.h"
#include "task_resources.h"
#include "actions/jobs.h"
#include "fake_adapters.h"
#include "resume.h"
#include "shared/json.h"
#include "tui/demo.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* A deterministic output of exactly the selected byte length. Reuse the
 * offline adapter's ordinary open/commit/cleanup and application path. */
static unsigned char answer[MU_CONTEXT_ATTACHMENT_CAP];
static size_t length, calls;

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t tool_count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    (void)state; (void)tools; (void)tool_count; (void)cancel;
    CHECK(input->context->count && request->kind == MU_MODEL_REQUEST);
    ++calls;
    *out = (mu_model_output_t){0};
    out->request_id = request->id;
    out->decision.kind = MU_DECISION_COMPLETE;
    out->text = (mu_bytes_t){answer, length};
    return 0;
}

static void turn(mu_conversation_t *session, const char *text, size_t bytes)
{
    /* One model proposal, one tool and the model's reply. */
    mu_host_config_t config = mu_task_host_config(3);
    mu_host_result_t result;
    const char *error;
    length = bytes;
    CHECK(length <= sizeof(answer));
    CHECK(mu_conversation_run(session, (mu_turn_input_t){.text = text}, &config, &result, &error)
        == MU_CONVERSATION_RESULT);
    CHECK(!error && result.has_finish && result.finish == MU_COMPLETED);
}

static int reply_after_read(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t tool_count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    const mu_context_t *context = input->context;
    if (context->records[context->count - 1].kind == MU_RECORD_OBSERVATION ||
        context->records[context->count - 1].kind == MU_RECORD_STEERING)
        return prepare(state, input, tools, tool_count, request, cancel, out);
    return mu_tui_demo_model().prepare(state, input, tools, tool_count, request, cancel, out);
}

static void observation_suffix(const mu_task_options_t *options, mu_history_t *h, mu_resume_t *preview)
{
    mu_model_adapter_t model = mu_tui_demo_model();
    size_t i, exact = 0, before = calls;
    model.max_bytes = sizeof(answer);
    model.prepare = reply_after_read;
    for (i = 0; i < 3; ++i) {
        const char *error;
        mu_conversation_t *s = mu_conversation_open_saved(options, &model, h, NULL, &error);
        CHECK(s && !error);
        turn(s, "original goal", 1);
        /* Even a failed read is evidence. Calibrate the complete suffix
         * including the original goal and everything after the observation. */
        turn(s, "read absent", i ? exact + i - 1 : 1);
        turn(s, "changed after check", 1);
        turn(s, "latest request", 1);
        CHECK(!mu_conversation_close(s));
        error = mu_resume_select(h, 0, 2, 4, 0, preview);
        if (!i) {
            CHECK(!error && preview->size < MU_CONTEXT_ATTACHMENT_CAP);
            exact = MU_CONTEXT_ATTACHMENT_CAP - preview->size + 1;
        } else {
            CHECK(i == 1 ? !error : (error && strstr(error, "98304")));
            CHECK(mu_resume_select(h, 0, 1, 4, 0, preview));
            CHECK(!mu_resume_select(h, 0, 0, 0, 0, preview));
            CHECK(preview->first == (i == 1 ? 2u : 4u) && preview->last == 4);
            CHECK(strstr(preview->json, "original goal") && strstr(preview->json, "latest request"));
            CHECK((strstr(preview->json, "read absent") != NULL) == (i == 1));
            CHECK((strstr(preview->json, "changed after check") != NULL) == (i == 1));
            CHECK(i == 1 ? preview->size == MU_CONTEXT_ATTACHMENT_CAP : preview->size < 2048);
        }
        CHECK(calls == before + i + 1 && !mu_history_delete(h, preview->source.ref));
    }
}

static mu_bytes_t correction(void *context, size_t request)
{
    const mu_task_context_t *note = context;
    CHECK(request == 3);
    return note->input;
}

/* An automatic suffix can omit an oversized answer without dropping the
 * operator's correction. An explicit selection must keep its exact scope. */
static void corrected_suffix(mu_task_options_t options, mu_history_t *h, mu_resume_t *preview)
{
    mu_receipt_t receipt = {.budget={.granted=6}}, recovered = {0};
    mu_host_config_t config = mu_task_host_config(3);
    mu_host_result_t result;
    mu_task_context_t note;
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_conversation_t *s;
    const char *error;
    size_t before;
    options.receipt = &receipt;
    model.max_bytes = sizeof(answer);
    model.prepare = reply_after_read;
    s = mu_conversation_open_saved(&options, &model, h, NULL, &error);
    CHECK(s && !error && mu_task_context_steer("preserve the original", &note));
    config.steer = correction;
    config.steering_context = &note;
    length = sizeof(answer);
    CHECK(mu_conversation_run(s, (mu_turn_input_t){.text="read original"}, &config, &result, &error)
          == MU_CONVERSATION_RESULT);
    CHECK(!error && result.has_finish && result.finish == MU_COMPLETED);
    mu_task_context_close(&note);
    turn(s, "read latest", 1);
    turn(s, "check again", 1);
    CHECK(!mu_conversation_close(s) && receipt.budget.charged == 5);
    before = calls;
    CHECK(!mu_resume_select(h, 0, 0, 0, 0, preview));
    CHECK(preview->first == 2 && preview->last == 3 && preview->corrections == 1);
    CHECK(strstr(preview->json, "read original") && strstr(preview->json, "preserve the original"));
    CHECK(strstr(preview->json, "read latest") && strstr(preview->json, "check again"));
    CHECK(!strstr(preview->json, "zzzz") && !strstr(preview->json, "workspace_rules"));
    CHECK(!mu_resume_select(h, 0, 2, 3, 0, preview));
    CHECK(!preview->corrections && !strstr(preview->json, "preserve the original"));
    CHECK(!mu_resume_select(h, 0, 0, 0, 1, preview));
    CHECK(strstr(preview->json, "read original") && !strstr(preview->json, "preserve the original"));
    CHECK(!mu_history_receipt(h, preview->source.ref, &recovered));
    CHECK(calls == before && recovered.known && recovered.budget.charged == 5 &&
          mu_budget_left(recovered.budget) == 1 && recovered.budget.http == 0);
    CHECK(!mu_history_delete(h, preview->source.ref));
}

typedef struct {
    mu_turn_journal_t actual;
    mu_fake_fixture_t f;
} batch_t;

static int cancel_second(void *context, size_t run, const mu_journal_entry_t *e)
{
    batch_t *b = context;
    int rc = b->actual.write(b->actual.context, run, e);
    if (!rc && e->phase == MU_JOURNAL_ATTEMPT && e->request->kind == MU_ACTION_REQUEST &&
        e->request->data.action.action.id == 2) b->f.cancel = 1;
    return rc;
}

static int fail_final_snapshot(void *context, unsigned char **data, size_t *size)
{
    size_t *writes = context;
    *data = NULL; *size = 0;
    return ++*writes > 1; /* Accept USER, fail the terminal receipt. */
}

/* An idle writer can advance the receipt without publishing a new USER.
 * It must not adopt, reattach to, or claim to have stopped the live job. */
static mu_history_ref_t mark_uncertain(const mu_history_scope_t *scope, mu_history_ref_t ref)
{
    mu_history_t *other;
    mu_turn_journal_t journal;
    mu_receipt_t update = {0};
    CHECK(!mu_history_open(scope, NULL, &other));
    CHECK(!mu_history_bind(other, &ref, "offline", "demo", NULL, &journal));
    CHECK(!mu_history_receipt(other, ref, &update) && update.live == 1 && !update.uncertain);
    update.uncertain = 1;
    mu_history_track(other, &update);
    CHECK(!mu_history_save(other));
    ref = mu_history_position(other).ref;
    CHECK(!mu_history_close(other));
    return ref;
}

static void failed_receipt(mu_task_options_t options, mu_history_t *history,
                           const mu_history_scope_t *scope, int stale)
{
    static const unsigned char command[] = "{\"argv\":[\"sleep\",\"30\"],\"cwd\":\".\",\"pty\":false}";
    size_t writes = 0;
    mu_receipt_t receipt = {.context=&writes, .save=stale ? NULL : fail_final_snapshot};
    mu_task_resources_t resources = {0};
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_host_config_t config = mu_task_host_config(options.steps);
    mu_host_result_t result;
    mu_conversation_t *s;
    mu_history_info_t info;
    mu_history_pending_t pending;
    char job[MU_JOB_HANDLE];
    const char *error;
    options.scope.exec = options.jobs = 1;
    options.receipt = &receipt;
    CHECK(!mu_task_resources_bind(&resources, &options, options.workspace_id, &options.scope));
    CHECK(!mu_jobs_start(resources.jobs, (mu_bytes_t){command, sizeof(command)-1}, &config.cancel, job));
    CHECK(!mu_task_resources_record(NULL, resources.jobs, &receipt) && receipt.live == 1);
    s = mu_conversation_open_saved(&options, &model, history, NULL, &error);
    CHECK(s && mu_conversation_run(s, (mu_turn_input_t){.text="hello"}, &config, &result, &error)
          == MU_CONVERSATION_RESULT);
    CHECK(result.has_finish && result.finish == MU_COMPLETED && !result.error);
    if (stale) {
        mu_history_ref_t prior = mu_history_position(history).ref;
        mu_history_ref_t newer = mark_uncertain(scope, prior);
        mu_receipt_t saved = {0};
        mu_turn_input_t invalid = {.text="not submitted", .source=MU_INPUT_HANDOFF};
        CHECK(newer.revision > prior.revision && !error && receipt.live == 1);
        CHECK(mu_conversation_run(s, invalid, &config, &result, &error) == MU_CONVERSATION_ERROR);
        CHECK(error && strstr(error, "Cannot save task status"));
        CHECK(mu_history_position(history).ref.revision == prior.revision);
        CHECK(!mu_history_receipt(history, newer, &saved) && saved.live == 1 && saved.uncertain);
    } else CHECK(error && writes == 2);
    CHECK(!mu_conversation_ready(s));
    CHECK(!receipt.live && strstr(receipt.resources, job) && strstr(receipt.resources, "cleanup=done"));
    CHECK(!mu_conversation_close(s) && !mu_task_resources_close(&resources));
    /* A locally confirmed stop cannot repair the failed transaction. */
    CHECK(!mu_history_pending(history, &pending) && pending.ref.session && !pending.request);
    CHECK(!mu_history_get(history, pending.ref.session, &info) && info.turns == 1);
    CHECK(info.stopped == stale && info.completed == stale);
    /* The old process stopped locally, but the writer did not confirm it.
     * A new conversation cannot claim the previous owner's resources. */
    {
        mu_receipt_t restored = {0};
        options.scope = (mu_local_scope_t){0};
        options.jobs = 0;
        options.receipt = &restored;
        CHECK(!mu_history_receipt(history, info.ref, &restored) && restored.live == 1);
        CHECK(!mu_conversation_open_saved(&options, &model, history, &info.ref, &error) && error);
        restored.live = 0;
        CHECK(!mu_conversation_open_saved(&options, &model, history, &info.ref, &error) && error);
        CHECK(!mu_history_check(history, info.ref));
    }
    CHECK(!mu_history_review(history, pending));
    CHECK(!mu_history_get(history, pending.ref.session, &info) && !mu_history_delete(history, info.ref));
}

static int interrupted_after_write(void *path)
{
    struct stat st;
    return !stat(path, &st) && st.st_size > 0;
}

static int authorize_once(void *context, const mu_action_t *action)
{
    int *approvals = context;
    if (mu_local_is_reader(action->name)) return 1;
    return ++*approvals == 1;
}

/* Close the old history and provider. Establish that the next instance
 * receives one historical USER, never a native call to replay. */
static void restart(mu_task_options_t task, const mu_history_scope_t *scope, mu_resume_t *preview)
{
    static const char write[] = "tool bash {\"command\":\"printf X >> marker\",\"cwd\":\".\"}";
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_host_config_t config = mu_task_host_config(task.steps);
    mu_turn_input_t input = {.text = write};
    mu_host_result_t result;
    mu_history_t *history;
    mu_history_info_t info;
    mu_history_pending_t pending;
    mu_receipt_t original = {.budget={.granted=4, .held=1}}, loaded = {0};
    mu_task_options_t options;
    mu_conversation_t *session;
    const char *error;
    int approvals = 0, blocked;
    char path[256];
    FILE *file;
    int n = snprintf(path, sizeof(path), "%s/marker", task.workspace);
    CHECK(n > 0 && (size_t)n < sizeof(path));
    config.authorize = authorize_once;
    config.authorization_context = &approvals;
    config.cancel = (mu_cancel_t){interrupted_after_write, path};
    task.scope.exec = 1;
    task.receipt = &original;
    CHECK(!mu_history_open(scope, NULL, &history));
    CHECK(mu_conversation_prepare(&task, 1, NULL, &options) && options.requests == 3);
    session = mu_conversation_open_saved(&options, &model, history, NULL, &error);
    CHECK(session && !error && mu_conversation_run(session, input, &config, &result, &error) == MU_CONVERSATION_RESULT);
    CHECK(!error && result.has_finish && result.finish == MU_CANCELLED && result.tool_executed);
    CHECK(!mu_conversation_ready(session) && approvals == 1 && original.budget.charged == 1);
    CHECK(!mu_conversation_close(session) && !mu_history_close(history));

    CHECK(!mu_history_open(scope, NULL, &history) && !mu_resume_select(history, 0, 0, 0, 0, preview));
    CHECK(preview->source.turns == 1 && strstr(preview->json, "\"state\":\"unpublished\""));
    CHECK(!mu_history_receipt(history, preview->source.ref, &loaded) && loaded.known && loaded.uncertain);
    CHECK(!loaded.budget.held && loaded.budget.charged == 2 && !loaded.budget.http);
    CHECK(!mu_history_pending(history, &pending) && pending.turn == 1 && pending.request == 2);
    CHECK(pending.observed && !pending.published);
    /* Even a valid selection cannot transfer an outstanding reservation
     * back to the caller's allowance by restoring an earlier receipt. */
    original.budget.held = 0;
    CHECK(!mu_conversation_open_saved(&options, &model, history, &preview->source.ref, &error) && error);
    CHECK(!mu_history_check(history, preview->source.ref));
    task.receipt = &loaded;
    task.requests = 99;
    CHECK(mu_conversation_prepare(&task, 1, NULL, &options) && options.requests == 2);
    session = mu_conversation_open_saved(&options, &model, history, &preview->source.ref, &error);
    CHECK(session && !error && !mu_conversation_context(session).count);
    CHECK(!mu_conversation_effects(session, &blocked) && blocked);
    config.cancel = (mu_cancel_t){0};
    input = (mu_turn_input_t){.text=write,.source=MU_INPUT_HANDOFF,.attachment=preview->json};
    CHECK(mu_conversation_run(session, input, &config, &result, &error) == MU_CONVERSATION_RESULT && !error);
    CHECK(result.has_finish && result.finish == MU_REFUSED && approvals == 1);
    CHECK(mu_conversation_blocked(session) == MU_REVIEW_HISTORY && !mu_conversation_close(session));
    CHECK(!mu_conversation_prepare(&task, 1, NULL, &options) && loaded.budget.charged == 4);
    CHECK(mu_history_review(history, pending) && !mu_history_pending(history, &pending));
    file = fopen(path, "r");
    CHECK(file && fgetc(file) == 'X' && fgetc(file) == EOF && !ferror(file) && !fclose(file));
    CHECK(!mu_history_review(history, pending) && !mu_history_get(history, 0, &info) && info.turns == 2);
    CHECK(!mu_history_receipt(history, info.ref, &loaded) && !mu_budget_left(loaded.budget));
    CHECK(mu_budget_add(&loaded.budget, 2) && mu_conversation_prepare(&task, 1, NULL, &options));
    CHECK(options.requests == 2);
    session = mu_conversation_open_saved(&options, &model, history, &info.ref, &error);
    CHECK(session && !mu_conversation_effects(session, &blocked) && !blocked);
    CHECK(mu_conversation_run(session, (mu_turn_input_t){.text="read marker"}, &config, &result, &error)
          == MU_CONVERSATION_RESULT && !error);
    CHECK(result.has_finish && result.finish == MU_COMPLETED && approvals == 1);
    {
        mu_json_t read_result = {0};
        const mu_record_t *observation;
        CHECK(result.context.count == 5);
        observation = &result.context.records[3];
        CHECK(observation->kind == MU_RECORD_OBSERVATION && observation->data.observation.status == MU_ACTION_OK);
        CHECK(mu_json_read(&read_result, observation->data.observation.output.data, observation->data.observation.output.size,
                           MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(read_result.doc), "content"), "X"));
        mu_json_close(&read_result);
    }
    CHECK(!mu_conversation_close(session) && !mu_history_get(history, 0, &info) && info.turns == 3);
    CHECK(!mu_history_receipt(history, info.ref, &loaded) && loaded.budget.charged == 6 && !loaded.budget.http);
    CHECK(!mu_history_delete(history, info.ref) && !mu_history_close(history) && !unlink(path));
}

static void resume_plan(mu_task_options_t task, mu_history_t *history)
{
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_receipt_t receipt = {.planning=2};
    mu_plan_t plan = {0};
    mu_context_t records;
    mu_task_options_t instance;
    mu_conversation_t *session;
    mu_history_ref_t ref;
    const char *error;
    task.receipt = &receipt;
    task.scope.write = 1;
    CHECK(mu_conversation_prepare(&task, 0, NULL, &instance) && instance.plan && !instance.scope.write);
    session = mu_conversation_open_saved(&instance, &model, history, NULL, &error);
    CHECK(session);
    CHECK(mu_plan_begin(&plan, "write output proposed", 1));
    turn(session, plan.goal, 1);
    records = mu_conversation_context(session);
    CHECK(!mu_plan_capture(&plan, &records) && !mu_plan_accept(&plan));
    CHECK(!mu_conversation_close(session));
    ref = mu_history_position(history).ref;
    CHECK(!mu_history_receipt(history, ref, &receipt) && receipt.planning == 2);
    receipt.planning = 0;
    CHECK(!mu_conversation_open_saved(&task, &model, history, &ref, &error) && error);
    instance.approved = &plan;
    CHECK(!mu_conversation_open_saved(&instance, &model, history, &ref, &error) && error);
    task.approved = &plan;
    session = mu_conversation_open_saved(&task, &model, history, &ref, &error);
    CHECK(session && !mu_conversation_close(session));
    mu_plan_clear(&plan);
    CHECK(!mu_history_check(history, ref) && !mu_history_delete(history, ref));
}

static void interrupted_batch(mu_history_t *history, mu_resume_t *preview)
{
    batch_t b;
    mu_turn_journal_t log = {&b, cancel_second};
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_host_session_t session = {0};
    mu_host_storage_t storage;
    mu_host_config_t config = mu_task_host_config(8);
    mu_host_result_t result;
    mu_history_pending_t p;
    const char task[] = "{\"task\":\"three actions\"}";
    mu_bytes_t input = {(const unsigned char *)task, sizeof(task) - 1};
    mu_json_t json = {0};
    yyjson_val *rows, *proposal;
    mu_fake_init(&b.f, 7);
    b.f.actions = 3;
    model = mu_fake_model(&b.f);
    tools = mu_fake_tools(&b.f);
    config.cancel = (mu_cancel_t){mu_fake_cancelled, &b.f};
    config.authorize = mu_fake_authorize;
    CHECK(mu_task_storage_init(&storage, &config.kernel));
    CHECK(!mu_history_bind(history, NULL, "fake", "batch", NULL, &b.actual));
    CHECK(!mu_host_session_init_logged(&session, &model, &storage, &log));
    CHECK(!mu_host_session_run(&session, &config, &tools, input, &result));
    CHECK(result.has_finish && result.finish == MU_CANCELLED && !result.error);
    CHECK(!mu_history_finish(history, &result) && !mu_host_session_close(&session));
    mu_task_storage_close(&storage);
    CHECK(!mu_history_pending(history, &p) && p.turn == 1 && p.request == 3 && p.proposal == 3);
    CHECK(!mu_resume_select(history, 0, 0, 0, 0, preview));
    CHECK(mu_json_read(&json, preview->json, preview->size, MU_CONTEXT_ATTACHMENT_CAP));
    rows = yyjson_obj_get(yyjson_doc_get_root(json.doc), "records");
    CHECK(yyjson_arr_size(rows) == 6);
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(rows, 1), "group"), "incomplete"));
    proposal = yyjson_arr_get(rows, 2);
    CHECK(yyjson_equals_str(yyjson_obj_get(proposal, "state"), "ok"));
    CHECK(yyjson_get_uint(yyjson_obj_get(proposal, "attempt")) == 2);
    proposal = yyjson_arr_get(rows, 3);
    CHECK(yyjson_equals_str(yyjson_obj_get(proposal, "state"), "outcome_unknown"));
    CHECK(yyjson_get_uint(yyjson_obj_get(proposal, "attempt")) == 3);
    proposal = yyjson_arr_get(rows, 4);
    CHECK(yyjson_equals_str(yyjson_obj_get(proposal, "state"), "not_attempted"));
    CHECK(yyjson_is_null(yyjson_obj_get(proposal, "attempt")));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(rows, 5), "kind"), "observation"));
    mu_json_close(&json);
    CHECK(!mu_history_review(history, p) && mu_history_check(history, preview->source.ref));
    CHECK(b.f.model_stats.prepared == 1 && b.f.tool_stats.executed == 1);
}

static void page_limit(const mu_task_options_t *options, mu_history_scope_t scope, mu_model_adapter_t model)
{
    char directory[] = MU_TEST_TMP "/mu-db-limit-XXXXXX", path[256];
    mu_history_limits_t limits = {1, 1000, 1, 0};
    mu_history_t *history;
    mu_history_info_t info = {0};
    mu_host_config_t config = mu_task_host_config(2);
    size_t i;
    struct stat st;
    CHECK(mkdtemp(directory));
    scope.directory = directory;
    CHECK(!mu_history_open(&scope, &limits, &history));
    length = sizeof(answer);
    for (i = 0; i < 16; ++i) {
        const char *error;
        mu_host_result_t result;
        size_t before = calls;
        mu_conversation_t *s = mu_conversation_open_saved(options, &model, history, i ? &info.ref : NULL, &error);
        CHECK(s && !error);
        CHECK(mu_conversation_run(s, (mu_turn_input_t){.text = "test"}, &config, &result, &error)
            == MU_CONVERSATION_RESULT);
        CHECK(!mu_history_get(history, 0, &info) && info.turns == i + 1);
        if (error) {
            CHECK(result.error == MU_HOST_JOURNAL && strstr(error, "quota"));
            CHECK(before == calls && !mu_conversation_ready(s));
            CHECK(!mu_conversation_close(s));
            break;
        }
        CHECK(calls == before + 1 && result.finish == MU_COMPLETED && !mu_conversation_close(s));
    }
    CHECK(i && i < 16);
    CHECK(snprintf(path, sizeof(path), "%s/sessions.sqlite3", directory) > 0);
    CHECK(!stat(path, &st) && st.st_size <= 1024 * 1024);
    CHECK(!mu_history_delete(history, info.ref) && !mu_history_close(history));
    CHECK(!unlink(path) && !rmdir(directory));
}

int main(void)
{
    char directory[] = MU_TEST_TMP "/mu-limit-XXXXXX", workspace[] = MU_TEST_TMP "/mu-goal-XXXXXX";
    char path[256];
    struct stat st;
    const char *error;
    size_t i, exact = 0;
    mu_resume_t *preview = malloc(sizeof(*preview));
    mu_host_config_t config = mu_task_host_config(2);
    mu_task_options_t options = mu_task_options_defaults();
    mu_history_scope_t scope;
    mu_history_limits_t limits = {4, 200, 4, 30};
    mu_history_t *history;
    mu_model_adapter_t model = mu_tui_demo_model();
    CHECK(preview && mkdtemp(directory) && mkdtemp(workspace) && !stat(workspace, &st));
    scope = (mu_history_scope_t){directory, workspace, {(uintmax_t)st.st_dev, st.st_ino}};
    CHECK(!mu_history_open(&scope, &limits, &history));
    options.workspace = workspace; options.workspace_id = &scope.identity; options.allow_read = 1;
    {
        mu_task_options_t other = options;
        char alternate[] = MU_TEST_TMP "/mu-another-XXXXXX", previous[256];
        int n = snprintf(previous, sizeof(previous), "%s-old", workspace);
        CHECK(n > 0 && (size_t)n < sizeof(previous) && mkdtemp(alternate));
        mu_workspace_id_t wrong = scope.identity;
        ++wrong.inode;
        other.workspace_id = &wrong;
        CHECK(!mu_conversation_open_saved(&other, &model, history, NULL, &error) && error);
        other.workspace = alternate;
        other.workspace_id = NULL;
        CHECK(!mu_conversation_open_saved(&other, &model, history, NULL, &error) && error);
        CHECK(!rmdir(alternate) && !rename(workspace, previous) && !mkdir(workspace, 0700));
        other.workspace = workspace;
        CHECK(!mu_conversation_open_saved(&other, &model, history, NULL, &error) && error);
        CHECK(!rmdir(workspace) && !rename(previous, workspace));
    }
    memset(answer, 'z', sizeof(answer));
    model.max_bytes = sizeof(answer);
    model.prepare = prepare;
    for (i = 0; i < 3; ++i) {
        mu_conversation_t *s = mu_conversation_open_saved(&options, &model, history, NULL, &error);
        CHECK(s && !error);
        turn(s, "original goal", i == 0 ? 1 : exact + i - 1);
        error = mu_resume_select(history, 0, 0, 0, 0, preview);
        if (!i) {
            CHECK(!error && preview->size < MU_CONTEXT_ATTACHMENT_CAP);
            exact = MU_CONTEXT_ATTACHMENT_CAP - preview->size + 1;
        } else if (i == 1) {
            mu_task_context_t context;
            mu_turn_input_t input = {.text = "carry forward", .source = MU_INPUT_HANDOFF, .attachment = preview->json};
            CHECK(!error && preview->size == MU_CONTEXT_ATTACHMENT_CAP && strlen(preview->json) == preview->size);
            CHECK(mu_task_context_load_turn(workspace, &scope.identity, input, &config.cancel, &context, &error)
                == MU_CONTEXT_OK);
            mu_task_context_close(&context);
            turn(s, "latest request", 3);
            CHECK(mu_resume_select(history, 0, 1, 2, 0, preview));
            CHECK(!mu_resume_select(history, 0, 0, 0, 0, preview));
            CHECK(preview->first == 2 && preview->last == 2 && preview->size < 2048);
            CHECK(strstr(preview->json, "original goal") && strstr(preview->json, "latest request"));
            CHECK(!strstr(preview->json, "zzzz") && !mu_history_check(history, preview->source.ref));
        } else {
            CHECK(error && strstr(error, "98304"));
            CHECK(!mu_resume_select(history, 0, 0, 0, 1, preview) && !preview->first && !preview->last);
            CHECK(strstr(preview->json, "original goal") && !strstr(preview->json, "zzzz"));
            CHECK(mu_resume_select(history, 0, 9, 11, 0, preview));
        }
        CHECK(!mu_conversation_close(s));
    }
    CHECK(calls == 4);
    observation_suffix(&options, history, preview);
    corrected_suffix(options, history, preview);
    resume_plan(options, history);
    restart(options, &scope, preview);
    failed_receipt(options, history, &scope, 0);
    failed_receipt(options, history, &scope, 1);
    interrupted_batch(history, preview);
    page_limit(&options, scope, model);
    free(preview);
    CHECK(!mu_history_close(history));
    CHECK(snprintf(path, sizeof(path), "%s/sessions.sqlite3", directory) > 0);
    CHECK(!unlink(path) && !rmdir(directory) && !rmdir(workspace));
    puts("resume: exact capacity, complete turn ranges, explicit goal and no replay passed");
    return 0;
}
