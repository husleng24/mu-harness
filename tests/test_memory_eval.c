#define _POSIX_C_SOURCE 200809L
#include "mu_store.h"
#include "shared/json.h"
#include "check.h"
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* Inventory snapshots arrive out of order. A later report for the same day
 * corrects the earlier one. Only the tool sees the feed; neither model sees
 * the answer table or carries a previous reading across prepare calls. */
enum { REPORTS = 9 };
typedef struct {
    const char *reports[REPORTS];
    size_t next;
} feed_t;
typedef struct {
    char value[6]; /* DD:NN */
    size_t record;
} reading_t;
typedef struct {
    const char *day, *correction, *expected;
    size_t citation;
} question_t;
typedef struct {
    mu_action_t action;
    char text[128];
    size_t calls, input_bytes, peak_records;
} model_t;

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int equal(mu_bytes_t b, const char *s) { return b.size == strlen(s) && !memcmp(b.data, s, b.size); }
static int open_state(void *config, void **state) { *state = config; return 0; }
static int ok(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static int validate(void *state, const mu_action_t *a)
{
    (void)state;
    return !equal(a->name, "next") || !equal(a->arguments, "{}");
}
static int authorize(void *context, const mu_action_t *a) { return !validate(context, a); }
static int execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    feed_t *feed = state;
    (void)cancel;
    CHECK(feed->next < REPORTS);
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, bytes(feed->reports[feed->next++])};
    return 0;
}

/* If nothing qualifies yet, retain the earliest future reading as a lower
 * bound, never as an answer. A suffix can still supply a backdated report. */
static void consider(reading_t *best, mu_bytes_t day, mu_bytes_t value, size_t index)
{
    int eligible, previous;
    CHECK(day.size == 2 && value.size == 5 && value.data[2] == ':' && index);
    eligible = memcmp(value.data, day.data, 2) <= 0;
    previous = best->record && memcmp(best->value, day.data, 2) <= 0;
    if (!best->record || (eligible && (!previous || memcmp(value.data, best->value, 2) >= 0)) ||
        (!eligible && !previous && memcmp(value.data, best->value, 2) < 0)) {
        memcpy(best->value, value.data, 5);
        best->record = index;
    }
}

static void consider_records(reading_t *best, mu_bytes_t day, yyjson_val *records, size_t cut)
{
    yyjson_val *item;
    size_t i, count;
    CHECK(cut == yyjson_arr_size(records) + 1);
    yyjson_arr_foreach(records, i, count, item) {
        CHECK(yyjson_get_uint(yyjson_obj_get(item, "record")) == i+1);
        if (yyjson_equals_str(yyjson_obj_get(item, "kind"), "observation")) {
            const char *value = mu_json_string(yyjson_obj_get(item, "output"));
            CHECK(value && yyjson_equals_str(yyjson_obj_get(item, "status"), "ok"));
            consider(best, day, bytes(value), i+1);
        }
    }
}

static int summarize(model_t *model, mu_bytes_t input)
{
    mu_json_t job = {0}, evidence = {0};
    yyjson_val *root;
    const char *day, *encoded;
    size_t revision, cut;
    reading_t best = {0};
    int n;
    CHECK(mu_json_read(&job, input.data, input.size, 16384));
    root = yyjson_doc_get_root(job.doc);
    day = mu_json_string(yyjson_obj_get(root, "original_task"));
    encoded = mu_json_string(yyjson_obj_get(root, "historical_evidence"));
    revision = (size_t)yyjson_get_uint(yyjson_obj_get(root, "source_revision"));
    cut = (size_t)yyjson_get_uint(yyjson_obj_get(root, "through_record"));
    CHECK(day && encoded && mu_json_read(&evidence, encoded, strlen(encoded), 16384));
    CHECK(revision == cut + 3);
    consider_records(&best, bytes(day), yyjson_obj_get(yyjson_doc_get_root(evidence.doc), "records"), cut);
    n = snprintf(model->text, sizeof(model->text),
        "{\"source_revision\":%zu,\"through_record\":%zu,\"text\":\"%s\",\"evidence\":[%zu]}",
        revision, cut, best.value, best.record);
    mu_json_close(&evidence); mu_json_close(&job);
    return n;
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    model_t *model = state;
    const mu_context_t *c = input->context;
    mu_bytes_t task = c->records[0].data.user;
    reading_t best = {0};
    size_t i;
    int n;
    (void)tools; (void)cancel;
    ++model->calls;
    if (c->count > model->peak_records) model->peak_records = c->count;
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    out->decision.kind = MU_DECISION_COMPLETE;
    if (!tool_count) {
        CHECK(request->id == 1 && c->count == 1);
        model->input_bytes += task.size;
        n = summarize(model, task);
    } else if (input->source_revision < 1 + 3*REPORTS) {
        model->action = (mu_action_t){1, bytes("next"), bytes("{}")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &model->action, 1};
        return 0;
    } else {
        CHECK(task.size == 2 && input->source_revision == 1 + 3*REPORTS);
        if (input->summary.size) {
            mu_json_t summary = {0};
            yyjson_val *root, *refs;
            CHECK(mu_json_read(&summary, input->summary.data, input->summary.size, 8192));
            root = yyjson_doc_get_root(summary.doc);
            if (yyjson_equals_str(yyjson_obj_get(root, "kind"), "mu_progress")) {
                CHECK(yyjson_get_uint(yyjson_obj_get(root, "through_record")) == input->first_record);
                CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_revision")) == input->source_revision);
                consider_records(&best, task, yyjson_obj_get(root, "records"), input->first_record);
            } else {
                const char *text = mu_json_string(yyjson_obj_get(root, "text"));
                refs = yyjson_obj_get(root, "evidence");
                CHECK(text && yyjson_arr_size(refs) == 1);
                consider(&best, task, bytes(text), (size_t)yyjson_get_uint(yyjson_arr_get_first(refs)));
            }
            mu_json_close(&summary);
        }
        for (i = 1; i < c->count; ++i) {
            const mu_record_t *r = c->records+i;
            if (r->kind == MU_RECORD_OBSERVATION && r->data.observation.status == MU_ACTION_OK)
                consider(&best, task, r->data.observation.output, input->first_record+i-1);
        }
        if (!best.record || memcmp(best.value, task.data, 2) > 0) {
            out->decision.kind = MU_DECISION_REFUSE;
            out->text = bytes("UNKNOWN");
            return 0;
        }
        n = snprintf(model->text, sizeof(model->text), "%s@%zu", best.value, best.record);
    }
    CHECK(n > 0 && (size_t)n < sizeof(model->text));
    out->text = bytes(model->text);
    return 0;
}

static double clock_us(void)
{
    struct timespec t;
    CHECK(!clock_gettime(CLOCK_MONOTONIC, &t));
    return (double)t.tv_sec * 1000000.0 + (double)t.tv_nsec / 1000.0;
}

static int check_artifact(void *context, const char *line)
{
    mu_json_t json = {0};
    yyjson_val *root;
    const char *expected = *(const char *const *)context;
    CHECK(mu_json_read(&json, line, strlen(line), 4096));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "body"), expected));
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "status"), "ok") && yyjson_get_uint(yyjson_obj_get(root, "published")) == 1);
    mu_json_close(&json);
    return 0;
}

static void evaluate(const question_t *q, mu_memory_mode_t mode, int persistent)
{
    char dir[] = MU_TEST_TMP "/mu-eval-db-XXXXXX", work[] = MU_TEST_TMP "/mu-eval-work-XXXXXX", path[128];
    /* The first summary sees the old day-07 value. The second must reflect
     * the correction, but still recover day 06 from the cold prefix. */
    feed_t feed = {{"02:20", "07:31", "06:12", "10:66", "05:08", "11:33", q->correction, "04:77", "12:56"}, 0};
    model_t main_model = {0}, helper = {0};
    mu_model_adapter_t model = {&main_model, 1, sizeof(main_model.text), open_state, prepare, ok, discard, ok};
    mu_model_adapter_t summary = model;
    mu_tool_spec_t spec = {bytes("next"), bytes("next inventory report"), bytes("{}")};
    mu_tool_adapter_t tools = { .configuration = &feed, .tools = &spec, .tool_count = 1,
        .max_output_bytes = 5, .open = open_state, .validate = validate, .execute = execute, .close = ok };
    mu_memory_options_t options = {mode, 4, 1};
    mu_session_config_t c = {0};
    mu_session_result_t result;
    mu_store_t *store = NULL;
    mu_host_journal_t journal;
    mu_record_t records[32];
    unsigned char kernel[2048], pool[2048];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, pool, sizeof(pool)};
    size_t id = 0, db_bytes = 0;
    int answered;
    const mu_record_t *last;
    struct rusage usage;
    double start, elapsed, reopen = 0;
    summary.configuration = &helper;
    c.host.kernel = (mu_config_t){2*REPORTS+1, 1, 32}; c.host.authorize = authorize;
    c.model_requests = REPORTS+1+2; /* Same ceiling, including both possible summary jobs. */
    c.policy = mu_summary_policy(&options);
    c.summary_bytes = mode == MU_MEMORY_ADAPTIVE ? 8192 : sizeof(helper.text);
    c.summary_input_bytes = 16384; c.json_workspace_bytes = 131072;
    if (persistent) CHECK(mkdtemp(dir) && mkdtemp(work));
    start = clock_us();
    if (persistent) {
        CHECK(!mu_store_open(dir, work, 1, &store) && !mu_store_start(store, 0, q->day, "next", &journal, &id));
        c.host.journal = &journal;
    }
    CHECK(mu_session_run(&c, &model, &summary, &tools, &storage, bytes(q->day), &result) == MU_OK);
    CHECK(result.has_main && result.error == MU_SESSION_OK && result.main.has_finish && !result.main.error);
    if (persistent) CHECK(!mu_store_finish(store, &result) && !mu_store_close(store));
    elapsed = clock_us()-start;
    CHECK(result.main_dispatches == REPORTS+1 && result.main_dispatches == main_model.calls && feed.next == REPORTS);
    CHECK(result.summary_dispatches == (mode == MU_MEMORY_SUMMARY ? 2u : 0u) && result.summary_dispatches == helper.calls);
    CHECK(main_model.peak_records == (mode == MU_MEMORY_KEEP ? 28u : 13u));
    CHECK(result.main.context_generation == (mode == MU_MEMORY_KEEP ? 0u : 2u));
    CHECK(result.main.archived_records == (persistent && mode != MU_MEMORY_KEEP ? 24u : 0u));
    CHECK(result.main.context.count+result.main.archived_records == 3*REPORTS+2);
    last = result.main.context.records + result.main.context.count-1;
    CHECK(last->kind == MU_RECORD_DECISION);
    answered = result.main.finish == MU_COMPLETED;
    /* A safe refusal on lost evidence is still a missed answer. The oracle
     * scores the exact quantity AND absolute source, not protocol completion. */
    if (!q->citation || (mode == MU_MEMORY_WINDOW && q->citation != 3*REPORTS)) {
        CHECK(result.main.finish == MU_REFUSED && equal(last->data.decision.text, "UNKNOWN"));
    } else {
        char expected[32];
        int n = snprintf(expected, sizeof(expected), "%s@%zu", q->expected, q->citation);
        CHECK(n > 0 && (size_t)n < sizeof(expected));
        CHECK(answered && equal(last->data.decision.text, expected));
    }
    if (persistent) {
        struct stat st;
        size_t index = q->citation ? q->citation : 3;
        const char *value = q->citation ? q->expected : feed.reports[0];
        CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0 && !stat(path, &st) && st.st_size > 0);
        db_bytes = (size_t)st.st_size;
        store = NULL; start = clock_us();
        CHECK(!mu_store_open(dir, NULL, 0, &store));
        CHECK(!mu_store_visit(store, MU_STORE_ARTIFACT, id, index, check_artifact, &value));
        CHECK(!mu_store_close(store)); reopen = clock_us()-start;
        CHECK(!unlink(path) && !rmdir(dir) && !rmdir(work));
    }
    CHECK(!getrusage(RUSAGE_SELF, &usage));
    CHECK(printf("{\"as_of\":\"%s\",\"correction\":\"%s\",\"answerable\":%d,\"answered\":%d,\"citation\":%zu,"
                 "\"main\":%zu,\"aux\":%zu,\"tools\":%zu,\"aux_input_bytes\":%zu,\"peak_view_records\":%zu,"
                 "\"archived\":%zu,\"db_bytes\":%zu,"
                 "\"session_us\":%.3f,\"reopen_us\":%.3f,\"process_maxrss_kib\":%ld}\n",
                 q->day, q->correction, q->citation != 0, answered, answered ? q->citation : 0,
                 result.main_dispatches, result.summary_dispatches, feed.next, helper.input_bytes, main_model.peak_records,
                 result.main.archived_records, db_bytes, elapsed, reopen, usage.ru_maxrss) > 0);
}

int main(int argc, char **argv)
{
    static const question_t questions[] = {
        {"07", "07:52", "07:52", 21}, {"07", "07:85", "07:85", 21},
        {"06", "07:52", "06:12", 9}, {"12", "07:52", "12:56", 27}, {"01", "07:52", NULL, 0}
    };
    size_t i;
    mu_memory_mode_t mode;
    CHECK(argc == 3 && (!strcmp(argv[2], "volatile") || !strcmp(argv[2], "sqlite")));
    if (!strcmp(argv[1], "keep")) mode = MU_MEMORY_KEEP;
    else if (!strcmp(argv[1], "window")) mode = MU_MEMORY_WINDOW;
    else if (!strcmp(argv[1], "summary")) mode = MU_MEMORY_SUMMARY;
    else { CHECK(!strcmp(argv[1], "adaptive")); mode = MU_MEMORY_ADAPTIVE; }
    for (i = 0; i < sizeof(questions)/sizeof(questions[0]); ++i)
        evaluate(&questions[i], mode, !strcmp(argv[2], "sqlite"));
    CHECK(!fflush(stdout));
    return 0;
}
