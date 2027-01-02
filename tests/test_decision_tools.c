#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "decision_local.h"
#include "mu_session.h"
#include "shared/json.h"
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

/* Real read, edit and process observations. The only scripted part is
 * the model. Lookup must not replay an action or grant access to an unlisted record. */
typedef enum { EDIT_ALLOWED, EDIT_DENIED, REREAD_8, REREAD_9, TWO_OLD, NO_HISTORY, REVOKED, INDEX_FULL } scenario_t;
typedef struct {
    scenario_t scenario;
    int edits, checks, lookups, calls;
    size_t index_bytes;
    mu_decision_memory_t *memory, *local;
    mu_action_t batch[6];
    char answer[80];
} fixture_t;

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int same(mu_bytes_t b, const char *s) { return b.size == strlen(s) && (!b.size || !memcmp(b.data, s, b.size)); }
static int open_state(void *config, void **state) { *state = config; return 0; }
static int ok(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static mu_result_t checked_read(void *context, const mu_request_t *request,
                                size_t revision, size_t record, mu_bytes_t *out)
{
    fixture_t *f = context;
    mu_request_t stale = *request;
    mu_bytes_t original = bytes("unchanged");
    CHECK(stale.data.action.model_request_id > 1);
    --stale.data.action.model_request_id;
    CHECK(mu_decision_resolve(f->memory, &stale, revision, record, &original) == MU_REQUEST_MISMATCH);
    CHECK(same(original, "unchanged"));
    return mu_decision_resolve(f->memory, request, revision, record, out);
}
static int authorize(void *context, const mu_action_t *a)
{
    fixture_t *f = context;
    if (same(a->name, "apply_edits")) { ++f->edits; return f->scenario != EDIT_DENIED; }
    if (same(a->name, "bash")) { ++f->checks; return 1; }
    if (same(a->name, "read_evidence")) {
        ++f->lookups;
        return a->id != 4;
    }
    CHECK(same(a->name, "read_file"));
    return 1;
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    static const char command[] = "{\"command\":\"grep -x new status\",\"cwd\":\".\"}";
    fixture_t *f = state;
    mu_action_t *a = f->batch;
    const mu_context_t *context = input->context;
    const mu_record_t *last = context->records + context->count - 1;
    (void)cancel;
    CHECK(count == (input->summary.size ? 6u : 5u) && context->records[0].kind == MU_RECORD_USER);
    CHECK(same(tools[0].name, "read_file") && same(tools[1].name, "write_file"));
    CHECK(same(tools[2].name, "apply_edits") && same(tools[3].name, "bash"));
    CHECK(same(tools[4].name, "read_job"));
    if (input->summary.size) CHECK(same(tools[5].name, "read_evidence"));
    *out = (mu_model_output_t){.request_id = request->id};
    out->decision = (mu_decision_t){MU_DECISION_ACTIONS, a, 2};
    ++f->calls;
    if (f->calls == 1) {
        a[0] = (mu_action_t){1, bytes("read_file"), bytes("{\"path\":\"status\",\"offset\":0,\"length\":8}")};
        a[1] = (mu_action_t){2, bytes("bash"), bytes(command)};
    } else if (f->calls == 2) {
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_ERROR);
        a[0] = (mu_action_t){1, bytes("apply_edits"),
            bytes("{\"path\":\"status\",\"edits\":[{\"old_text\":\"old\",\"new_text\":\"new\"}]}")};
        a[1] = (mu_action_t){2, bytes("read_file"), bytes("{\"length\":8,\"offset\":0,\"path\":\"status\"}")};
    } else if (f->calls == 3) {
        mu_json_t json = {0};
        yyjson_val *root, *states, *file, *events, *process;
        const char *detail;
        CHECK(input->generation == 1 && input->source_revision == 11 && context->count == 6);
        CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 8192));
        root = yyjson_doc_get_root(json.doc);
        states = yyjson_obj_get(root, "states"); file = yyjson_arr_get_first(states);
        CHECK(yyjson_arr_size(states) == 1 && yyjson_get_uint(yyjson_obj_get(file, "record")) == 10);
        CHECK(yyjson_equals_str(yyjson_obj_get(file, "applicability"), "unknown"));
        detail = mu_json_string(yyjson_obj_get(file, "last"));
        CHECK(detail && strstr(detail, "bytes=4 more=no text="));
        events = yyjson_obj_get(root, "events"); process = yyjson_arr_get_first(events);
        CHECK(yyjson_arr_size(events) == 1 && yyjson_equals_str(yyjson_obj_get(process, "status"), "error"));
        CHECK(yyjson_get_uint(yyjson_obj_get(process, "record")) == 5);
        detail = mu_json_string(yyjson_obj_get(process, "detail"));
        CHECK(detail && !strcmp(detail, "child_exit=1 error=process_exit streams_complete=yes stdout=empty stderr=empty"));
        /* Old version, proposal, denied lookup, duplicate argument and current
         * reference. None of the invalid cases can read arbitrary history. */
        a[0] = (mu_action_t){1, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":5}")};
        a[1] = (mu_action_t){2, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":4}")};
        a[2] = (mu_action_t){3, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":2}")};
        a[3] = (mu_action_t){4, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":5}")};
        a[4] = (mu_action_t){5, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":5,\"record\":4}")};
        a[5] = (mu_action_t){6, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":10}")};
        out->decision.count = 6;
        mu_json_close(&json);
    } else if (f->calls == 4) {
        mu_json_t json = {0}, command_result = {0}, read_result = {0};
        yyjson_val *root, *events, *edit;
        mu_bytes_t historical, read;
        const char *content;
        const mu_record_t *rows = context->records;
        CHECK(context->count == 14 && input->generation == 2);
        CHECK(rows[8].data.observation.status == MU_ACTION_OK);
        CHECK(rows[9].data.observation.status == MU_ACTION_ERROR && rows[10].data.observation.status == MU_ACTION_ERROR);
        CHECK(rows[11].data.observation.status == MU_ACTION_DENIED && rows[12].data.observation.status == MU_ACTION_ERROR);
        CHECK(rows[13].data.observation.status == MU_ACTION_OK);
        historical = rows[8].data.observation.output; read = rows[13].data.observation.output;
        CHECK(mu_json_read(&command_result, historical.data, historical.size, 8192));
        CHECK(yyjson_get_uint(yyjson_obj_get(yyjson_doc_get_root(command_result.doc), "exit_code")) == 1);
        CHECK(mu_json_read(&read_result, read.data, read.size, 8192));
        content = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(read_result.doc), "content"));
        CHECK(content && mu_json_read(&json, input->summary.data, input->summary.size, 8192));
        root = yyjson_doc_get_root(json.doc); events = yyjson_obj_get(root, "events");
        CHECK(yyjson_arr_size(events) == 2);
        edit = yyjson_arr_get(events, 1);
        CHECK(yyjson_equals_str(yyjson_obj_get(edit, "tool"), "apply_edits"));
        if (!strcmp(content, "new\n")) {
            const char *detail = mu_json_string(yyjson_obj_get(edit, "detail"));
            CHECK(yyjson_equals_str(yyjson_obj_get(edit, "status"), "ok"));
            CHECK(detail && strstr(detail, "applied=yes "));
            /* This new proposal requires a fresh, independent authorization. */
            a[0] = (mu_action_t){1, bytes("bash"), bytes(command)};
            out->decision.count = 1;
        } else {
            CHECK(!strcmp(content, "old\n") && yyjson_equals_str(yyjson_obj_get(edit, "status"), "denied"));
            out->decision = (mu_decision_t){.kind = MU_DECISION_REFUSE};
            out->text = bytes("original result, change denied");
        }
        mu_json_close(&json); mu_json_close(&command_result); mu_json_close(&read_result);
    } else {
        mu_json_t result = {0};
        mu_bytes_t report = last->data.observation.output;
        const char *text;
        CHECK(f->calls == 5 && last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_OK);
        CHECK(mu_json_read(&result, report.data, report.size, 8192));
        text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(result.doc), "stdout"));
        CHECK(text && !strcmp(text, "new\n"));
        CHECK(snprintf(f->answer, sizeof(f->answer), "grep observed %s", text) > 0);
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes(f->answer);
        mu_json_close(&result);
    }
    return 0;
}

/* Only the old group must leave the raw context. Later requests use this
 * same frozen generation and do not need a second replacement. */
static mu_model_measurement_t measure(void *state, const mu_model_input_t *input,
    const mu_tool_spec_t *tools, size_t count, const mu_request_t *request)
{
    fixture_t *f = state;
    size_t n = input->context->count;
    (void)tools; (void)count; (void)request;
    return (mu_model_measurement_t){f->calls == 2 && n > 6 ? MU_MODEL_EXCEEDS : MU_MODEL_FITS, n*100, 0, 0, 0};
}

static void check_content(const mu_record_t *record, const char *expected)
{
    mu_json_t json = {0};
    mu_bytes_t output = record->data.observation.output;
    CHECK(record->kind == MU_RECORD_OBSERVATION && record->data.observation.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, output.data, output.size, 8192));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "content"), expected));
    mu_json_close(&json);
}

/* Only the original observation can opt itself in. A later read with the
 * same key must not grant historical access to its predecessors. */
static mu_result_t restricted(void *context, const mu_action_t *a, const mu_record_t *r, mu_fact_t *fact)
{
    fixture_t *f = context;
    mu_result_t rc = f->local->describe(f->local->context, a, r, fact);
    if (rc != MU_OK || fact->kind != MU_FACT_RESULT) return rc;
    if (f->scenario == NO_HISTORY && a->id == 1) fact->retain_history = 0;
    if (f->scenario == REVOKED && a->id == 2)
        *fact = (mu_fact_t){.kind = MU_FACT_REVOKE, .key = fact->key};
    return MU_OK;
}

/* The command reveals no old bytes. Both lengths read the complete new
 * file, so neither should determine historical access to the first read. */
static int native_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                          const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    mu_action_t *a = f->batch;
    const mu_record_t *last = input->context->records + input->context->count - 1;
    (void)cancel;
    *out = (mu_model_output_t){.request_id = request->id};
    out->decision = (mu_decision_t){MU_DECISION_ACTIONS, a, 2};
    if (++f->calls == 1) {
        a[0] = (mu_action_t){1, bytes("read_file"), bytes("{\"path\":\"status\",\"offset\":0,\"length\":8}")};
        a[1] = f->scenario == TWO_OLD ? (mu_action_t){2, a[0].name, a[0].arguments} :
            (mu_action_t){2, bytes("bash"), bytes("{\"command\":\"true\",\"cwd\":\".\"}")};
    } else if (f->calls == 2) {
        check_content(last - 1, "old\n");
        CHECK(last->data.observation.status == MU_ACTION_OK);
        a[0] = (mu_action_t){1, bytes("bash"), bytes("{\"command\":\"printf 'new\\\\n' > status\",\"cwd\":\".\"}")};
        a[1] = (mu_action_t){2, bytes("read_file"), bytes(f->scenario != REREAD_9 ?
            "{\"path\":\"status\",\"offset\":0,\"length\":8}" : "{\"path\":\"status\",\"offset\":0,\"length\":9}")};
    } else if (f->calls == 3) {
        mu_json_t json = {0};
        yyjson_val *rows, *history, *current;
        mu_decision_evidence_t evidence;
        CHECK(count == 6 && same(tools[5].name, "read_evidence"));
        CHECK(input->generation == 1 && input->source_revision == 11 && input->context->count == 6);
        check_content(last, "new\n");
        CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 8192));
        rows = yyjson_obj_get(yyjson_doc_get_root(json.doc), "states");
        current = yyjson_arr_get_last(rows);
        CHECK(yyjson_get_uint(yyjson_obj_get(current, "record")) == 10);
        CHECK(yyjson_equals_str(yyjson_obj_get(current, "applicability"), "unknown"));
        CHECK(mu_decision_query(f->memory, request, bytes(yyjson_get_str(yyjson_obj_get(current, "key"))),
            MU_EVIDENCE_CURRENT, &evidence) == MU_INVALID_STATE);
        history = yyjson_obj_get(yyjson_arr_get_first(rows), "prior_records");
        f->index_bytes = input->summary.size;
        if (f->scenario == REREAD_9) {
            CHECK(!history && yyjson_arr_size(rows) == 2);
            CHECK(yyjson_get_uint(yyjson_obj_get(yyjson_arr_get_first(rows), "record")) == 4);
        } else {
            CHECK(yyjson_arr_size(rows) == 1);
            if (f->scenario == NO_HISTORY) CHECK(!history);
            else {
                CHECK(yyjson_arr_size(history) == (f->scenario == TWO_OLD ? 2u : 1u));
                CHECK(yyjson_get_uint(yyjson_arr_get_first(history)) == 4);
                if (f->scenario == TWO_OLD) CHECK(yyjson_get_uint(yyjson_arr_get_last(history)) == 5);
            }
        }
        mu_json_close(&json);
        a[0] = (mu_action_t){1, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":4}")};
        a[1] = (mu_action_t){2, bytes("read_evidence"), bytes("{\"source_revision\":10,\"record\":4}")};
        a[2] = (mu_action_t){3, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":2}")};
        a[3] = (mu_action_t){4, a[0].name, a[0].arguments};
        a[4] = (mu_action_t){5, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":9}")};
        a[5] = (mu_action_t){6, bytes("read_evidence"), bytes("{\"source_revision\":11,\"record\":10}")};
        out->decision.count = 6;
    } else {
        CHECK(f->calls == 4 && input->context->count >= 6);
        if (f->scenario == NO_HISTORY) CHECK(last[-5].data.observation.status == MU_ACTION_ERROR);
        else check_content(last - 5, "old\n");
        CHECK(last[-4].data.observation.status == MU_ACTION_ERROR);
        CHECK(last[-3].data.observation.status == MU_ACTION_ERROR);
        CHECK(last[-2].data.observation.status == MU_ACTION_DENIED);
        CHECK(last[-1].data.observation.status == MU_ACTION_ERROR);
        check_content(last, "new\n");
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes(f->scenario == NO_HISTORY ? "first observation unavailable" : "confirmed change from original");
    }
    return 0;
}

static size_t exercise(scenario_t scenario, size_t limit)
{
    char root[] = MU_TEST_TMP "/mu-decision-tools-XXXXXX", path[128], actual[8];
    int allow = scenario != EDIT_DENIED;
    int native = scenario != EDIT_ALLOWED && scenario != EDIT_DENIED;
    mu_local_decision_t local;
    fixture_t f = {.scenario = scenario, .local = &local.memory};
    mu_decision_memory_t limited = {.context = &f, .describe = restricted};
    mu_local_evidence_t probe = {&f, checked_read};
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 3000};
    mu_local_scope_t scope = {.write = 1, .exec = 1};
    mu_memory_options_t options = {MU_MEMORY_DECISION, 0, 1};
    mu_session_config_t config = {0};
    mu_session_result_t result;
    mu_model_adapter_t model = {&f, 6, 1024, open_state, prepare, ok, discard, ok};
    mu_tool_adapter_t tools;
    unsigned char kernel[4096], pool[65536];
    mu_record_t records[48];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 48, pool, sizeof(pool)};
    mu_request_t stale = {.kind = MU_ACTION_REQUEST, .id = 5};
    mu_bytes_t unchanged = bytes("untouched");
    int fd;
    if (native) {
        options = (mu_memory_options_t){MU_MEMORY_NATIVE, 0, 0};
        model.prepare = native_prepare;
        config.measure = measure;
    }
    CHECK(mkdtemp(root) && snprintf(path, sizeof(path), "%s/status", root) > 0);
    fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    CHECK(fd >= 0 && write(fd, "old\n", 4) == 4 && !close(fd));
    CHECK(mu_local_decision_init(&local, "verify status") == MU_OK);
    CHECK(mu_local_request(bytes("read_evidence"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_is_reader(bytes("read_evidence")));
    f.memory = scenario == NO_HISTORY || scenario == REVOKED ? &limited : &local.memory;
    scope.evidence = &probe;
    /* Summary-only entries precede disabled effects even when both apply. */
    {
        mu_local_scope_t subset = scope;
        subset.exec = 0;
        tools = mu_local_select(&selection, subset);
        CHECK(tools.tool_count == 5 && tools.hidden_count == 1 && tools.summary_only_count == 1);
        CHECK(same(tools.tools[3].name, "read_evidence") && same(tools.tools[4].name, "bash"));
    }
    tools = mu_local_select(&selection, scope);
    CHECK(!tools.hidden_count && tools.summary_only_count == 1);
    config.decision = f.memory;
    config.policy = mu_memory_policy(&options);
    config.host.kernel = (mu_config_t){18, 6, 1024};
    config.host.authorize = authorize; config.host.authorization_context = &f;
    config.model_requests = 5;
    config.summary_bytes = limit ? limit : 8192; config.summary_input_bytes = 65536; config.json_workspace_bytes = 131072;
    CHECK(mu_session_run(&config, &model, NULL, &tools, &storage, bytes("verify status"), &result) == MU_OK);
    CHECK(result.has_main && !result.summary_dispatches);
    if (scenario == REVOKED || scenario == INDEX_FULL) {
        CHECK(result.error == (scenario == REVOKED ? MU_SESSION_POLICY : MU_SESSION_RESOURCE));
        CHECK(!result.main.context_generation && f.calls == 2 && f.checks == 2 && !f.lookups);
        if (scenario == INDEX_FULL) CHECK(result.rejected_index_bytes == limit + 1);
    } else {
        CHECK(result.error == MU_SESSION_OK && !result.main.error && result.main.has_finish);
        CHECK(result.main.finish == (allow ? MU_COMPLETED : MU_REFUSED));
        if (native) {
            CHECK(f.edits == 0 && f.checks == (scenario == TWO_OLD ? 1 : 2) && f.lookups == 6 && f.calls == 4);
            CHECK(result.main.context_generation == 1);
        } else {
            CHECK(f.edits == 1 && f.checks == 1 + allow && f.lookups == 5 && f.calls == 4 + allow);
            CHECK(result.main.context_generation == (size_t)(2 + allow));
        }
    }
    CHECK(mu_decision_resolve(f.memory, &stale, 11, 5, &unchanged) == MU_INVALID_STATE);
    CHECK(same(unchanged, "untouched"));
    fd = open(path, O_RDONLY);
    CHECK(fd >= 0 && read(fd, actual, sizeof(actual)) == 4 && !memcmp(actual, allow ? "new\n" : "old\n", 4));
    CHECK(!close(fd) && !unlink(path) && !rmdir(root));
    return f.index_bytes;
}

/* The newline at the left boundary and EOF at the right are independent
 * facts. A partial line cannot be presented as a complete definition. */
static void check_excerpt(const char *task, size_t offset, int more, const char *expected)
{
    const char source[] =
        "MAX_SIZE_EXTRA\nXMAX_SIZE\nmax_size\n8MAX_SIZE\n"
        "MAX_SIZE MAX_SIZE duplicated\r\n"
        "other ignored\n"
        "limit = 1\n"
        "MAX_SIZE last";
    const char encoded[] =
        "MAX_SIZE_EXTRA\\nXMAX_SIZE\\nmax_size\\n8MAX_SIZE\\n"
        "MAX_SIZE MAX_SIZE duplicated\\r\\n"
        "other ignored\\n"
        "limit = 1\\n"
        "MAX_SIZE last";
    const size_t count = strlen("MAX_SIZE first\n") + 201 + strlen(source);
    char arguments[128], output[1024], next[48] = "", marker[80];
    mu_local_decision_t local;
    mu_action_t action;
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    CHECK(snprintf(arguments, sizeof(arguments), "{\"path\":\"a\",\"offset\":%zu,\"length\":4096}", offset) > 0);
    if (more) CHECK(snprintf(next, sizeof(next), ",\"next_offset\":%zu", offset + count) > 0);
    CHECK(snprintf(output, sizeof(output),
        "{\"path\":\"a\",\"offset\":%zu,\"bytes\":%zu,\"more\":%s%s,\"content\":\"MAX_SIZE first\\n%0200d\\n%s\"}",
        offset, count, more ? "true" : "false", next, 0, encoded) > 0);
    action = (mu_action_t){1, bytes("read_file"), bytes(arguments)};
    record.data.observation.status = MU_ACTION_OK;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, task) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.kind == MU_FACT_RESULT && fact.full_value.size && !fact.version.size);
    CHECK(expected ? same(fact.excerpt, expected) : !fact.excerpt.size);
    if (more) {
        CHECK(snprintf(marker, sizeof(marker), "bytes=%zu next_offset=%zu see record", count, offset + count) > 0);
        CHECK(same(fact.value, marker));
        CHECK(snprintf(marker, sizeof(marker), "bytes=%zu next_offset=%zu text=", count, offset + count) > 0);
        CHECK(fact.full_value.size == strlen(marker) + count && !memcmp(fact.full_value.data, marker, strlen(marker)));
    }
}

static void check_report(const char *out, const char *err, int truncated, mu_action_status_t status,
                         int code, const char *error, const char *expected)
{
    char output[1024];
    mu_local_decision_t local;
    mu_action_t action = {1, bytes("bash"), bytes("{\"cwd\":\".\",\"command\":\"check\"}")};
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    int n = snprintf(output, sizeof(output),
        "{\"started\":true,\"exit_code\":%d,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":%s,\"stderr_truncated\":false,"
        "\"encoding\":\"escaped-bytes\",\"stdout\":%s,\"stderr\":%s,\"error\":\"%s\"}",
        code, truncated ? "true" : "false", out, err, error);
    CHECK(n > 0 && (size_t)n < sizeof(output));
    record.data.observation.status = status;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, NULL) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.kind == MU_FACT_EVENT && !fact.version.size && !fact.full_value.size);
    CHECK(fact.key.size == action.arguments.size && !memcmp(fact.key.data, action.arguments.data, fact.key.size));
    CHECK(same(fact.value, expected));
    if (strstr(expected, "streams_complete=yes")) {
        /* No missing status field can establish complete streams. */
        static const char *const fields[] = {"started", "exit_code", "signal", "launch_errno", "error", "timed_out",
            "cancelled", "output_incomplete", "stdout_truncated", "stderr_truncated", "encoding"};
        size_t i;
        for (i = 0; i < sizeof(fields)/sizeof(*fields); ++i) {
            char *key = strstr(output, fields[i]);
            CHECK(key != NULL);
            *key = '_';
            fact = (mu_fact_t){0};
            CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
            CHECK(fact.kind == MU_FACT_EVENT && !same(fact.value, expected));
            if (strcmp(fields[i], "exit_code")) {
                char prefix[48];
                int length = snprintf(prefix, sizeof(prefix), "child_exit=%d error=", code);
                CHECK(length > 0 && (size_t)length < sizeof(prefix) && fact.value.size >= (size_t)length);
                CHECK(!memcmp(fact.value.data, prefix, (size_t)length));
            } else {
                CHECK(fact.value.size >= strlen("child_exit=unknown error=") &&
                      !memcmp(fact.value.data, "child_exit=unknown error=", strlen("child_exit=unknown error=")));
            }
            *key = fields[i][0];
        }
    }
}

static void check_process(const char *out, const char *err, int truncated, mu_action_status_t status,
                          const char *expected)
{
    check_report(out, err, truncated, status, 0, status == MU_ACTION_OK ? "none" : "process_cleanup", expected);
}

static void check_event(const char *tool, const char *args, mu_action_status_t status,
                        const char *output, const char *key, const char *expected)
{
    mu_local_decision_t local;
    mu_action_t action = {1, bytes(tool), bytes(args)};
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION, .request_id = 7};
    mu_fact_t fact = {0};
    record.data.observation.status = status;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, NULL) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == (expected ? MU_OK : MU_INVALID_ARGUMENT));
    if (expected) CHECK(fact.kind == MU_FACT_EVENT && same(fact.key, key) && same(fact.value, expected));
}

static void check_scan(const char *tool, const char *args, const char *output, const char *expected)
{
    check_event(tool, args, MU_ACTION_OK, output, args, expected);
}

static void check_log_pages(void)
{
    const char *out = "{\"job\":\"abcdef0123456789\",\"offset\":2,\"stream\":\"stdout\",\"limit\":4}";
    const char *err = "{\"limit\":4,\"stream\":\"stderr\",\"offset\":2,\"job\":\"abcdef0123456789\"}";
    const char *page = "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}";
    const char *other = "{\"job\":\"abcdef0123456789\",\"stream\":\"stderr\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}";
    const char *merged = "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":0,"
        "\"start\":2,\"next\":2,\"end\":2,\"escaped_bytes\":\"\",\"pty_merged\":true,\"incomplete\":true}";
    const char *find = "{\"job\":\"abcdef0123456789\",\"offset\":{\"from\":2,\"find\":\"da\"},\"stream\":\"stdout\",\"limit\":4}";
    const char *hit = "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"retained_from\":5,\"find\":\"da\",\"matched\":true,\"start\":8,\"next\":12,\"end\":65541,"
        "\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}";
    /* Seeking past retained bytes is not loss. A miss says nothing about
     * the overwritten prefix or bytes that never reached the collector. */
    check_event("read_job", find, MU_ACTION_OK, hit, find,
        "abcdef0123456789 stdout[8,12)/65541 overwritten_bytes=3 find_from=5 matched=yes");
    check_event("read_job", find, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"retained_from\":5,\"find\":\"da\",\"matched\":false,\"start\":65541,\"next\":65541,\"end\":65541,"
        "\"escaped_bytes\":\"\",\"pty_merged\":false,\"incomplete\":true}", find,
        "abcdef0123456789 stdout[65541,65541)/65541 overwritten_bytes=3 find_from=5 matched=no incomplete=yes");
    check_event("read_job", find, MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK, hit, NULL, NULL);
    check_event("read_job", "{\"job\":\"abcdef0123456789\",\"offset\":{\"from\":2,\"find\":\"data\"},\"stream\":\"stdout\",\"limit\":4}",
        MU_ACTION_OK, hit, NULL, NULL);
    {
        const char *fields[] = {"retained_from\":5", "overwritten_bytes\":3", "start\":8", "escaped_bytes\":\"d"};
        size_t i;
        char altered[512];
        for (i = 0; i < sizeof(fields)/sizeof(*fields); ++i) {
            char *field;
            CHECK(strlen(hit) < sizeof(altered));
            strcpy(altered, hit);
            field = strstr(altered, fields[i]);
            CHECK(field);
            field[strlen(fields[i]) - 1] = '0';
            check_event("read_job", find, MU_ACTION_OK, altered, NULL, NULL);
        }
    }
    /* Even identical bytes on the two streams represent two independent observations. */
    check_event("read_job", out, MU_ACTION_OK, page, "",
        "abcdef0123456789 stdout[5,9)/65541 overwritten_bytes=3");
    check_event("read_job", err, MU_ACTION_OK, other, "",
        "abcdef0123456789 stderr[5,9)/65541 overwritten_bytes=3");
    /* Only count the bytes that were actually returned. Escape sequences
     * represent a single byte, including a byte whose value is zero. */
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"\\\\x00\\\\xff\\\\x22\\\\x5c\","
        "\"pty_merged\":false,\"incomplete\":false}",
        "", "abcdef0123456789 stdout[5,9)/65541 overwritten_bytes=3");
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"abc\\\\x0\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"abc\\\\xgg\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"abc\\n\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    /* Internal consistency is insufficient if a page claims a gap before
     * the ring fills, or skips bytes still available within the limit. */
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":9,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":0,"
        "\"start\":2,\"next\":3,\"end\":6,\"escaped_bytes\":\"d\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", "{\"job\":\"abcdef0123456789\",\"offset\":2,\"stream\":\"stdout\",\"limit\":4097}",
        MU_ACTION_OK, merged, NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK, other, NULL, NULL);
    check_event("read_job", err, MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":65541,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK, merged, "",
        "abcdef0123456789 stdout[2,2)/2 pty_merged=yes incomplete=yes");
    check_event("read_job", err, MU_ACTION_OK, merged, NULL, NULL);
    check_event("read_job", err, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stderr\",\"offset_requested\":2,\"overwritten_bytes\":0,"
        "\"start\":2,\"next\":2,\"end\":2,\"escaped_bytes\":\"\",\"pty_merged\":true,\"incomplete\":true}",
        NULL, NULL);
    check_event("read_job",
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset\":18446744073709551615,\"limit\":1}",
        MU_ACTION_OK, "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":18446744073709551615,"
        "\"overwritten_bytes\":0,\"start\":18446744073709551615,\"next\":18446744073709551615,"
        "\"end\":18446744073709551615,\"escaped_bytes\":\"\",\"pty_merged\":false,\"incomplete\":false}",
        "", "abcdef0123456789 stdout[18446744073709551615,18446744073709551615)/18446744073709551615");
    check_event("read_job", err, MU_ACTION_DENIED, "", "", "");
    check_event("read_job", out, MU_ACTION_ERROR, "Unknown or expired job handle", "", "Unknown or expired job handle");
    check_event("read_job", "{\"job\":\"abcdef0123456788\",\"offset\":2,\"stream\":\"stdout\",\"limit\":4}",
        MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", "{\"job\":\"abcdef0123456789\",\"offset\":3,\"stream\":\"stdout\",\"limit\":4}",
        MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", "{\"job\":\"abcdef0123456789\",\"offset\":2,\"stream\":\"stdout\",\"limit\":3}",
        MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", "{\"job\":\"abcdef0123456789\",\"offset\":2,\"stream\":\"combined\",\"limit\":4}",
        MU_ACTION_OK, page, NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK, "{}", NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":0,"
        "\"start\":5,\"next\":9,\"end\":12,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
    check_event("read_job", out, MU_ACTION_OK,
        "{\"job\":\"abcdef0123456789\",\"stream\":\"stdout\",\"offset_requested\":2,\"overwritten_bytes\":3,"
        "\"start\":5,\"next\":9,\"end\":8,\"escaped_bytes\":\"data\",\"pty_merged\":false,\"incomplete\":false}",
        NULL, NULL);
}

int main(void)
{
    const char *empty = "\"\"";
    const char *query = "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"key\"}";
    const char *complete = "child_exit=0 error=none timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no";
    const char *failure = "child_exit=7 error=process_exit timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no";
    const char *edit = "{\"path\":\"src/\\u03bc\",\"edits\":[{\"old_text\":\"private\",\"new_text\":\"replacement\"}]}";
    const char *batch = "{\"path\":\"file\",\"edits\":[{\"old_text\":\"A\",\"new_text\":\"B\"}]}";
    const char *read = "{\"path\":\"src\",\"offset\":2,\"length\":4}";
    const char *directory = "{\"code\":\"read_directory\",\"error\":\"directory\",\"cleanup_error\":\"none\"}";
    const char *missing = "{\"code\":\"read_open\",\"error\":\"unavailable\",\"cleanup_error\":\"none\"}";
    check_log_pages();
    {
        char args[258];
        const char *format = "{\"cwd\":\".\",\"command\":\"%*s\"}";
        int width = 256 - (int)strlen("{\"cwd\":\".\",\"command\":\"\"}");
        CHECK(snprintf(args, sizeof(args), format, width, "true") == 256);
        check_event("bash", args, MU_ACTION_DENIED, "permission denied", args, "");
        CHECK(snprintf(args, sizeof(args), format, width + 1, "true") == 257);
        check_event("bash", args, MU_ACTION_DENIED, "permission denied", "", "arguments_omitted=yes");
        check_event("apply_edits", edit, MU_ACTION_DENIED, "permission denied", "", "");
    }
    check_event("bash", "{}", MU_ACTION_OK,
        "{\"started\":true,\"exit_code\":0,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":false,\"stderr_truncated\":false,"
        "\"verification_scope\":\"command_only\",\"encoding\":\"escaped-bytes\","
        "\"stdout\":\"PASS\",\"stderr\":\"\",\"error\":\"none\"}", "{}",
        "child_exit=0 verification_scope=command_only streams_complete=yes stderr=empty stdout_text=PASS");
    check_event("apply_edits", batch, MU_ACTION_ERROR,
        "{\"error\":\"target_missing\",\"cleanup_error\":\"none\",\"applied\":false,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":null}", "file",
        "applied=no durability_confirmed=no cleanup_pending=no error=target_missing");
    check_event("apply_edits", batch, MU_ACTION_ERROR,
        "{\"error\":\"no_match\",\"cleanup_error\":\"none\",\"applied\":false,\"edit_index\":1,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":null}", "file",
        "applied=no durability_confirmed=no cleanup_pending=no error=no_match edit_index=1");
    check_event("apply_edits", batch, MU_ACTION_ERROR,
        "{\"error\":\"no_match\",\"cleanup_error\":\"none\",\"applied\":false,\"edit_index\":2,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":null}", NULL, NULL);
    check_event("read_file", read, MU_ACTION_ERROR, directory, "read_file src @2+4", directory);
    check_event("read_file", "{\"length\":4,\"offset\":2,\"path\":\"other\"}", MU_ACTION_ERROR,
        missing, "read_file other @2+4", missing);
    check_event("read_file", "{\"path\":\"other\",\"offset\":6,\"length\":4}", MU_ACTION_ERROR,
        missing, "read_file other @6+4", missing);
    check_event("read_file", read, MU_ACTION_OK,
        "{\"path\":\"src\",\"offset\":2,\"bytes\":3,\"more\":true,\"next_offset\":6,\"content\":\"中\"}",
        NULL, NULL);
    check_event("read_file", read, MU_ACTION_OK,
        "{\"path\":\"src\",\"offset\":2,\"bytes\":3,\"more\":true,\"content\":\"中\"}", NULL, NULL);
    check_event("read_file", read, MU_ACTION_OK,
        "{\"path\":\"src\",\"offset\":2,\"bytes\":3,\"more\":false,\"next_offset\":5,\"content\":\"中\"}",
        NULL, NULL);
    check_event("read_file", read, MU_ACTION_OK,
        "{\"path\":\"src\",\"offset\":2,\"bytes\":0,\"more\":true,\"next_offset\":2,\"content\":\"\"}",
        NULL, NULL);
    check_event("read_file", "{\"path\":\"src\",\"offset\":18446744073709551615,\"length\":1}", MU_ACTION_OK,
        "{\"path\":\"src\",\"offset\":18446744073709551615,\"bytes\":1,\"more\":true,"
        "\"next_offset\":0,\"content\":\"a\"}", NULL, NULL);
    check_event("apply_edits", edit, MU_ACTION_ERROR,
        "{\"error\":\"no_match\",\"cleanup_error\":\"none\",\"applied\":false,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":null}", "src/μ",
        "applied=no durability_confirmed=no cleanup_pending=no error=no_match");
    check_event("apply_edits", edit, MU_ACTION_ERROR,
        "{\"error\":\"multiple_matches\",\"cleanup_error\":\"none\",\"applied\":false,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":null}", "src/μ",
        "applied=no durability_confirmed=no cleanup_pending=no error=multiple_matches");
    check_event("write_file", "{\"path\":\"file\",\"content\":\"private\",\"overwrite\":true}", MU_ACTION_ERROR,
        "{\"error\":\"replace\",\"cleanup_error\":\"temporary_cleanup\",\"applied\":null,"
        "\"durability_confirmed\":false,\"cleanup_pending\":true,\"change\":{\"path\":\"file\"}}", "file",
        "applied=unknown durability_confirmed=no cleanup_pending=yes error=replace cleanup_error=temporary_cleanup");
    check_event("apply_edits", edit, MU_ACTION_ERROR,
        "{\"error\":\"directory_sync\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":{\"path\":\"src/μ\"}}", "src/μ",
        "applied=yes durability_confirmed=no cleanup_pending=no error=directory_sync");
    check_event("apply_edits", edit, MU_ACTION_ERROR,
        "{\"error\":\"directory_sync\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"durability_confirmed\":false,\"cleanup_pending\":false,\"change\":{\"path\":\"src/μ\"},"
        "\"check_snapshot\":{\"after_request\":7,\"verdict\":\"unchecked\"}}", "src/μ",
        "applied=yes durability_confirmed=no cleanup_pending=no error=directory_sync check_after_request=7 verdict=unchecked");
    check_event("apply_edits", edit, MU_ACTION_ERROR,
        "{\"error\":\"directory_sync\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"change\":{\"path\":\"src/μ\"},\"check_snapshot\":{\"after_request\":7,\"verdict\":\"pass\"}}", NULL, NULL);
    check_event("apply_edits", edit, MU_ACTION_OK,
        "{\"error\":\"none\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"change\":{\"path\":\"src/μ\"},\"check_snapshot\":{\"after_request\":6,\"verdict\":\"pass\"}}", NULL, NULL);
    check_event("apply_edits", edit, MU_ACTION_OK,
        "{\"error\":\"none\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"durability_confirmed\":true,\"cleanup_pending\":false,\"change\":{\"path\":\"src/μ\","
        "\"after_sha256\":\"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\"},"
        "\"check_snapshot\":{\"after_request\":7,\"verdict\":\"pass\"}}", "src/μ",
        "applied=yes durability_confirmed=yes cleanup_pending=no check_after_request=7 verdict=pass"
        " after_sha256=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef project_verification=unknown");
    check_event("apply_edits", edit, MU_ACTION_OK,
        "{\"error\":\"none\",\"cleanup_error\":\"none\",\"applied\":true,"
        "\"change\":{\"path\":\"src/μ\",\"after_sha256\":\"malformed\"}}", NULL, NULL);
    check_scan("find_paths", "{\"directory\":\".\",\"pattern\":\"*\"}",
        "{\"complete\":true,\"matches\":[],\"first_gap\":null}", "complete=yes matches=0");
    check_scan("search_text", query,
        "{\"complete\":false,\"matches\":[],\"first_gap\":{\"reason\":\"file_limit\"}}",
        "complete=no matches=0 first_gap=file_limit");
    check_scan("search_text", query,
        "{\"complete\":false,\"matches\":[{\"path\":\"a\"},{\"path\":\"b\"}],\"first_gap\":{\"reason\":\"entry_limit\"}}",
        "complete=no matches=2 first_gap=entry_limit");
    check_scan("search_text", query, "{\"complete\":true,\"first_gap\":null}", NULL);
    check_scan("search_text", query, "{\"complete\":false,\"matches\":[],\"first_gap\":null}", NULL);
    check_scan("search_text", query,
        "{\"complete\":true,\"matches\":[],\"node_modules_pruned\":2,\"first_gap\":null}",
        "complete=yes matches=0 excludes=node_modules");
    check_scan("search_text", query,
        "{\"complete\":true,\"matches\":[],\"node_modules_pruned\":\"2\",\"first_gap\":null}", NULL);
    check_process(empty, empty, 0, MU_ACTION_OK, "child_exit=0 streams_complete=yes stdout=empty stderr=empty");
    /* The absence of text is a fact only when both fields are empty strings. */
    check_process("null", empty, 0, MU_ACTION_OK, complete);
    check_process(empty, "null", 0, MU_ACTION_OK, complete);
    check_process("\"\\n\"", empty, 0, MU_ACTION_OK,
        "child_exit=0 streams_complete=yes stderr=empty stdout_text=\n");
    check_process("\"FAIL\"", empty, 0, MU_ACTION_OK,
        "child_exit=0 streams_complete=yes stderr=empty stdout_text=FAIL");
    check_process(empty, "\"warning\"", 0, MU_ACTION_OK,
        "child_exit=0 streams_complete=yes stdout=empty stderr_text=warning");
    check_process("\"PASS\"", "\"warning\"", 0, MU_ACTION_OK, complete);
    check_process("\"empty\"", empty, 0, MU_ACTION_OK,
        "child_exit=0 streams_complete=yes stderr=empty stdout_text=empty");
    /* 36 plain bytes and one escaped byte spend the old detail's remaining 38. */
    check_process("\"012345678901234567890123456789012345\\n\"", empty, 0, MU_ACTION_OK,
        "child_exit=0 streams_complete=yes stderr=empty stdout_text=012345678901234567890123456789012345\n");
    check_process("\"0123456789012345678901234567890123456\\n\"", empty, 0, MU_ACTION_OK, complete);
    check_process("\"0123456789012345678901234567890123456\\\"\"", empty, 0, MU_ACTION_OK, complete);
    check_process("\"0123456789012345678901234567890123456\\\\\"", empty, 0, MU_ACTION_OK, complete);
    check_process("\"PASS\\u0000FAIL\"", empty, 0, MU_ACTION_OK, complete);
    check_process("\"PASS\"", empty, 1, MU_ACTION_OK,
        "child_exit=0 error=none timed_out=no output_incomplete=no stdout_truncated=yes stderr_truncated=no");
    check_process(empty, empty, 1, MU_ACTION_OK,
        "child_exit=0 error=none timed_out=no output_incomplete=no stdout_truncated=yes stderr_truncated=no");
    check_process(empty, empty, 0, MU_ACTION_ERROR,
        "child_exit=0 error=process_cleanup timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no");
    check_report(empty, "\"expected blue\\n\"", 0, MU_ACTION_ERROR, 7, "process_exit",
        "child_exit=7 error=process_exit streams_complete=yes stdout=empty stderr_text=expected blue\n");
    check_report("\"0123456789012345678901234\\n\"", empty, 0, MU_ACTION_ERROR, 255, "process_exit",
        "child_exit=255 error=process_exit streams_complete=yes stderr=empty stdout_text=0123456789012345678901234\n");
    check_report(empty, "\"01234567890123456789012345\\n\"", 0, MU_ACTION_ERROR, 7, "process_exit", failure);
    check_report("\"stdout\"", "\"stderr\"", 0, MU_ACTION_ERROR, 7, "process_exit",
        "child_exit=7 error=process_exit streams_complete=yes stdout=omitted stderr_text=stderr");
    check_report("\"unrelated\"", "\"FAIL_AT_BLUE\\n\"", 0, MU_ACTION_ERROR, 7, "process_exit",
        "child_exit=7 error=process_exit streams_complete=yes stdout=omitted stderr_text=FAIL_AT_BLUE\n");
    check_report("\"stdout\"", "\"01234567890123456789012345\\n\"", 0, MU_ACTION_ERROR, 7, "process_exit", failure);
    check_report("\"stdout\"", "\"stderr\"", 1, MU_ACTION_ERROR, 7, "process_exit",
        "child_exit=7 error=process_exit timed_out=no output_incomplete=no stdout_truncated=yes stderr_truncated=no");
    check_report(empty, "\"stderr\"", 0, MU_ACTION_OK, 7, "process_exit", failure);
    check_report(empty, "\"stderr\"", 0, MU_ACTION_ERROR, 0, "process_exit",
        "child_exit=0 error=process_exit timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no");
    check_report(empty, "\"stderr\"", 0, MU_ACTION_ERROR, 7, "process_cleanup",
        "child_exit=7 error=process_cleanup timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no");
    check_excerpt("MAX_SIZE and other", 0, 0, "MAX_SIZE first\nMAX_SIZE MAX_SIZE duplicated\r\nMAX_SIZE last");
    check_excerpt("MAX_SIZE `limit`", 2, 1, "MAX_SIZE MAX_SIZE duplicated\r\nlimit = 1\n");
    check_excerpt("Check `limit`", 0, 1, "limit = 1\n");
    check_excerpt("`ignore` `ignored`", 0, 1, "other ignored\n");
    check_excerpt("`zz` `ignored` `aa`", 0, 1, "other ignored\n");
    check_excerpt("Check limit", 0, 0, NULL);
    check_excerpt("Other_MAX_SIZE and `lim`", 0, 0, NULL);
    check_excerpt("`x` MAX_SIZE `limit` MAX_SIZE", 1, 0, "MAX_SIZE MAX_SIZE duplicated\r\nlimit = 1\nMAX_SIZE last");
    {
        char task[MU_CONTEXT_TASK_CAP + 2];
        mu_local_decision_t local;
        memset(task, ' ', sizeof(task));
        memcpy(task + MU_CONTEXT_TASK_CAP - 7, "`limit`", 7);
        task[MU_CONTEXT_TASK_CAP] = 0;
        check_excerpt(task, 0, 0, "limit = 1\n");
        task[MU_CONTEXT_TASK_CAP] = 'x'; task[MU_CONTEXT_TASK_CAP+1] = 0;
        CHECK(mu_local_decision_init(&local, task) == MU_INVALID_ARGUMENT);
        CHECK(mu_local_decision_init(NULL, NULL) == MU_INVALID_ARGUMENT);
    }
    check_excerpt(NULL, 0, 0, NULL);
    exercise(EDIT_ALLOWED, 0); exercise(EDIT_DENIED, 0);
    {
        size_t size = exercise(REREAD_8, 0);
        CHECK(size > 1 && exercise(NO_HISTORY, 0) < size);
        exercise(REREAD_9, 0);
        exercise(TWO_OLD, 0);
        exercise(REVOKED, 0);
        exercise(INDEX_FULL, size - 1);
    }
    return 0;
}
