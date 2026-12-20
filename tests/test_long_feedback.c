#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "decision_local.h"
#include "shared/json.h"
#include "task.h"
#include <string.h>
#include <unistd.h>

/* Exercise the regular task, tool and memory owners. Only the model is
 * scripted. It never receives the expected value or the marker offset. */
enum { CHUNK = 1024, READS = 113 };
static const char verify[] = "{\"argv\":[\"sh\",\"check\"],\"cwd\":\".\"}";
static const char decoy[] = "{\"argv\":[\"sh\",\"check\",\"old\"],\"cwd\":\".\"}";

typedef enum { START, OLD, FAILURE, INVALIDATED, READ, RESTORED, LOG, EDITED, RETESTED } step_t;
typedef struct {
    step_t step;
    size_t width, reads, checks, lookups, logs, edits;
    int expire, deny;
    mu_action_t batch[MU_TASK_ACTIONS];
    char payload[MU_TASK_ACTIONS][192];
} probe_t;

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int same(mu_bytes_t b, const char *s) { return b.size == strlen(s) && !memcmp(b.data, s, b.size); }
static int open_state(void *config, void **state) { *state = config; return 0; }
static int ok(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }

static int authorize(void *context, const mu_action_t *a)
{
    probe_t *p = context;
    if (same(a->name, "run_process")) {
        CHECK(same(a->arguments, verify) || same(a->arguments, decoy));
        ++p->checks;
    } else if (same(a->name, "read_job")) {
        ++p->logs;
        return !p->deny;
    } else if (same(a->name, "read_evidence")) ++p->lookups;
    else if (same(a->name, "edit_file")) ++p->edits;
    else CHECK(same(a->name, "read_file"));
    return 1;
}

static void request_one(probe_t *p, step_t next, const char *tool, const char *args)
{
    p->batch[0] = (mu_action_t){1, bytes(tool), bytes(args)};
    p->step = next;
}

/* Select by the original command in the current summary. A similar older
 * failure and, in one control, a newer one make positional guesses unsafe. */
static void retrieve(probe_t *p, const mu_model_input_t *input)
{
    mu_json_t summary = {0};
    yyjson_val *root, *events, *event;
    size_t index, count, record = 0;
    int n;
    CHECK(input->generation > 1 && mu_json_read(&summary, input->summary.data, input->summary.size, 65536));
    root = yyjson_doc_get_root(summary.doc);
    events = yyjson_obj_get(root, "events");
    CHECK(yyjson_arr_size(events) == (p->expire ? 3u : 2u));
    yyjson_arr_foreach(events, index, count, event) {
        CHECK(yyjson_equals_str(yyjson_obj_get(event, "tool"), "run_process"));
        CHECK(yyjson_equals_str(yyjson_obj_get(event, "status"), "error"));
        if (yyjson_equals_str(yyjson_obj_get(event, "key"), verify)) {
            CHECK(!record);
            record = (size_t)yyjson_get_uint(yyjson_obj_get(event, "record"));
        }
    }
    CHECK(record);
    n = snprintf(p->payload[0], sizeof(p->payload[0]), "{\"source_revision\":%zu,\"record\":%zu}",
        (size_t)yyjson_get_uint(yyjson_obj_get(root, "source_revision")), record);
    CHECK(n > 0 && (size_t)n < sizeof(p->payload[0]));
    mu_json_close(&summary);
    request_one(p, RESTORED, "read_evidence", p->payload[0]);
}

static void refuse(mu_model_output_t *out)
{
    out->decision = (mu_decision_t){.kind = MU_DECISION_REFUSE};
    out->text = bytes("The failure report is unavailable.");
}

static void repair(probe_t *p, yyjson_val *result, mu_model_output_t *out)
{
    int log = p->step == LOG, n;
    int error_stream = yyjson_is_true(yyjson_obj_get(result, "stderr_truncated"));
    const char *stream = error_stream ? "stderr" : "stdout";
    const char *text = mu_json_string(yyjson_obj_get(result, log ? "escaped_bytes" : stream));
    const char *marker;
    CHECK(text && yyjson_get_int(yyjson_obj_get(result, "exit_code")) == 1);
    if (log) {
        CHECK(yyjson_is_true(yyjson_obj_get(result, "done")));
        CHECK(yyjson_is_false(yyjson_obj_get(result, "incomplete")));
        CHECK(yyjson_get_uint(yyjson_obj_get(result, "overwritten_bytes")) == 0);
    } else {
        CHECK(yyjson_is_false(yyjson_obj_get(result, "output_incomplete")));
        CHECK(error_stream != yyjson_is_true(yyjson_obj_get(result, "stdout_truncated")));
    }
    marker = strstr(text, "WANT=");
    if (marker) {
        CHECK(strspn(marker + 5, "abcdefghijklmnopqrstuvwxyz") == 4);
        CHECK(log ? !strncmp(marker + 9, "\\x0a", 4) : marker[9] == '\n');
        n = snprintf(p->payload[0], sizeof(p->payload[0]),
            "{\"path\":\"result\",\"old_text\":\"unset\",\"new_text\":\"%.4s\"}", marker + 5);
        CHECK(n > 0 && (size_t)n < sizeof(p->payload[0]));
        request_one(p, EDITED, "edit_file", p->payload[0]);
    } else {
        /* The prefix is all spaces when the marker is absent. Its encoded
         * length equals the raw offset only for this particular fixture. */
        const char *id = mu_json_string(yyjson_obj_get(result, "log_job"));
        if (!id || log) { refuse(out); return; }
        n = snprintf(p->payload[0], sizeof(p->payload[0]),
            "{\"job\":\"%s\",\"stream\":\"%s\",\"offset\":%zu,\"limit\":4096}", id, stream, strlen(text));
        CHECK(n > 0 && (size_t)n < sizeof(p->payload[0]));
        request_one(p, LOG, "read_job", p->payload[0]);
    }
}

/* Only the ranges in this window are independent. The next offset must
 * come from the published last read, including after a history rebuild. */
static void window(probe_t *p, size_t offset, mu_model_output_t *out)
{
    size_t i, width = READS - p->reads;
    if (width > p->width) width = p->width;
    CHECK(width && offset == CHUNK * p->reads);
    for (i = 0; i < width; ++i) {
        int n = snprintf(p->payload[i], sizeof(p->payload[i]),
            "{\"path\":\"pages\",\"offset\":%zu,\"length\":%d}", offset + i * CHUNK, CHUNK);
        CHECK(n > 0 && (size_t)n < sizeof(p->payload[i]));
        p->batch[i] = (mu_action_t){i + 1, bytes("read_file"), bytes(p->payload[i])};
    }
    out->decision.count = width;
    p->reads += width;
    p->step = READ;
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    probe_t *p = state;
    const mu_context_t *ctx = input->context;
    const mu_record_t *last = ctx->records + ctx->count - 1;
    mu_json_t json = {0};
    yyjson_val *value;
    (void)tools; (void)count; (void)cancel;
    *out = (mu_model_output_t){.request_id = request->id, .decision = {MU_DECISION_ACTIONS, p->batch, 1}};
    if (p->step == START) {
        request_one(p, OLD, "run_process", decoy);
        return 0;
    }
    CHECK(last->kind == MU_RECORD_OBSERVATION);
    if (p->step == LOG && last->data.observation.status != MU_ACTION_OK) {
        if (p->deny) CHECK(last->data.observation.status == MU_ACTION_DENIED);
        else {
            CHECK(p->expire && last->data.observation.status == MU_ACTION_ERROR);
            CHECK(same(last->data.observation.output, "Unknown or expired job handle"));
        }
        refuse(out);
        return 0;
    }
    CHECK(mu_json_read(&json, last->data.observation.output.data, last->data.observation.output.size,
                       MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    if (p->step == OLD || p->step == FAILURE || p->step == INVALIDATED) {
        CHECK(last->data.observation.status == MU_ACTION_ERROR);
        CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 1);
        if (p->step == OLD) request_one(p, FAILURE, "run_process", verify);
        else if (p->step == FAILURE && p->expire) request_one(p, INVALIDATED, "run_process", decoy);
        else window(p, 0, out);
    } else {
        CHECK(last->data.observation.status == MU_ACTION_OK);
        if (p->step == READ) {
            CHECK(yyjson_get_uint(yyjson_obj_get(value, "bytes")) == CHUNK);
            if (yyjson_is_true(yyjson_obj_get(value, "more")))
                window(p, (size_t)yyjson_get_uint(yyjson_obj_get(value, "next_offset")), out);
            else {
                CHECK(p->reads == READS);
                retrieve(p, input);
            }
        } else if (p->step == RESTORED || p->step == LOG) repair(p, value, out);
        else if (p->step == EDITED) {
            CHECK(yyjson_is_true(yyjson_obj_get(value, "applied")));
            request_one(p, RETESTED, "run_process", verify);
        } else {
            CHECK(p->step == RETESTED && yyjson_equals_str(yyjson_obj_get(value, "error"), "none"));
            CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 0);
            out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
            out->text = bytes("Rechecked.");
        }
    }
    mu_json_close(&json);
    return 0;
}

enum scenario { CAPTURE, DISABLED, EXPIRED, DENIED, BEFORE_EDIT, AFTER_EDIT };

static void exercise(const char *root, const char *code, int position, int stderr_only, size_t width, enum scenario mode)
{
    probe_t p = {.width = width, .expire = mode == EXPIRED, .deny = mode == DENIED};
    mu_model_adapter_t model = {&p, MU_TASK_ACTIONS, 2048, open_state, prepare, ok, discard, ok};
    mu_task_options_t o = mu_task_options_defaults();
    mu_session_config_t config = {0};
    mu_memory_options_t policy = {MU_MEMORY_CHECKPOINT, 8, 2};
    mu_local_decision_t local;
    mu_session_result_t result;
    mu_task_t *task;
    const char *error;
    char actual[12];
    int complete = mode == CAPTURE;
    int budget = mode == BEFORE_EDIT || mode == AFTER_EDIT;
    int changed = complete || mode == AFTER_EDIT;
    FILE *file = fopen("result", "w");
    CHECK(file && fputs("unset\n", file) >= 0 && !fclose(file));
    file = fopen("target", "w");
    CHECK(file && fprintf(file, "%s\n", code) > 0 && !fclose(file));
    file = fopen("check", "w");
    CHECK(file && fprintf(file, "if [ \"$1\" = old ]; then echo WANT=gray; exit 1; fi\n"
        "cmp -s target result && exit 0\ncat report%s\nexit 1\n", stderr_only ? " >&2" : "") > 0 && !fclose(file));
    file = fopen("report", "w");
    CHECK(file && fprintf(file, "%*sWANT=%s\n%*s", position, "", code, 6000 - position, "") == 6010 && !fclose(file));

    o.text = "Repair result from the failed check after reading pages, then rerun the same check.";
    o.workspace = root;
    o.allow_read = o.scope.write = o.scope.exec = 1;
    o.jobs = mode != DISABLED;
    CHECK(mu_local_decision_init(&local, o.text) == MU_OK);
    o.scope.evidence = &local.evidence;
    config.host = mu_task_host_config(256);
    config.host.authorize = authorize;
    config.host.authorization_context = &p;
    config.policy = mu_summary_policy(&policy);
    /* Two commands, 113 dependent reads, one historical lookup and one
     * log read put the edit at decision 118 and normal completion at 120. */
    config.model_requests = mode == BEFORE_EDIT ? 117 : mode == AFTER_EDIT ? 118 : 120;
    mu_task_decision_config(&config, &local.memory);
    CHECK(mu_task_open(&o, &config.host, &task, &error) == MU_CONTEXT_OK);
    CHECK(mu_task_run(task, &config, &model, NULL, &result) == MU_OK);
    CHECK(result.has_main);
    if (budget) {
        CHECK(result.error == MU_SESSION_BUDGET && result.main.error == MU_HOST_ABORTED && !result.main.has_finish);
        CHECK(result.main_dispatches == config.model_requests);
    } else {
        CHECK(result.error == MU_SESSION_OK && !result.main.error && result.main.has_finish);
        CHECK(result.main.finish == (complete ? MU_COMPLETED : MU_REFUSED));
    }
    CHECK(!result.summary_dispatches && result.main.context_generation > 1);
    CHECK(p.checks == 2u + (mode == EXPIRED) + (size_t)complete && p.lookups == 1);
    CHECK(p.logs == (size_t)(position > 0 && mode != DISABLED) && p.edits == (size_t)changed);
    CHECK(result.main_dispatches == p.checks + (READS + width - 1) / width + p.lookups + p.logs + p.edits + !budget);
    CHECK(!mu_task_close(task));
    file = fopen("result", "r");
    CHECK(file && fgets(actual, sizeof(actual), file) && fgetc(file) == EOF && !ferror(file) && !fclose(file));
    CHECK(changed ? (strlen(actual) == 5 && !memcmp(actual, code, 4) && actual[4] == '\n') :
          !strcmp(actual, "unset\n"));
    CHECK(!unlink("result") && !unlink("target") && !unlink("check") && !unlink("report"));
}

int main(void)
{
    char root[] = MU_TEST_TMP "/mu-feedback-XXXXXX";
    size_t i;
    FILE *pages;
    CHECK(mkdtemp(root) && !chdir(root));
    pages = fopen("pages", "w");
    CHECK(pages);
    for (i = 0; i < READS; ++i) CHECK(fprintf(pages, "%*zu", CHUNK, i) == CHUNK);
    CHECK(!fclose(pages));
    exercise(root, "blue", 0, 0, 1, CAPTURE);
    exercise(root, "blue", 3000, 0, 1, CAPTURE);
    exercise(root, "gold", 3000, 0, 1, CAPTURE);
    exercise(root, "gold", 3000, 0, 8, CAPTURE);
    exercise(root, "gold", 6000, 0, 8, CAPTURE);
    exercise(root, "blue", 6000, 1, 8, CAPTURE);
    exercise(root, "blue", 6000, 1, 8, DISABLED);
    exercise(root, "blue", 6000, 1, 8, EXPIRED);
    exercise(root, "blue", 6000, 1, 8, DENIED);
    exercise(root, "gold", 3000, 0, 1, BEFORE_EDIT);
    exercise(root, "gold", 3000, 0, 1, AFTER_EDIT);
    CHECK(!unlink("pages") && !chdir("/") && !rmdir(root));
    puts("feedback: checkpoints, history, foreground logs, refusal and independent recheck passed");
    return 0;
}
