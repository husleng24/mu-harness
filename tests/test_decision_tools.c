#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "decision_local.h"
#include "mu_session.h"
#include "shared/json.h"
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

/* Real read, edit and process observations. The only scripted part is
 * the model. A lookup must not run grep again or retrieve an obsolete read. */
typedef struct {
    int allow_edit, edits, checks, lookups, calls;
    mu_decision_memory_t *memory;
    mu_action_t batch[6];
    char answer[80];
} fixture_t;

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int same(mu_bytes_t b, const char *s) { return b.size == strlen(s) && !memcmp(b.data, s, b.size); }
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
    if (same(a->name, "edit_file")) { ++f->edits; return f->allow_edit; }
    if (same(a->name, "run_process")) { ++f->checks; return 1; }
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
    static const char command[] = "{\"argv\":[\"grep\",\"-x\",\"new\",\"status\"],\"cwd\":\".\"}";
    fixture_t *f = state;
    mu_action_t *a = f->batch;
    const mu_context_t *context = input->context;
    const mu_record_t *last = context->records + context->count - 1;
    (void)cancel;
    CHECK(count == (input->summary.size ? 5u : 4u) && context->records[0].kind == MU_RECORD_USER);
    CHECK(same(tools[0].name, "read_file") && same(tools[1].name, "write_file"));
    CHECK(same(tools[2].name, "edit_file") && same(tools[3].name, "run_process"));
    if (input->summary.size) CHECK(same(tools[4].name, "read_evidence"));
    *out = (mu_model_output_t){.request_id = request->id};
    out->decision = (mu_decision_t){MU_DECISION_ACTIONS, a, 2};
    ++f->calls;
    if (f->calls == 1) {
        a[0] = (mu_action_t){1, bytes("read_file"), bytes("{\"path\":\"status\",\"offset\":0,\"length\":8}")};
        a[1] = (mu_action_t){2, bytes("run_process"), bytes(command)};
    } else if (f->calls == 2) {
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_ERROR);
        a[0] = (mu_action_t){1, bytes("edit_file"),
            bytes("{\"path\":\"status\",\"old_text\":\"old\",\"new_text\":\"new\"}")};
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
        CHECK(detail && strstr(detail, "child_exit=1 "));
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
        CHECK(yyjson_equals_str(yyjson_obj_get(edit, "tool"), "edit_file"));
        if (!strcmp(content, "new\n")) {
            const char *detail = mu_json_string(yyjson_obj_get(edit, "detail"));
            CHECK(yyjson_equals_str(yyjson_obj_get(edit, "status"), "ok"));
            CHECK(detail && strstr(detail, "applied=yes "));
            /* This new proposal requires a fresh, independent authorization. */
            a[0] = (mu_action_t){1, bytes("run_process"), bytes(command)};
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

static void exercise(int allow)
{
    char root[] = "/tmp/mu-decision-tools-XXXXXX", path[128], actual[8];
    fixture_t f = {.allow_edit = allow};
    mu_local_decision_t local;
    mu_local_evidence_t probe = {&f, checked_read};
    mu_local_selection_t selection = {.config = {root, 3000}};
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
    CHECK(mkdtemp(root) && snprintf(path, sizeof(path), "%s/status", root) > 0);
    fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    CHECK(fd >= 0 && write(fd, "old\n", 4) == 4 && !close(fd));
    CHECK(mu_local_decision_init(&local, "verify status") == MU_OK);
    CHECK(mu_local_request(bytes("read_evidence"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_is_reader(bytes("read_evidence")));
    f.memory = &local.memory;
    scope.evidence = &probe;
    /* Summary-only entries precede disabled effects even when both apply. */
    {
        mu_local_scope_t subset = scope;
        subset.exec = 0;
        tools = mu_local_select(&selection, subset);
        CHECK(tools.tool_count == 5 && tools.hidden_count == 1 && tools.summary_only_count == 1);
        CHECK(same(tools.tools[3].name, "read_evidence") && same(tools.tools[4].name, "run_process"));
    }
    tools = mu_local_select(&selection, scope);
    CHECK(!tools.hidden_count && tools.summary_only_count == 1);
    config.decision = &local.memory;
    config.policy = mu_memory_policy(&options);
    config.host.kernel = (mu_config_t){18, 6, 1024};
    config.host.authorize = authorize; config.host.authorization_context = &f;
    config.model_requests = 5;
    config.summary_bytes = 8192; config.summary_input_bytes = 65536; config.json_workspace_bytes = 131072;
    CHECK(mu_session_run(&config, &model, NULL, &tools, &storage, bytes("verify status"), &result) == MU_OK);
    CHECK(result.has_main && result.error == MU_SESSION_OK && !result.main.error && result.main.has_finish);
    CHECK(result.main.finish == (allow ? MU_COMPLETED : MU_REFUSED));
    CHECK(f.edits == 1 && f.checks == 1 + allow && f.lookups == 5 && f.calls == 4 + allow);
    CHECK(!result.summary_dispatches && result.main.context_generation == (size_t)(2 + allow));
    CHECK(mu_decision_resolve(&local.memory, &stale, 11, 5, &unchanged) == MU_INVALID_STATE);
    CHECK(same(unchanged, "untouched"));
    fd = open(path, O_RDONLY);
    CHECK(fd >= 0 && read(fd, actual, sizeof(actual)) == 4 && !memcmp(actual, allow ? "new\n" : "old\n", 4));
    CHECK(!close(fd) && !unlink(path) && !rmdir(root));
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
    char arguments[128], output[1024];
    mu_local_decision_t local;
    mu_action_t action;
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    CHECK(snprintf(arguments, sizeof(arguments), "{\"path\":\"a\",\"offset\":%zu,\"length\":4096}", offset) > 0);
    CHECK(snprintf(output, sizeof(output),
        "{\"path\":\"a\",\"offset\":%zu,\"bytes\":%zu,\"more\":%s,\"content\":\"MAX_SIZE first\\n%0200d\\n%s\"}",
        offset, strlen("MAX_SIZE first\n") + 201 + strlen(source), more ? "true" : "false", 0, encoded) > 0);
    action = (mu_action_t){1, bytes("read_file"), bytes(arguments)};
    record.data.observation.status = MU_ACTION_OK;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, task) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.kind == MU_FACT_RESULT && fact.full_value.size && !fact.version.size);
    CHECK(expected ? same(fact.excerpt, expected) : !fact.excerpt.size);
}

static void check_fields(const char *task, const char *expected)
{
    const char *fields = "port=81\nports=4\n\tport = 80\nport == test\nport=>next\n# port=90\n";
    const char *encoded = "port=81\\nports=4\\n\\tport = 80\\nport == test\\nport=>next\\n# port=90\\n";
    char output[1024];
    mu_local_decision_t local;
    mu_action_t action = {1, bytes("read_file"), bytes("{\"path\":\"cfg/app.ini\",\"offset\":0,\"length\":4096}")};
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    int n = snprintf(output, sizeof(output),
        "{\"path\":\"cfg/app.ini\",\"offset\":0,\"bytes\":%zu,\"more\":false,\"content\":\"%s%0200d\"}",
        strlen(fields) + 200, encoded, 0);
    CHECK(n > 0 && (size_t)n < sizeof(output));
    record.data.observation.status = MU_ACTION_OK;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, task) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.full_value.size && !fact.version.size);
    CHECK(expected ? same(fact.excerpt, expected) : !fact.excerpt.size);
}

static void check_process(const char *out, const char *err, int truncated, mu_action_status_t status,
                          const char *expected)
{
    char output[1024];
    mu_local_decision_t local;
    mu_action_t action = {1, bytes("run_process"), bytes("{\"cwd\":\".\",\"argv\":[\"check\"]}")};
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    int n = snprintf(output, sizeof(output),
        "{\"started\":true,\"exit_code\":0,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":%s,\"stderr_truncated\":false,"
        "\"encoding\":\"escaped-bytes\",\"stdout\":%s,\"stderr\":%s,\"error\":\"%s\"}",
        truncated ? "true" : "false", out, err, status == MU_ACTION_OK ? "none" : "process_cleanup");
    CHECK(n > 0 && (size_t)n < sizeof(output));
    record.data.observation.status = status;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, NULL) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.kind == MU_FACT_EVENT && !fact.version.size && !fact.full_value.size);
    CHECK(fact.key.size == action.arguments.size && !memcmp(fact.key.data, action.arguments.data, fact.key.size));
    CHECK(same(fact.value, expected));
}

static void check_edit(mu_action_status_t status, const char *output, const char *expected)
{
    mu_local_decision_t local;
    mu_action_t action = {1, bytes("edit_file"),
        bytes("{\"path\":\"status\",\"old_text\":\"private source\",\"new_text\":\"private change\"}")};
    mu_record_t record = {.kind = MU_RECORD_OBSERVATION};
    mu_fact_t fact = {0};
    record.data.observation.status = status;
    record.data.observation.output = bytes(output);
    CHECK(mu_local_decision_init(&local, NULL) == MU_OK);
    CHECK(local.memory.describe(&local, &action, &record, &fact) == MU_OK);
    CHECK(fact.kind == MU_FACT_EVENT && !fact.version.size && !fact.full_value.size);
    if (!expected) CHECK(!fact.key.size && !fact.value.size);
    else CHECK(same(fact.key, "status") && same(fact.value, expected));
}

int main(void)
{
    const char *empty = "\"\"";
    const char *complete = "child_exit=0 error=none timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no";
    check_edit(MU_ACTION_DENIED, "denied", NULL);
    check_edit(MU_ACTION_OK,
        "{\"applied\":true,\"durability_confirmed\":true,\"cleanup_pending\":false,\"error\":\"none\","
        "\"change\":{\"path\":\"status\"},\"matches_pinned_reference\":false,\"first_difference_byte\":0}",
        "applied=yes durability_confirmed=yes cleanup_pending=no matches_pinned_reference=no first_difference_byte=0");
    check_edit(MU_ACTION_OK,
        "{\"applied\":false,\"durability_confirmed\":false,\"cleanup_pending\":false,\"error\":\"none\","
        "\"change\":{\"path\":\"status\"},\"matches_pinned_reference\":true}",
        "applied=no durability_confirmed=no cleanup_pending=no matches_pinned_reference=yes");
    check_edit(MU_ACTION_ERROR,
        "{\"applied\":false,\"durability_confirmed\":false,\"cleanup_pending\":false,\"error\":\"no_match\",\"change\":null}",
        "applied=no durability_confirmed=no cleanup_pending=no error=no_match");
    check_edit(MU_ACTION_ERROR,
        "{\"applied\":false,\"durability_confirmed\":false,\"cleanup_pending\":false,\"error\":\"multiple_matches\","
        "\"change\":null,\"first_two_match_offsets\":[0,9]}",
        "applied=no durability_confirmed=no cleanup_pending=no error=multiple_matches first_two_match_offsets=0,9");
    check_edit(MU_ACTION_ERROR,
        "{\"applied\":null,\"durability_confirmed\":false,\"cleanup_pending\":false,\"error\":\"replace\","
        "\"cleanup_error\":\"file_close\",\"change\":{\"path\":\"status\"}}",
        "applied=unknown durability_confirmed=no cleanup_pending=no error=replace cleanup_error=file_close");
    check_process(empty, empty, 0, MU_ACTION_OK, "child_exit=0 streams_complete=yes stdout=empty stderr=empty");
    /* The absence of text is a fact only when both fields are empty strings. */
    check_process("null", empty, 0, MU_ACTION_OK, complete);
    check_process(empty, "null", 0, MU_ACTION_OK, complete);
    check_process("\"\\n\"", empty, 0, MU_ACTION_OK, complete);
    check_process("\"FAIL\"", empty, 0, MU_ACTION_OK, complete);
    check_process(empty, "\"warning\"", 0, MU_ACTION_OK, complete);
    check_process(empty, empty, 1, MU_ACTION_OK,
        "child_exit=0 error=none timed_out=no output_incomplete=no stdout_truncated=yes stderr_truncated=no");
    check_process(empty, empty, 0, MU_ACTION_ERROR,
        "child_exit=0 error=process_cleanup timed_out=no output_incomplete=no stdout_truncated=no stderr_truncated=no");
    check_excerpt("MAX_SIZE and other", 0, 0, "MAX_SIZE first\nMAX_SIZE MAX_SIZE duplicated\r\nMAX_SIZE last");
    check_excerpt("MAX_SIZE `limit`", 2, 1, "MAX_SIZE MAX_SIZE duplicated\r\nlimit = 1\n");
    check_excerpt("Check `limit`", 0, 1, "limit = 1\n");
    check_excerpt("`ignore` `ignored`", 0, 1, "other ignored\n");
    check_excerpt("`zz` `ignored` `aa`", 0, 1, "other ignored\n");
    check_excerpt("Check limit", 0, 0, NULL);
    /* Ordinary words are relevant only as assignment keys in a file named
     * by the user. Never match a basename, a prefix or a word on the RHS. */
    check_excerpt("Check limit in a", 0, 0, "limit = 1\n");
    check_fields("Inspect port in cfg/app.ini", "port=81\n\tport = 80\n");
    check_fields("Check PORT in cfg/app.ini", NULL);
    check_fields("Check port in app.ini", NULL);
    check_fields("Check port in dev/cfg/app.ini", NULL);
    check_fields("Check port in cfg/app.ini.bak", NULL);
    check_fields("Check other in cfg/app.ini", NULL);
    check_excerpt("Check limit in b/a", 0, 0, NULL);
    check_excerpt("Check limit in a.txt", 0, 0, NULL);
    check_excerpt("Check lim in a", 0, 0, NULL);
    check_excerpt("Check ignored in a", 0, 0, NULL);
    check_excerpt("Check `ignored` and limit in a", 0, 0, "other ignored\n");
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
    exercise(1); exercise(0);
    return 0;
}
