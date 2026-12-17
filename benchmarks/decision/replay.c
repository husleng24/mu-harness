/* An offline model asks a trusted feed for fixed batches. Only the feed sees
 * the original payloads. Export the actual final model view for an independent
 * reader. The fixture never contains an expected next action or an answer key. */
#define _POSIX_C_SOURCE 200809L
#include "mu_session.h"
#ifdef MU_WITH_STORE
#include "mu_store.h"
#include <unistd.h>
#endif
#include "shared/json.h"
#include "shared/projection.h"
#include "check.h"
#include <stdio.h>
#include <string.h>
#include <time.h>

enum { MIB = 1024 * 1024, MAX_BATCH = 20000, MAX_GROUPS = 64 };

typedef struct {
    size_t groups, counts[MAX_GROUPS], calls, total_bytes, final_bytes;
    mu_action_t *batch;
    char *view, *selection;
    const char *key, *time;
    const mu_decision_memory_t *memory;
    int bulk;
} model_t;

typedef struct {
    yyjson_val *groups;
    size_t group, item, delivered;
} feed_t;

typedef struct {
    const char *focus;
    mu_json_t scratch;
} scope_t;

static mu_bytes_t bytes(const char *s)
{
    CHECK(s);
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}

static int open_state(void *config, void **state) { *state = config; return 0; }
static int no_summary(void *config, void **state) { (void)config; *state = NULL; return 1; }
static int done(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static int validate(void *state, const mu_action_t *a)
{
    (void)state;
    return a->name.size != 4 || memcmp(a->name.data, "next", 4) ||
        a->arguments.size != 2 || memcmp(a->arguments.data, "{}", 2);
}
static int approve(void *state, const mu_action_t *a) { return !validate(state, a); }

static int execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    feed_t *f = state;
    yyjson_val *group = yyjson_arr_get(f->groups, f->group);
    const char *payload = mu_json_string(yyjson_arr_get(group, f->item));
    (void)cancel;
    CHECK(payload && *payload && request->data.action.action.id == f->item + 1);
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, bytes(payload)};
    if (++f->item == yyjson_arr_size(group)) { ++f->group; f->item = 0; }
    ++f->delivered;
    return 0;
}

/* This is an explicit, trusted structured tool contract, never inferred from
 * arbitrary workspace text. Input order is the order of authoritative updates. */
static mu_result_t describe(void *context, const mu_action_t *a, const mu_record_t *r, mu_fact_t *fact)
{
    scope_t *scope = context;
    mu_bytes_t payload = r->data.observation.output;
    yyjson_val *root;
    const char *kind, *key, *version, *value;
    CHECK(!validate(NULL, a) && r->data.observation.status == MU_ACTION_OK);
    mu_json_close(&scope->scratch);
    CHECK(mu_json_read(&scope->scratch, payload.data, payload.size, MIB));
    root = yyjson_doc_get_root(scope->scratch.doc);
    CHECK(mu_json_object(root));
    kind = mu_json_string(yyjson_obj_get(root, "kind"));
    key = mu_json_string(yyjson_obj_get(root, "key"));
    CHECK(kind && key);
    if (scope->focus && strcmp(scope->focus, key)) {
        fact->kind = MU_FACT_OMIT;
        return MU_OK;
    }
    fact->key = bytes(key);
    if (!strcmp(kind, "result")) fact->kind = MU_FACT_RESULT;
    else if (!strcmp(kind, "input")) fact->kind = MU_FACT_INPUT;
    else if (!strcmp(kind, "revoke")) fact->kind = MU_FACT_REVOKE;
    else CHECK(!strcmp(kind, "event"));
    version = mu_json_string(yyjson_obj_get(root, "version"));
    value = mu_json_string(yyjson_obj_get(root, "value"));
    if (version) fact->version = bytes(version);
    if (value) fact->value = bytes(value);
    return MU_OK;
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    model_t *m = state;
    int final = m->calls == m->groups;
    (void)tools; (void)cancel;
    CHECK(count == 1 && m->calls <= m->groups);
    /* Encode every model boundary with the same public projection, including
     * generation zero. These are normalized JSON bytes, not provider tokens. */
    if (final || !m->bulk) {
        mu_json_writer_t writer;
        const char *raw;
        CHECK(mu_json_writer_open(&writer, m->bulk ? 128u*MIB : 8u*MIB));
        raw = mu_projection_text(writer.doc, &writer.allocator, input);
        CHECK(raw);
        m->final_bytes = strlen(raw);
        m->total_bytes += m->final_bytes;
        if (final) { m->view = strdup(raw); CHECK(m->view); }
#ifdef MU_BENCH_QUERY
        /* Ask at the real prepare boundary. The reader checks this result
         * independently against the public JSON and the source oracle. */
        if (final && m->key) {
            mu_decision_evidence_t e;
            mu_evidence_time_t when;
            yyjson_mut_val *answer = yyjson_mut_obj(writer.doc);
            char *encoded;
            CHECK(m->time);
            if (!strcmp(m->time, "now")) when = MU_EVIDENCE_CURRENT;
#ifdef MU_BENCH_RECHECK
            else if (!strcmp(m->time, "after")) when = MU_EVIDENCE_AFTER_INPUT;
#endif
            else { CHECK(!strcmp(m->time, "past")); when = MU_EVIDENCE_LATEST; }
            CHECK(mu_decision_query(m->memory, request, bytes(m->key), when, &e) == MU_OK);
            CHECK(answer && e.source_revision == input->source_revision);
            if (e.kind == MU_EVIDENCE_RESULT) {
                if (e.value.size) CHECK(yyjson_mut_obj_add_strn(writer.doc, answer, "value",
                                                              (const char *)e.value.data, e.value.size));
                CHECK(e.record && yyjson_mut_obj_add_uint(writer.doc, answer, "record", e.record));
            } else if (e.kind == MU_EVIDENCE_CHANGED) {
                CHECK(!e.value.size && e.record && yyjson_mut_obj_add_uint(writer.doc, answer,
                                                                           "changed_input", e.record));
#ifdef MU_BENCH_RECHECK
            } else if (e.kind == MU_EVIDENCE_UNCHECKED) {
                CHECK(!e.value.size && e.record && yyjson_mut_obj_add_uint(writer.doc, answer,
                                                                           "unchecked_input", e.record));
#endif
            } else CHECK(e.kind == MU_EVIDENCE_UNKNOWN && !e.record && !e.value.size);
            encoded = yyjson_mut_val_write_opts(answer, 0, &writer.allocator, NULL, NULL);
            CHECK(encoded && (m->selection = strdup(encoded)) != NULL);
        }
#endif
        mu_json_writer_close(&writer);
    }
    *out = (mu_model_output_t){.request_id = request->id};
    if (final) out->decision.kind = MU_DECISION_COMPLETE;
    else out->decision = (mu_decision_t){MU_DECISION_ACTIONS, m->batch, m->counts[m->calls]};
    ++m->calls;
    return 0;
}

static double us(void)
{
    struct timespec t;
    CHECK(!clock_gettime(CLOCK_MONOTONIC, &t));
    return (double)t.tv_sec * 1e6 + (double)t.tv_nsec / 1e3;
}

static void replay(yyjson_val *root, mu_memory_mode_t mode, const char *storage_mode)
{
    model_t m = {0};
    feed_t feed = {.groups = yyjson_obj_get(root, "groups")};
    scope_t scope = {.focus = mu_json_string(yyjson_obj_get(root, "focus"))};
    mu_decision_memory_t memory = {.context = &scope, .describe = describe};
    mu_memory_options_t options = {mode, mode == MU_MEMORY_DECISION ? 0u : 2u, 1};
    mu_session_result_t result;
    mu_session_config_t c = {0};
    mu_host_storage_t storage = {0};
    mu_model_adapter_t model = {&m, 0, 0, open_state, prepare, done, discard, done}, helper;
    mu_tool_spec_t spec = {bytes("next"), bytes("next observation"), bytes("{}")};
    mu_tool_adapter_t tools = {.configuration = &feed, .tools = &spec, .tool_count = 1,
        .open = open_state, .validate = validate, .execute = execute, .close = done};
    size_t i, j, total = 0, payloads = 0, max_batch = 0;
    const char *task = mu_json_string(yyjson_obj_get(root, "task"));
    yyjson_val *keep = yyjson_obj_get(root, "keep_groups");
    double start, elapsed;
#ifdef MU_WITH_STORE
    char db[] = "/tmp/mu-view-db-XXXXXX", work[] = "/tmp/mu-view-work-XXXXXX", filename[128];
    mu_store_t *store = NULL;
    mu_host_journal_t journal;
    size_t run;
#endif
    m.bulk = !strcmp(storage_mode, "bulk");
    m.key = mu_json_string(yyjson_obj_get(root, "query_key"));
    m.time = mu_json_string(yyjson_obj_get(root, "query_time"));
    m.memory = &memory;
    if (keep) {
        CHECK(mode != MU_MEMORY_KEEP && yyjson_is_uint(keep) && yyjson_get_uint(keep) > 0 &&
              yyjson_get_uint(keep) <= MAX_GROUPS);
        options.keep_groups = (size_t)yyjson_get_uint(keep);
        /* Use the earliest legal trigger for each policy. */
        if (mode != MU_MEMORY_DECISION) options.trigger_groups = options.keep_groups + 1;
    }
    m.groups = yyjson_arr_size(feed.groups);
    /* One observed answer can already decide whether the reader should stop. */
    CHECK(task && *task && m.groups > 0 && m.groups <= MAX_GROUPS);
    for (i = 0; i < m.groups; ++i) {
        yyjson_val *group = yyjson_arr_get(feed.groups, i);
        m.counts[i] = yyjson_arr_size(group);
        CHECK(m.counts[i] && m.counts[i] <= MAX_BATCH && total <= MAX_BATCH - m.counts[i]);
        total += m.counts[i];
        if (m.counts[i] > max_batch) max_batch = m.counts[i];
        for (j = 0; j < m.counts[i]; ++j) {
            size_t n = bytes(mu_json_string(yyjson_arr_get(group, j))).size;
            CHECK(n && n <= MIB);
            payloads += n;
            if (n > tools.max_output_bytes) tools.max_output_bytes = n;
        }
    }
    m.batch = calloc(max_batch, sizeof(*m.batch)); CHECK(m.batch);
    for (i = 0; i < max_batch; ++i) m.batch[i] = (mu_action_t){i+1, bytes("next"), bytes("{}")};
    model.max_actions = max_batch; model.max_bytes = 6 * max_batch;
    c.host.kernel = (mu_config_t){total + m.groups + 1, max_batch, model.max_bytes};
    c.host.authorize = approve;
    c.model_requests = m.groups + 1;
    c.policy = mu_summary_policy(&options);
    helper = model; helper.configuration = NULL; helper.open = no_summary;
    if (mode == MU_MEMORY_DECISION) c.decision = &memory;
    c.summary_bytes = m.bulk ? 4u*MIB : 8192u;
    c.summary_input_bytes = 131072; c.json_workspace_bytes = m.bulk ? 128u*MIB : 8u*MIB;
    CHECK(mu_storage_size(&c.host.kernel, &storage.kernel_size) == MU_OK);
    storage.record_capacity = 2 * total + m.groups + 2 + max_batch;
    storage.byte_capacity = strlen(task) + payloads + 6*total + model.max_bytes + tools.max_output_bytes + 64;
    storage.kernel = malloc(storage.kernel_size);
    storage.records = calloc(storage.record_capacity, sizeof(*storage.records));
    storage.bytes = malloc(storage.byte_capacity);
    CHECK(storage.kernel && storage.records && storage.bytes);
    start = us();
#ifdef MU_WITH_STORE
    if (!strcmp(storage_mode, "sqlite")) {
        CHECK(mkdtemp(db) && mkdtemp(work) && !mu_store_open(db, work, 1, &store));
        CHECK(!mu_store_start(store, 0, task, "next", &journal, &run));
        c.host.journal = &journal;
    }
#endif
    CHECK(mu_session_run(&c, &model, &helper, &tools, &storage, bytes(task), &result) == MU_OK);
    CHECK(!result.error && result.has_main && !result.main.error && result.main.has_finish &&
        result.main.finish == MU_COMPLETED && !result.summary_dispatches && feed.delivered == total);
    CHECK(m.calls == c.model_requests && m.calls == result.main_dispatches && !memory.private_snapshot);
#ifdef MU_WITH_STORE
    if (store) CHECK(!mu_store_finish(store, &result) && !mu_store_close(store));
#endif
    elapsed = us() - start;
    CHECK(printf("{\"view\":%s%s%s,\"main\":%zu,\"aux\":%zu,\"tools\":%zu,\"archived\":%zu,"
                 "\"final_bytes\":%zu,\"sum_bytes\":%zu,\"us\":%.3f}\n", m.view,
                 m.selection ? ",\"selection\":" : "", m.selection ? m.selection : "",
                 result.main_dispatches, result.summary_dispatches, total, result.main.archived_records,
                 m.final_bytes, m.bulk ? 0u : m.total_bytes, elapsed) > 0);
#ifdef MU_WITH_STORE
    if (store) {
        CHECK(snprintf(filename, sizeof(filename), "%s/memory.sqlite3", db) > 0);
        CHECK(!unlink(filename) && !rmdir(db) && !rmdir(work));
    }
#endif
    free(m.batch); free(m.view); free(m.selection); mu_json_close(&scope.scratch);
    free(storage.kernel); free(storage.records); free(storage.bytes);
}

int main(int argc, char **argv)
{
    char *buffer;
    mu_memory_mode_t mode;
    const int capacity = 8 * MIB;
    CHECK(argc == 3);
    if (!strcmp(argv[1], "keep")) mode = MU_MEMORY_KEEP;
    else if (!strcmp(argv[1], "window")) mode = MU_MEMORY_WINDOW;
    else if (!strcmp(argv[1], "adaptive")) mode = MU_MEMORY_ADAPTIVE;
    else { CHECK(!strcmp(argv[1], "decision")); mode = MU_MEMORY_DECISION; }
    if (strcmp(argv[2], "volatile") && !(!strcmp(argv[2], "bulk") && mode == MU_MEMORY_DECISION)) {
#ifdef MU_WITH_STORE
        CHECK(!strcmp(argv[2], "sqlite"));
#else
        CHECK(0);
#endif
    }
    buffer = malloc((size_t)capacity); CHECK(buffer);
    while (fgets(buffer, capacity, stdin)) {
        mu_json_t input = {0};
        size_t n = strlen(buffer);
        CHECK(n && buffer[n-1] == '\n' && mu_json_read(&input, buffer, n, (size_t)capacity));
        replay(yyjson_doc_get_root(input.doc), mode, argv[2]);
        mu_json_close(&input);
    }
    free(buffer);
    CHECK(!ferror(stdin) && !fflush(stdout));
    return 0;
}
