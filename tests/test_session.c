#define _POSIX_C_SOURCE 200809L
#include "mu_session.h"
#ifdef MU_WITH_STORE
#include "mu_store.h"
#include "store/receipt.h"
#include <unistd.h>
#endif
#include "shared/json.h"
#include "check.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef enum {
    VIEW_COMPLETE, VIEW_CANCEL_PREPARE, VIEW_NO_KEY, VIEW_CANCEL_DESCRIBE,
    VIEW_NO_SPACE, VIEW_NO_DESCRIPTOR, VIEW_BYTE_SHORT, VIEW_NO_DISPATCH,
    VIEW_SMALL_POOL, VIEW_EXACT_FIT, VIEW_DENIED, VIEW_ERROR, VIEW_BAD_ENCODING,
    VIEW_BAD_OMISSION, VIEW_HIDE_ERROR, VIEW_BAD_FULL, VIEW_EVENT_FULL,
    VIEW_ONLY_FULL, VIEW_EXCERPT_ONLY, VIEW_EXCERPT_NUL,
    VIEW_SOURCE_MISSING, VIEW_SOURCE_NAME, VIEW_SOURCE_NUL, VIEW_SOURCE_DENIED,
    VIEW_VERSIONED_OK, VIEW_VERSIONED_DENIAL, VIEW_UNKEYED_ERROR, VIEW_STALE_APPEND,
    VIEW_EXCERPT, VIEW_LARGE_FULL, VIEW_LARGE_EXCERPT, VIEW_LARGE_SUFFIX,
    VIEW_DENIED_LOOKUP, VIEW_KNOWN_ERROR, VIEW_STALE_ERROR, VIEW_ERROR_REFERENCE,
    VIEW_ERROR_MESSAGE, VIEW_ERROR_CAPACITY, VIEW_LOOKUP_EDIT,
    VIEW_SOURCE_EMPTY, VIEW_SOURCE_DELETED, VIEW_CANCEL_MEASURE, VIEW_BAD_MEASUREMENT,
    VIEW_LAST_GROUP_TOO_LARGE, VIEW_NO_FIT, VIEW_BAD_CANDIDATE
} view_case_t;

typedef struct {
    enum { MAIN, SUMMARY, ADAPTIVE_SUMMARY } role;
    view_case_t view;
    int fault, calls, commits, discards, closes, executes, first, rounds;
    int *cancel;
    size_t generation, progress_bytes;
    mu_decision_memory_t *lookup;
    size_t revision, selected;
    mu_action_t action;
    mu_fact_source_t source;
    char output[512];
    char *large;
} fixture_t;
typedef struct {
    mu_session_config_t config;
    mu_memory_options_t options;
    mu_host_storage_t storage;
    mu_session_result_t result;
    mu_model_adapter_t main_model, summary_model;
    mu_tool_adapter_t tools;
    fixture_t main, summary;
    int cancel;
    unsigned char kernel[4096], bytes[4096];
    mu_record_t records[32];
} run_t;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){ (const unsigned char *)s, strlen(s) }; }
static int is(mu_bytes_t s, const char *text) { return s.size == strlen(text) && !memcmp(s.data, text, s.size); }
static int open_state(void *configuration, void **state) { *state = configuration; return 0; }
static int close_state(void *state)
{
    fixture_t *f = state;
    ++f->closes;
    return f->fault == 4 && f->closes == 1;
}
static int commit(void *state) { fixture_t *f = state; ++f->commits; return 0; }
static void discard(void *state) { fixture_t *f = state; ++f->discards; }
static int requested(void *context)
{
    int *flag = context;
    return *flag;
}
static int approve(void *context, const mu_action_t *action) { (void)context; (void)action; return 1; }
static int validate(void *state, const mu_action_t *action) { (void)state; return !is(action->name, "sample"); }
static int execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    fixture_t *f = state;
    int value = is(request->data.action.action.arguments, "first") ? f->first : 11;
    (void)cancel;
    ++f->executes;
    CHECK(snprintf(f->output, sizeof(f->output), "%d", value) > 0);
    *out = (mu_tool_output_t){ request->id,
        f->view == VIEW_ERROR || f->view == VIEW_HIDE_ERROR || f->view == VIEW_UNKEYED_ERROR ?
        MU_ACTION_ERROR : MU_ACTION_OK, bytes(f->output) };
    return 0;
}
static int number(mu_bytes_t span)
{
    char text[32]; char *end;
    long n;
    CHECK(span.size < sizeof(text)); memcpy(text, span.data, span.size); text[span.size] = 0;
    n = strtol(text, &end, 10); CHECK(*end == 0 && n >= 0 && n <= 1000);
    return (int)n;
}
static void summarize(fixture_t *f, mu_bytes_t task)
{
    mu_json_t job = {0}, evidence = {0};
    yyjson_val *root, *records, *record;
    const char *encoded;
    size_t i, count, found = 0, revision, cut, used = 0;
    char references[128] = {0};
    int sum = 0;
    CHECK(mu_json_read(&job, task.data, task.size, 4096));
    root = yyjson_doc_get_root(job.doc);
    revision = (size_t)yyjson_get_uint(yyjson_obj_get(root, "source_revision"));
    cut = (size_t)yyjson_get_uint(yyjson_obj_get(root, "through_record"));
    CHECK(cut == 7 || cut == 13);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "original_task"), "task"));
    encoded = mu_json_string(yyjson_obj_get(root, "historical_evidence")); CHECK(encoded != NULL);
    CHECK(mu_json_read(&evidence, encoded, strlen(encoded), 4096));
    root = yyjson_doc_get_root(evidence.doc);
    if (f->role == ADAPTIVE_SUMMARY) {
        CHECK(revision == 10 && cut == 7 && yyjson_equals_str(yyjson_obj_get(root, "kind"), "mu_progress"));
        CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_revision")) == revision);
        CHECK(yyjson_get_uint(yyjson_obj_get(root, "through_record")) == cut);
        f->progress_bytes = strlen(encoded);
    } else {
        CHECK(revision == cut && yyjson_equals_str(yyjson_obj_get(root, "derived_summary"), ""));
    }
    records = yyjson_obj_get(root, "records");
    yyjson_arr_foreach(records, i, count, record) {
        if (yyjson_equals_str(yyjson_obj_get(record, "kind"), "observation")) {
            const char *value = mu_json_string(yyjson_obj_get(record, "output")); CHECK(value != NULL);
            CHECK(yyjson_equals_str(yyjson_obj_get(record, "status"), "ok"));
            int n = snprintf(references + used, sizeof(references) - used, "%s%zu", found ? "," : "", i + 1);
            CHECK(n > 0 && (size_t)n < sizeof(references) - used); used += (size_t)n;
            sum += number(bytes(value)); ++found;
        }
    }
    CHECK(found == (cut - 1) / 3);
    CHECK(snprintf(f->output, sizeof(f->output),
        "{\"source_revision\":%zu,\"through_record\":%zu,\"text\":\"%d\",\"evidence\":[%s]}",
        revision + (f->fault == 6 ? 1u : 0u), cut, sum, f->fault == 1 ? "3,99" : references) > 0);
    if (f->fault == 5) f->output[0] = '!';
    mu_json_close(&evidence); mu_json_close(&job);
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    const mu_context_t *context = input->context;
    (void)tools; (void)cancel;
    ++f->calls; f->generation = input->generation;
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    if (f->role != MAIN) {
        CHECK(tool_count == 0 && context->count == 1 && request->id == 1 && input->generation == 0);
        summarize(f, context->records[0].data.user);
        out->decision.kind = MU_DECISION_COMPLETE;
        if (f->fault == 2) {
            f->action = (mu_action_t){1, bytes("sample"), bytes("first")};
            out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
        }
        if (f->fault == 3) *f->cancel = 1;
    } else if (f->calls <= f->rounds) {
        CHECK(tool_count == 1 && input->generation == (f->calls <= 2 ? 0u : 1u));
        CHECK(context->count == (f->calls % 2 ? 1u : 4u));
        if (f->calls > 2) CHECK(input->summary.size != 0);
        f->action = (mu_action_t){1, bytes("sample"), bytes(f->calls == 1 ? "first" : "second")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
        strcpy(f->output, "obtain evidence");
    } else {
        int sum = 0;
        size_t i, observations = 0;
        CHECK(f->calls == f->rounds + 1 && is(context->records[0].data.user, "task"));
        if (input->summary.size) {
            mu_json_t json = {0}; const char *text;
            CHECK(input->generation == (size_t)f->rounds / 2 && input->first_record == 1 + 3 * (size_t)f->rounds &&
                  input->source_revision == input->first_record && context->count == 1);
            CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 512));
            text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), "text")); CHECK(text != NULL);
            sum = number(bytes(text)); observations = (size_t)f->rounds; mu_json_close(&json);
        } else {
            for (i = 0; i < context->count; ++i) if (context->records[i].kind == MU_RECORD_OBSERVATION) {
                sum += number(context->records[i].data.observation.output); ++observations;
            }
        }
        out->decision.kind = observations == (size_t)f->rounds ? MU_DECISION_COMPLETE : MU_DECISION_REFUSE;
        CHECK(snprintf(f->output, sizeof(f->output), "%d", sum) > 0);
    }
    out->text = bytes(f->output);
    return 0;
}
static int empty_close(void *state) { (void)state; return 0; }
static void setup(run_t *r, mu_memory_mode_t mode, size_t budget, int first)
{
    static const mu_tool_spec_t spec = {{(const unsigned char *)"sample", 6}, {NULL, 0}, {NULL, 0}};
    memset(r, 0, sizeof(*r));
    r->main.first = first; r->main.rounds = 2; r->main.cancel = &r->cancel;
    r->summary.role = mode == MU_MEMORY_ADAPTIVE ? ADAPTIVE_SUMMARY : SUMMARY;
    r->summary.cancel = &r->cancel;
    r->main_model = (mu_model_adapter_t){ &r->main, 1, 512, open_state, prepare, commit, discard, close_state };
    r->summary_model = r->main_model; r->summary_model.configuration = &r->summary;
    r->tools = (mu_tool_adapter_t){ .configuration = &r->main, .tools = &spec, .tool_count = 1,
        .max_output_bytes = 32, .open = open_state, .validate = validate, .execute = execute, .close = empty_close };
    r->options = (mu_memory_options_t){ mode, 1, 0 };
    r->config.host.kernel = (mu_config_t){ 8, 1, 64 };
    r->config.host.authorize = approve;
    r->config.host.cancel = (mu_cancel_t){ requested, &r->cancel };
    r->config.policy = mu_summary_policy(&r->options);
    r->config.model_requests = budget;
    r->config.summary_bytes = 512; r->config.summary_input_bytes = 4096; r->config.json_workspace_bytes = 65536;
    r->storage = (mu_host_storage_t){r->kernel, sizeof(r->kernel), r->records, 32, r->bytes, sizeof(r->bytes)};
}
static void run(run_t *r)
{
    CHECK(mu_session_run(&r->config, &r->main_model, &r->summary_model, &r->tools, &r->storage,
                         bytes("task"), &r->result) == MU_OK);
    CHECK(r->result.has_main && r->result.main.context.records == r->records);
    CHECK(r->result.main_dispatches + r->result.summary_dispatches <= r->config.model_requests);
    CHECK(r->summary.executes == 0);
}

/* Trigger after three groups, keeping the third outside the prefix. Only the
 * current input may supply evidence, regardless of the chosen representation. */
static int adaptive_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                            size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    const mu_context_t *c = input->context;
    mu_json_t json = {0};
    yyjson_val *root;
    int sum = 0;
    (void)tools; (void)cancel;
    ++f->calls;
    CHECK(count == 1 && request->id == 2*(size_t)f->calls-1);
    out->request_id = request->id;
    if (f->calls <= 3) {
        CHECK(!input->generation && !input->summary.size && c->count == input->source_revision);
        f->action = (mu_action_t){1, bytes("sample"), bytes(f->calls == 1 ? "first" : "second")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
        return 0;
    }
    CHECK(f->calls == 4 && input->generation == 1 && input->source_revision == 10);
    CHECK(input->first_record == 7 && c->count == 4 && c->records[3].request_id == 6);
    CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 4096));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_revision")) == 10);
    CHECK(yyjson_get_uint(yyjson_obj_get(root, "through_record")) == 7);
    if (yyjson_equals_str(yyjson_obj_get(root, "kind"), "mu_progress")) {
        yyjson_val *rows = yyjson_obj_get(root, "records");
        size_t i;
        CHECK(yyjson_arr_size(rows) == 6);
        f->progress_bytes = input->summary.size;
        for (i = 2; i < 6; i += 3) {
            yyjson_val *row = yyjson_arr_get(rows, i);
            const char *value = mu_json_string(yyjson_obj_get(row, "output"));
            CHECK(value && yyjson_get_uint(yyjson_obj_get(row, "record")) == i+1);
            sum += number(bytes(value));
        }
    } else {
        const char *text = mu_json_string(yyjson_obj_get(root, "text"));
        CHECK(text); sum = number(bytes(text));
    }
    mu_json_close(&json);
    if (f->fault) *f->cancel = 1;
    sum += number(c->records[3].data.observation.output);
    CHECK(snprintf(f->output, sizeof(f->output), "%d", sum) > 0);
    out->decision.kind = MU_DECISION_COMPLETE; out->text = bytes(f->output);
    return 0;
}

static void setup_adaptive(run_t *r, size_t capacity, size_t budget)
{
    setup(r, MU_MEMORY_ADAPTIVE, budget, 7);
    r->options.trigger_groups = 2; r->options.keep_groups = 1;
    r->config.summary_bytes = capacity;
    r->main_model.prepare = adaptive_prepare;
}

static int fail_publication(void *context, const mu_journal_entry_t *e)
{
    (void)context;
    if (!e->summary.size) return 0;
    CHECK(e->phase == MU_JOURNAL_PUBLISHED && !e->stream && e->generation == 1 && e->first == 10);
    return 1;
}

static mu_result_t sample_fact(void *context, const mu_action_t *action,
                               const mu_record_t *observation, mu_fact_t *fact)
{
    fixture_t *f = context;
    CHECK(is(action->name, "sample") && observation->kind == MU_RECORD_OBSERVATION);
    fact->kind = MU_FACT_RESULT;
    fact->key = action->arguments;
    fact->value = observation->data.observation.output;
    if (f->view == VIEW_NO_KEY) fact->key = bytes("");
    if (f->view == VIEW_CANCEL_DESCRIBE) *f->cancel = 1;
    if (f->view == VIEW_NO_SPACE) return MU_STORAGE_TOO_SMALL;
    if (f->view == VIEW_BAD_ENCODING) fact->value = bytes("\xff");
    if (f->view == VIEW_BAD_OMISSION) fact->kind = MU_FACT_OMIT;
    if (f->view == VIEW_HIDE_ERROR) *fact = (mu_fact_t){.kind = MU_FACT_OMIT};
    if (f->view == VIEW_VERSIONED_OK || f->view == VIEW_VERSIONED_DENIAL || f->view == VIEW_UNKEYED_ERROR) {
        *fact = (mu_fact_t){.kind = MU_FACT_EVENT, .version = bytes("A")};
        if (f->view != VIEW_UNKEYED_ERROR) fact->key = action->arguments;
    }
    if (f->view == VIEW_BAD_FULL) fact->full_value = bytes("\xff");
    if (f->view == VIEW_EVENT_FULL) *fact = (mu_fact_t){.kind = MU_FACT_EVENT, .full_value = bytes("extra")};
    if (f->view == VIEW_EXCERPT_ONLY) fact->excerpt = bytes("unattributed");
    if (f->view == VIEW_EXCERPT_NUL) {
        fact->full_value = bytes("longer");
        fact->excerpt = (mu_bytes_t){(const unsigned char *)"x\0y", 3};
    }
    if (f->view == VIEW_ONLY_FULL) {
        fact->value = bytes("");
        fact->full_value = bytes("extra");
    }
    if ((f->view == VIEW_SOURCE_EMPTY || f->view == VIEW_SOURCE_DELETED) && is(action->arguments, "first")) {
        f->source.name = bytes("guidance");
        f->source.content = f->view == VIEW_SOURCE_EMPTY ? bytes("") : (mu_bytes_t){0};
        fact->sources = &f->source;
        fact->source_count = 1;
    }
    if (f->view >= VIEW_SOURCE_MISSING && f->view <= VIEW_SOURCE_DENIED) {
        if (f->view == VIEW_SOURCE_DENIED) *fact = (mu_fact_t){.kind = MU_FACT_EVENT};
        f->source.name = bytes(f->view == VIEW_SOURCE_NAME ? "" : "document");
        f->source.content = f->view == VIEW_SOURCE_NUL ?
            (mu_bytes_t){(const unsigned char *)"x\0y", 3} : bytes("public");
        fact->sources = f->view == VIEW_SOURCE_MISSING ? NULL : &f->source;
        fact->source_count = 1;
    }
    return MU_OK;
}

/* Model another planner attempting to append after a decision snapshot. */
static mu_result_t stale_plan(void *config, const mu_context_t *source, size_t first,
                              mu_model_capacity_t capacity, mu_memory_plan_t *out)
{
    mu_memory_policy_t policy = mu_memory_policy(config);
    if (first == 1) return policy.plan(config, source, first, capacity, out);
    *out = (mu_memory_plan_t){MU_MEMORY_KEEP, first};
    return MU_OK;
}

static int decision_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                            size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    mu_json_t json = {0};
    yyjson_val *root, *states, *first;
    const char *value;
    if (f->calls < 2) return prepare(state, input, tools, count, request, cancel, out);
    ++f->calls;
    CHECK(f->calls == 3);
    CHECK(input->generation == 1 && input->source_revision == 7 && input->first_record == 4);
    CHECK(input->context->count == 4 && request->id == 5 && count == 1);
    f->progress_bytes = input->summary.size;
    CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 512));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "kind"), "mu_decision"));
    CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_revision")) == 7);
    states = yyjson_obj_get(root, "states");
    CHECK(yyjson_arr_size(states) == 2);
    first = yyjson_arr_get_first(states);
    CHECK(yyjson_equals_str(yyjson_obj_get(first, "key"), "first"));
    CHECK(yyjson_equals_str(yyjson_obj_get(first, "applicability"), "unknown"));
    CHECK(yyjson_get_uint(yyjson_obj_get(first, "record")) == 3);
    value = mu_json_string(yyjson_obj_get(first, "last"));
    CHECK(value && snprintf(f->output, sizeof(f->output), "%d",
        number(bytes(value)) + number(input->context->records[3].data.observation.output)) > 0);
    mu_json_close(&json);
    *out = (mu_model_output_t){.request_id = request->id, .text = bytes(f->output)};
    out->decision.kind = MU_DECISION_COMPLETE;
    if (f->view == VIEW_CANCEL_PREPARE) *f->cancel = 1;
    if (f->view == VIEW_STALE_APPEND) {
        f->action = (mu_action_t){1, bytes("sample"), bytes("first")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    }
    return 0;
}

static void decision(void)
{
    run_t r;
    view_case_t scenario;
    size_t limit = 512;
    for (scenario = VIEW_COMPLETE; scenario <= VIEW_STALE_APPEND; ++scenario) {
        mu_decision_memory_t memory = {.describe = sample_fact, .context = &r.main};
        int denied = scenario == VIEW_DENIED || scenario == VIEW_VERSIONED_DENIAL || scenario == VIEW_SOURCE_DENIED;
        setup(&r, MU_MEMORY_DECISION, scenario == VIEW_NO_DISPATCH ? 2u : 4u, 7);
        r.options.trigger_groups = 0; r.options.keep_groups = 1;
        r.config.decision = scenario == VIEW_NO_DESCRIPTOR ? NULL : &memory;
        r.config.summary_bytes = scenario == VIEW_BYTE_SHORT ? limit - 1 : limit;
        if (scenario == VIEW_SMALL_POOL) r.config.json_workspace_bytes = 1;
        if (scenario == VIEW_STALE_APPEND) r.config.policy.plan = stale_plan;
        /* Even a bad extractor cannot turn denials or errors into state. */
        if (denied) r.config.host.authorize = NULL;
        r.main.view = scenario; r.main_model.prepare = decision_prepare;
        CHECK(mu_session_run(&r.config, &r.main_model, NULL, &r.tools, &r.storage,
                             bytes("task"), &r.result) == MU_OK);
        CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
        CHECK(!r.result.main.unclosed_model && !r.result.main.unclosed_tool);
        CHECK(r.result.rejected_index_bytes == (scenario == VIEW_BYTE_SHORT ? limit : 0));
        if (scenario == VIEW_STALE_APPEND) {
            CHECK(r.main.executes == 3 && r.main.calls == 3 && r.result.main_dispatches == 3);
            CHECK(r.result.main.context_generation == 1 && r.result.main.error == MU_HOST_ABORTED);
            CHECK(r.result.error == MU_SESSION_POLICY);
            continue;
        }
        CHECK(r.main.executes == (denied ? 0 : 2));
        if (scenario == VIEW_COMPLETE || scenario == VIEW_EXACT_FIT) {
            CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED);
            CHECK(r.result.main.context_generation == 1 && is(r.records[7].data.decision.text, "18"));
            CHECK(r.main.progress_bytes > 1 && r.main.progress_bytes <= limit);
            limit = r.main.progress_bytes;
        } else {
            CHECK(!r.result.main.context_generation && r.main.calls == (scenario == VIEW_CANCEL_PREPARE ? 3 : 2));
            if (scenario == VIEW_CANCEL_PREPARE || scenario == VIEW_CANCEL_DESCRIBE) {
                CHECK(r.result.main.has_finish && r.result.main.finish == MU_CANCELLED);
                CHECK(r.main.discards == (scenario == VIEW_CANCEL_PREPARE));
            } else {
                int capacity = scenario == VIEW_NO_SPACE || scenario == VIEW_BYTE_SHORT || scenario == VIEW_SMALL_POOL;
                CHECK(r.result.main.error == MU_HOST_ABORTED);
                CHECK(r.result.error == (scenario == VIEW_NO_DISPATCH ? MU_SESSION_BUDGET :
                    capacity ? MU_SESSION_RESOURCE : MU_SESSION_POLICY));
            }
        }
    }
}

static mu_result_t full_fact(void *context, const mu_action_t *action, const mu_record_t *r, mu_fact_t *fact)
{
    fixture_t *f = context;
    CHECK(sample_fact(context, action, r, fact) == MU_OK);
    CHECK(snprintf(f->output, sizeof(f->output), "result=\"%d\"\n", number(fact->value)) > 0);
    if (f->large && (f->view != VIEW_LARGE_SUFFIX || !is(action->arguments, "first"))) {
        size_t n = strlen(f->output);
        memcpy(f->large, f->output, n);
        fact->full_value = bytes(f->large);
        fact->excerpt = f->view == VIEW_LARGE_EXCERPT ? fact->full_value : bytes(f->output);
        return MU_OK;
    }
    if (f->view == VIEW_EXCERPT || f->view == VIEW_LARGE_SUFFIX) {
        CHECK(snprintf(f->output, sizeof(f->output), "other unrelated text before result=\"%d\"\n", number(fact->value)) > 0);
        fact->excerpt = bytes(strstr(f->output, "result="));
    }
    fact->full_value = bytes(f->output);
    return MU_OK;
}

static int full_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                        size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    mu_json_t json = {0};
    mu_decision_evidence_t selected;
    yyjson_val *states;
    const char *value;
    if (f->calls < 2) return prepare(state, input, tools, count, request, cancel, out);
    ++f->calls;
    CHECK(mu_decision_query(f->lookup, request, bytes("first"), MU_EVIDENCE_LATEST, &selected) == MU_OK);
    CHECK(selected.kind == MU_EVIDENCE_RESULT && selected.record == 3 && is(selected.value, "7"));
    CHECK(mu_decision_query(f->lookup, request, bytes("first"), MU_EVIDENCE_CURRENT, &selected) == MU_OK);
    CHECK(selected.kind == MU_EVIDENCE_UNKNOWN && !selected.record && !selected.value.size);
    CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 512));
    states = yyjson_obj_get(yyjson_doc_get_root(json.doc), "states");
    /* The newer result is already available verbatim in the suffix. */
    CHECK(yyjson_arr_size(states) == 2 && yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(states, 1), "last"), "11"));
    value = mu_json_string(yyjson_obj_get(yyjson_arr_get_first(states), "last"));
    CHECK(!yyjson_obj_get(yyjson_arr_get(states, 1), "excerpt"));
    if (yyjson_obj_get(yyjson_arr_get_first(states), "excerpt")) {
        CHECK((f->view == VIEW_EXCERPT || f->view == VIEW_LARGE_FULL || f->view == VIEW_LARGE_SUFFIX) &&
              value && !strcmp(value, "7"));
        value = mu_json_string(yyjson_obj_get(yyjson_arr_get_first(states), "excerpt"));
    }
    CHECK(value && snprintf(f->output, sizeof(f->output), "%s", value) > 0);
    f->progress_bytes = input->summary.size;
    mu_json_close(&json);
    *out = (mu_model_output_t){.request_id = request->id, .text = bytes(f->output)};
    out->decision.kind = MU_DECISION_COMPLETE;
    return 0;
}

static size_t display_limits(size_t limit, size_t detail, const char *expected, view_case_t view)
{
    run_t r;
    char large[65537];
    mu_decision_memory_t memory = {.describe = full_fact, .context = &r.main};
    setup(&r, MU_MEMORY_DECISION, 3, 7);
    r.options.trigger_groups = 0; r.options.keep_groups = 1;
    r.config.summary_bytes = limit;
    memory.detail_bytes = detail;
    r.config.decision = r.main.lookup = &memory;
    r.main.view = view;
    if (view == VIEW_LARGE_FULL || view == VIEW_LARGE_EXCERPT || view == VIEW_LARGE_SUFFIX) {
        /* A rendering larger than the entire pool can never fit this view. */
        memset(large, 'x', sizeof(large)-1);
        large[sizeof(large)-1] = 0;
        CHECK(r.config.json_workspace_bytes < sizeof(large));
        r.main.large = large;
    }
    r.main_model.prepare = full_prepare;
    run(&r);
    CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
    if (!expected) {
        CHECK(r.result.error == MU_SESSION_RESOURCE && r.main.calls == 2 && !r.result.main.context_generation);
    } else {
        CHECK(!r.result.error && !r.result.main.error && r.result.main.finish == MU_COMPLETED);
        CHECK(is(r.records[7].data.decision.text, expected));
    }
    if (expected) CHECK(r.result.rejected_index_bytes == 0);
    return r.main.progress_bytes;
}

static size_t display_range(size_t limit, const char *expected, view_case_t view)
{
    return display_limits(limit, 0, expected, view);
}

static size_t inline_range(size_t limit, const char *expected)
{
    return display_range(limit, expected, VIEW_COMPLETE);
}

static void inline_budget(void)
{
    const char *full = "result=\"7\"\n";
    size_t expanded = inline_range(512, full), compact;
    CHECK(expanded > 1 && inline_range(expanded, full) == expanded);
    compact = inline_range(expanded-1, "7");
    CHECK(compact > 1 && compact < expanded && inline_range(compact, "7") == compact);
    inline_range(compact-1, NULL);
    CHECK(display_limits(512, expanded, full, VIEW_COMPLETE) == expanded);
    CHECK(display_limits(512, compact-1, "7", VIEW_COMPLETE) == compact);
    CHECK(display_limits(compact, 512, "7", VIEW_COMPLETE) == compact);
    display_limits(compact-1, 512, NULL, VIEW_COMPLETE);
    /* A one-byte miss after escaping must never leave a partial observation.
     * Scratch for the old range was already reused by the newer result. */
    expanded = display_range(512, "other unrelated text before result=\"7\"\n", VIEW_EXCERPT);
    {
        size_t selected = display_range(expanded-1, full, VIEW_EXCERPT);
        CHECK(compact < selected && selected < expanded);
        CHECK(display_range(selected, full, VIEW_EXCERPT) == selected);
        CHECK(display_range(selected-1, "7", VIEW_EXCERPT) == compact);
        /* A growing index must not consume a selected line's own allowance.
         * Both the encoded increment and the whole view have hard ceilings. */
        CHECK(display_limits(512, selected-compact, full, VIEW_EXCERPT) == selected);
        CHECK(display_limits(512, selected-compact-1, "7", VIEW_EXCERPT) == compact);
        CHECK(display_limits(selected, selected-compact, full, VIEW_EXCERPT) == selected);
        CHECK(display_limits(selected-1, selected-compact, "7", VIEW_EXCERPT) == compact);
        display_range(compact-1, NULL, VIEW_EXCERPT);
        CHECK(display_range(512, full, VIEW_LARGE_FULL) == selected);
        CHECK(display_range(512, "7", VIEW_LARGE_EXCERPT) == compact);
        CHECK(display_range(512, full, VIEW_LARGE_SUFFIX) == selected);
    }
}

static const char repeated_key[] = "a long command with \"quotes\" and a newline\nvariant A";
static const char distinct_key[] = "a long command with \"quotes\" and a newline\nvariant B";

static int event_validate(void *state, const mu_action_t *action)
{
    (void)state;
    return !is(action->name, "sample") && !is(action->name, "verify");
}

static mu_result_t event_fact(void *context, const mu_action_t *action, const mu_record_t *r, mu_fact_t *fact)
{
    (void)context;
    if (is(action->arguments, "lookup") || is(action->arguments, "suffix")) fact->kind = MU_FACT_OMIT;
    else {
        fact->key = bytes(is(action->arguments, "other") ? distinct_key : repeated_key);
        fact->value = r->data.observation.output;
    }
    return MU_OK;
}

static int event_execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    fixture_t *f = state;
    mu_bytes_t data;
    if (!is(request->data.action.action.arguments, "lookup")) return execute(state, request, cancel, out);
    ++f->executes;
    CHECK(mu_decision_resolve(f->lookup, request, 19, 3, &data) == MU_OK && is(data, "7"));
    CHECK(mu_decision_resolve(f->lookup, request, 19, 9, &data) == MU_OK && is(data, "11"));
    CHECK(mu_decision_resolve(f->lookup, request, 19, 12, &data) == MU_OK && is(data, "11"));
    CHECK(mu_decision_resolve(f->lookup, request, 16, 9, &data) == MU_REQUEST_MISMATCH);
    CHECK(mu_decision_resolve(f->lookup, request, 19, 18, &data) == MU_REQUEST_MISMATCH);
    CHECK(is(data, "11"));
    memcpy(f->output, data.data, data.size);
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, {(const unsigned char *)f->output, data.size}};
    return 0;
}

static int event_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                         size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    static const char *const calls[] = {"first", "other", "failed", "again", "again", "suffix", "lookup"};
    fixture_t *f = state;
    size_t turn = (size_t)f->calls++;
    (void)tools; (void)count; (void)cancel;
    *out = (mu_model_output_t){.request_id = request->id};
    if (turn == 6) {
        mu_json_t json = {0};
        yyjson_val *events, *row;
        size_t i, n;
        CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 1024));
        events = yyjson_obj_get(yyjson_doc_get_root(json.doc), "events");
        CHECK(yyjson_arr_size(events) == 5);
        yyjson_arr_foreach(events, i, n, row) {
            yyjson_val *key = yyjson_obj_get(row, "key"), *link = yyjson_obj_get(row, "key_from_record");
            CHECK(yyjson_get_uint(yyjson_obj_get(row, "record")) == 3 * (i + 1));
            CHECK(yyjson_equals_str(yyjson_obj_get(row, "tool"), i == 4 ? "verify" : "sample"));
            CHECK(yyjson_equals_str(yyjson_obj_get(row, "detail"), i ? "11" : "7"));
            CHECK(yyjson_equals_str(yyjson_obj_get(row, "status"), i == 2 ? "error" : "ok"));
            if (link) {
                CHECK(!key && (i == 2 || i == 3) && yyjson_get_uint(link) == 3);
                ++f->selected;
            } else CHECK(yyjson_equals_str(key, i == 1 ? distinct_key : repeated_key));
        }
        f->progress_bytes = input->summary.size;
        mu_json_close(&json);
    }
    if (turn == 7) {
        mu_bytes_t last = input->context->records[input->context->count - 1].data.observation.output;
        CHECK(snprintf(f->output, sizeof(f->output), "%d", number(last)) > 0);
        out->decision.kind = MU_DECISION_COMPLETE;
        out->text = bytes(f->output);
    } else {
        CHECK(turn < sizeof(calls) / sizeof(*calls));
        f->view = turn == 2 ? VIEW_ERROR : VIEW_COMPLETE;
        f->action = (mu_action_t){1, bytes(turn == 4 ? "verify" : "sample"), bytes(calls[turn])};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    }
    return 0;
}

static size_t event_run(mu_memory_mode_t mode, size_t limit, int links)
{
    run_t r;
    mu_decision_memory_t memory = {.describe = event_fact};
    const mu_tool_spec_t specs[] = {{.name = bytes("sample")}, {.name = bytes("verify")}};
    setup(&r, mode, 8, 7);
    r.options.keep_groups = 1;
    r.options.trigger_groups = mode == MU_MEMORY_CHECKPOINT ? 5 : 0;
    r.config.host.kernel.max_steps = 15;
    r.config.decision = r.main.lookup = &memory;
    r.config.summary_bytes = limit;
    r.tools.tools = specs;
    r.tools.tool_count = 2;
    r.tools.validate = event_validate;
    r.tools.execute = event_execute;
    r.main_model.prepare = event_prepare;
    run(&r);
    CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
    if (links < 0) {
        CHECK(r.result.error == MU_SESSION_RESOURCE && r.result.main.error == MU_HOST_ABORTED);
        CHECK(r.main.calls == 6 && r.main.executes == 6);
        CHECK(r.result.rejected_index_bytes == limit + 1);
    } else {
        CHECK(!r.result.rejected_index_bytes);
        CHECK(!r.result.error && !r.result.main.error && r.result.main.finish == MU_COMPLETED);
        CHECK(r.main.selected == (size_t)links && is(r.records[22].data.decision.text, "11"));
    }
    return r.main.progress_bytes;
}

static void event_budget(mu_memory_mode_t mode)
{
    size_t full = event_run(mode, 1024, 0), compact;
    CHECK(full && event_run(mode, full, 0) == full);
    compact = event_run(mode, full - 1, 2);
    CHECK(compact && compact < full && event_run(mode, compact, 2) == compact);
    event_run(mode, compact - 1, -1);
}

/* Old A, replacement A, B, C, back to A. The newest A requires a
 * lookup. Even an authorized lookup cannot see the older A or B. */
static mu_result_t version_fact(void *context, const mu_action_t *action, const mu_record_t *r, mu_fact_t *fact)
{
    fixture_t *f = context;
    if (is(action->arguments, "lookup")) {
        if (r->data.observation.status == MU_ACTION_OK) fact->kind = MU_FACT_OMIT;
        return MU_OK;
    }
    if (is(action->arguments, "audit")) return MU_OK;
    fact->key = bytes("api/unit");
    if (r->data.observation.status == MU_ACTION_OK)
        fact->kind = is(action->arguments, "head") || is(action->arguments, "edit") ? MU_FACT_INPUT : MU_FACT_RESULT;
    else if (r->data.observation.status == MU_ACTION_ERROR && f->view != VIEW_ERROR) {
        if (f->view == VIEW_ERROR_CAPACITY) {
            f->large[0] = (char)('0' + r->request_id);
            fact->value = bytes(f->large);
        }
        else if (f->view != VIEW_ERROR_REFERENCE) fact->value = r->data.observation.output;
    } else return MU_OK;
    if (fact->kind == MU_FACT_RESULT && !is(action->arguments, "first")) fact->value = r->data.observation.output;
    /* Reuse scratch and make only the byte after NUL distinguish versions. */
    f->output[0] = 'v'; f->output[1] = 0;
    f->output[2] = is(action->arguments, "B") || is(action->arguments, "edit") ? 'B' :
        is(action->arguments, "C") ? 'C' : 'A';
    if (fact->kind == MU_FACT_EVENT && f->view == VIEW_STALE_ERROR) f->output[2] = 'B';
    fact->version = (mu_bytes_t){(const unsigned char *)f->output, 3};
    return MU_OK;
}

/* Reuse a historical lookup during an append and again after a rebuild.
 * Neither an earlier model request nor an older revision can read the view. */
static int checkpoint_execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    fixture_t *f = state;
    mu_request_t stale = *request;
    mu_bytes_t data = bytes("unchanged");
    if (!is(request->data.action.action.arguments, "lookup")) return execute(state, request, cancel, out);
    ++f->executes;
    stale.data.action.model_request_id -= 2;
    CHECK(mu_decision_resolve(f->lookup, &stale, f->revision, 3, &data) == MU_REQUEST_MISMATCH);
    CHECK(mu_decision_resolve(f->lookup, request, f->revision == 16 ? 10 : 13, 3, &data) == MU_REQUEST_MISMATCH);
    CHECK(mu_decision_resolve(f->lookup, request, f->revision, 6, &data) == MU_REQUEST_MISMATCH);
    CHECK(is(data, "unchanged"));
    CHECK(mu_decision_resolve(f->lookup, request, f->revision, 3, &data) == MU_OK && is(data, "7"));
    memcpy(f->output, data.data, data.size);
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, {(const unsigned char *)f->output, data.size}};
    return 0;
}

static int checkpoint_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    size_t completed = (size_t)f->calls++, generation = completed ? (completed - 1) / 2 : 0;
    mu_decision_evidence_t value;
    (void)tools; (void)cancel;
    CHECK(count == 1 && input->generation == generation);
    CHECK(input->first_record == 1 + 6 * generation && input->source_revision == 1 + 3 * completed);
    CHECK(mu_decision_query(f->lookup, request, bytes("first"), MU_EVIDENCE_LATEST, &value) == MU_INVALID_STATE);
    if (f->view == VIEW_SOURCE_EMPTY || f->view == VIEW_SOURCE_DELETED) {
        mu_bytes_t key = bytes("guidance"), empty = bytes(""), deleted = {0};
        mu_bytes_t expected = f->view == VIEW_SOURCE_EMPTY ? empty : deleted;
        CHECK(mu_decision_source_visible(f->lookup, request->id, key, empty) ==
              (generation && f->view == VIEW_SOURCE_EMPTY));
        CHECK(mu_decision_source_visible(f->lookup, request->id, key, deleted) ==
              (generation && f->view == VIEW_SOURCE_DELETED));
        CHECK(!mu_decision_source_visible(f->lookup, request->id, bytes("other"), expected));
        CHECK(!mu_decision_source_visible(f->lookup, request->id + 1, key, expected));
        CHECK(!mu_decision_source_visible(f->lookup, request->id, key, bytes("old")));
    }
    if (!generation) CHECK(!input->summary.size);
    else {
        mu_json_t json = {0};
        CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 512));
        f->revision = (size_t)yyjson_get_uint(yyjson_obj_get(yyjson_doc_get_root(json.doc), "source_revision"));
        CHECK(f->revision == (generation == 1 ? 10u : 16u));
        mu_json_close(&json);
    }
    if (f->view == VIEW_CANCEL_PREPARE && completed == 4) *f->cancel = 1;
    *out = (mu_model_output_t){.request_id = request->id};
    if (completed == 6) {
        const mu_context_t *c = input->context;
        out->text = c->records[c->count-1].data.observation.output;
        out->decision.kind = MU_DECISION_COMPLETE;
    } else {
        f->action = (mu_action_t){1, bytes("sample"), bytes(!completed ? "first" : generation ? "lookup" : "second")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    }
    return 0;
}

/* At three committed groups the active view is too large. Dropping
 * one still fails. Two complete groups must be omitted to fit. */
static mu_model_measurement_t measure(void *state, const mu_model_input_t *input,
    const mu_tool_spec_t *tools, size_t count, const mu_request_t *request)
{
    fixture_t *f = state;
    size_t n = input->context->count;
    mu_model_capacity_t fit = MU_MODEL_FITS;
    CHECK(tools && count == 1 && request->id == 1u + 2u * (size_t)f->calls);
    CHECK(input->source_revision == 1u + 3u * (size_t)f->executes);
    ++f->rounds;
    if (f->view == VIEW_CANCEL_MEASURE) *f->cancel = 1;
    if (f->view == VIEW_BAD_MEASUREMENT) fit = MU_MODEL_UNMEASURED;
    if (f->view == VIEW_LAST_GROUP_TOO_LARGE && f->calls == 1) fit = MU_MODEL_WINDOW;
    if (f->calls == 3 || f->calls == 5) {
        if (f->view == VIEW_BAD_CANDIDATE && input->generation) fit = MU_MODEL_UNMEASURED;
        else if (n == 10) fit = MU_MODEL_WINDOW;
        else if (n == 7 || f->view == VIEW_NO_FIT) fit = MU_MODEL_EXCEEDS;
        else CHECK(n == 4 && input->summary.size);
    }
    return (mu_model_measurement_t){fit, n * 100u, n * 30u, 100, 400};
}

/* No intermediate candidate may make directory rules appear visible. */
static void selected_suffix(void *context, size_t first, int full_prefix)
{
    fixture_t *f = context;
    size_t done = f->selected++;
    CHECK(done == (size_t)f->calls);
    CHECK(first == (!done ? SIZE_MAX : done < 3 ? 1u : done < 5 ? 5u : 9u));
    CHECK(full_prefix == (done < 3));
}

/* Only private history causes pressure. Rebuilding must preserve the entire
 * public group and measure the newly visible lookup tool before preparation. */
static mu_model_measurement_t private_pressure(void *state, const mu_model_input_t *input,
    const mu_tool_spec_t *tools, size_t count, const mu_request_t *request)
{
    fixture_t *f = state;
    CHECK(input->first_record == 1 && input->generation == !!input->summary.size);
    CHECK(count == 1 + input->generation && is(tools->name, "sample"));
    if (input->generation) CHECK(is(tools[1].name, "lookup"));
    if (f->rounds++ == 0) {
        CHECK(request->id == 1 && input->context->count == 1 && !input->generation);
    } else {
        CHECK(request->id == 3 && input->context->count == 4 && input->source_revision == 4);
        CHECK(is(input->context->records[3].data.observation.output, "7"));
        if (!input->generation) return (mu_model_measurement_t){.fit=MU_MODEL_WINDOW};
    }
    return (mu_model_measurement_t){.fit=MU_MODEL_FITS};
}

static int after_rebuild(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    if (!f->calls) return checkpoint_prepare(state, input, tools, count, request, cancel, out);
    CHECK(f->calls++ == 1 && input->generation == 1 && input->first_record == 1);
    CHECK(input->summary.size && input->context->count == 4 && count == 2 && is(tools[1].name, "lookup"));
    *out = (mu_model_output_t){.request_id=request->id, .decision={.kind=MU_DECISION_COMPLETE},
                               .text=input->context->records[3].data.observation.output};
    return 0;
}

static void preserve_public_group(void)
{
    run_t r;
    mu_decision_memory_t memory = {.describe=sample_fact, .context=&r.main};
    mu_tool_spec_t specs[2] = {{.name=bytes("sample")}, {.name=bytes("lookup")}};
    setup(&r, MU_MEMORY_NATIVE, 2, 7);
    r.options.trigger_groups = 0;
    r.config.measure = private_pressure;
    r.config.selected = selected_suffix;
    r.config.selection_context = &r.main;
    r.main.rounds = 0;
    r.main_model.prepare = after_rebuild;
    r.config.decision = r.main.lookup = &memory;
    r.tools.tools = specs;
    r.tools.tool_count = 2;
    r.tools.summary_only_count = 1;
    run(&r);
    CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
    CHECK(r.result.main.finish == MU_COMPLETED && r.result.main.context_generation == 1);
    CHECK(r.main.rounds == 3 && r.main.selected == 2 && r.result.main_dispatches == 2);
    CHECK(r.main.executes == 1 && is(r.records[4].data.decision.text, "7"));
}

typedef enum { DECLINE_FIRST, DECLINE_NEXT, CANCEL_AFTER_OBSERVATION } admission_case_t;
typedef struct {
    admission_case_t scenario;
    int checks, published;
    int *cancel;
} admission_t;

static int admit_before_publication(void *context)
{
    admission_t *a = context;
    ++a->checks;
    return a->scenario != DECLINE_FIRST && !a->published;
}

static int observe_publication(void *context, const mu_context_t *batch)
{
    admission_t *a = context;
    if (batch->records->kind == MU_RECORD_OBSERVATION) {
        CHECK(batch->count == 1 && batch->records->request_id == 2 && is(batch->records->data.observation.output, "7"));
        ++a->published;
        if (a->scenario == CANCEL_AFTER_OBSERVATION) *a->cancel = 1;
    }
    return 0;
}

/* Admission closes at the first published observation. A refusal on the
 * next retrieved request must not consume a dispatch or create a decision. */
static void native_admission(run_t *r, mu_host_journal_t *journal, admission_case_t scenario)
{
    admission_t gate = {.scenario = scenario, .cancel = &r->cancel};
    mu_decision_memory_t memory = {.describe = sample_fact, .context = &r->main};
    int calls = scenario != DECLINE_FIRST;
    setup(r, MU_MEMORY_NATIVE, 7, 7);
    r->options.trigger_groups = 0;
    r->config.decision = r->main.lookup = &memory;
    r->main_model.prepare = checkpoint_prepare;
    r->config.measure = measure;
    r->config.host.journal = journal;
    r->config.host.observe = observe_publication;
    r->config.host.observer_context = &gate;
    r->config.host.reserve_model = admit_before_publication;
    r->config.host.budget_context = &gate;
    run(r);
    CHECK(!memory.private_snapshot && !r->result.summary_dispatches);
    CHECK(gate.checks == (scenario == DECLINE_NEXT ? 2 : 1) && gate.published == calls);
    CHECK(r->main.calls == calls && r->main.commits == calls && r->main.executes == calls);
    CHECK(r->result.main_dispatches == (size_t)calls && !r->result.main.pending.count);
    CHECK(r->result.main.context.count == (calls ? 4u : 1u));
    if (scenario == CANCEL_AFTER_OBSERVATION) {
        CHECK(r->result.error == MU_SESSION_OK && r->result.main.has_finish && r->result.main.finish == MU_CANCELLED);
    } else {
        CHECK(r->result.error == MU_SESSION_BUDGET && r->result.main.error == MU_HOST_BUDGET);
        CHECK(!r->result.main.has_finish && r->result.main.request_id == (calls ? 3u : 1u));
    }
}

static void native_session(void)
{
    run_t r;
    size_t i;
    const view_case_t cases[] = {VIEW_COMPLETE, VIEW_CANCEL_MEASURE, VIEW_BAD_MEASUREMENT,
                                 VIEW_LAST_GROUP_TOO_LARGE, VIEW_NO_FIT, VIEW_BAD_CANDIDATE};
    setup(&r, MU_MEMORY_NATIVE, 7, 7);
    r.options.trigger_groups = 0;
    r.main.rounds = 0;
    r.config.measure = measure;
    run(&r);
    CHECK(r.result.error == MU_SESSION_POLICY && !r.main.rounds);
    CHECK(!r.result.main_dispatches && !r.result.summary_dispatches && !r.main.executes);

    for (i = 0; i < sizeof(cases)/sizeof(*cases); ++i) {
        mu_decision_memory_t memory = {.describe=sample_fact, .context=&r.main};
        setup(&r, MU_MEMORY_NATIVE, 7, 7);
        r.options.trigger_groups = 0;
        r.config.host.kernel.max_steps = 13;
        r.config.decision = r.main.lookup = &memory;
        r.main.view = cases[i];
        r.main.rounds = 0;
        r.main_model.prepare = checkpoint_prepare;
        r.config.measure = measure;
        r.config.selected = selected_suffix;
        r.config.selection_context = &r.main;
        r.tools.execute = checkpoint_execute;
        run(&r);
        CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
        CHECK(r.main.selected == r.result.main_dispatches);
        CHECK(r.result.main_dispatches == (size_t)r.main.calls && r.main.commits == r.main.calls);
        if (cases[i] == VIEW_COMPLETE) {
            CHECK(r.result.main.finish == MU_COMPLETED && r.result.error == MU_SESSION_OK);
            CHECK(r.main.rounds == 13 && r.main.calls == 7 && r.main.executes == 6);
            CHECK(r.result.main.context_generation == 2 && is(r.records[19].data.decision.text, "7"));
            CHECK(r.result.peak_request_bytes == 700);
        } else if (cases[i] == VIEW_CANCEL_MEASURE) {
            CHECK(!r.main.calls && r.result.main.has_finish && r.result.main.finish == MU_CANCELLED);
        } else {
            CHECK(r.result.error == MU_SESSION_RESOURCE && !r.result.main.context_generation);
            CHECK(r.main.calls == (cases[i] == VIEW_BAD_MEASUREMENT ? 0 : cases[i] == VIEW_LAST_GROUP_TOO_LARGE ? 1 : 3));
            CHECK(r.main.calls == r.main.executes);
            CHECK(r.result.measurement.fit == (cases[i] == VIEW_LAST_GROUP_TOO_LARGE ? MU_MODEL_WINDOW :
                                                cases[i] == VIEW_NO_FIT ? MU_MODEL_EXCEEDS : MU_MODEL_UNMEASURED));
            if (cases[i] == VIEW_BAD_CANDIDATE) CHECK(r.main.rounds == 5);
        }
    }
}

static mu_model_measurement_t checkpoint_measure(void *state, const mu_model_input_t *input,
    const mu_tool_spec_t *tools, size_t count, const mu_request_t *request)
{
    fixture_t *f = state;
    size_t done = (size_t)f->calls;
    size_t generation = done < 4 ? 0 : (done - 2) / 2;
    CHECK(count == 1 && is(tools->name, "sample"));
    CHECK(request->id == 1 + done * 2 && input->generation == generation);
    CHECK(input->source_revision == 1 + 3 * done && input->first_record == 1 + 6 * generation);
    CHECK(input->context->count == 1 + 3 * done - 6 * generation);
    CHECK(!!input->summary.size == !!generation);
    if (done == 3 && f->view == VIEW_BAD_ENCODING) return (mu_model_measurement_t){.fit = MU_MODEL_UNMEASURED};
    if (done == 3 && f->view == VIEW_CANCEL_DESCRIBE) *f->cancel = 1;
    return (mu_model_measurement_t){.fit = done == 3 || done == 5 ? MU_MODEL_EXCEEDS : MU_MODEL_FITS};
}

static void checkpoint(mu_memory_mode_t mode)
{
    run_t r;
    size_t i;
    const view_case_t cases[] = {VIEW_COMPLETE, VIEW_NO_DISPATCH, VIEW_CANCEL_PREPARE, VIEW_VERSIONED_OK,
                                 VIEW_SOURCE_EMPTY, VIEW_SOURCE_DELETED, VIEW_BAD_ENCODING, VIEW_CANCEL_DESCRIBE};
    for (i = 0; i < sizeof(cases)/sizeof(*cases); ++i) {
        mu_decision_memory_t memory = {.describe = cases[i] == VIEW_VERSIONED_OK ? version_fact : sample_fact,
                                       .context = &r.main};
        setup(&r, mode, cases[i] == VIEW_NO_DISPATCH ? 4u : 7u, 7);
        r.options.trigger_groups = mode == MU_MEMORY_CAPACITY ? 0u : 2u;
        r.options.keep_groups = 1;
        if (mode == MU_MEMORY_CAPACITY) r.config.measure = checkpoint_measure;
        r.config.host.kernel.max_steps = 13;
        r.config.decision = r.main.lookup = &memory;
        r.main.view = cases[i];
        r.main_model.prepare = checkpoint_prepare;
        r.tools.execute = checkpoint_execute;
        run(&r);
        CHECK(!memory.private_snapshot && !r.result.summary_dispatches);
        if (cases[i] == VIEW_BAD_ENCODING || cases[i] == VIEW_CANCEL_DESCRIBE) {
            CHECK(r.main.executes == 3 && r.main.calls == 3 && r.result.main_dispatches == 3);
            CHECK(!r.result.main.context_generation && !r.main.discards);
            if (cases[i] == VIEW_CANCEL_DESCRIBE)
                CHECK(r.result.main.has_finish && r.result.main.finish == MU_CANCELLED);
            else
                CHECK(r.result.main.error == MU_HOST_ABORTED && r.result.error ==
                    (mode == MU_MEMORY_CAPACITY ? MU_SESSION_RESOURCE : MU_SESSION_POLICY));
        } else if (cases[i] == VIEW_NO_DISPATCH)
            CHECK(r.result.error == MU_SESSION_BUDGET && r.main.calls == 4 && r.main.executes == 4);
        else if (cases[i] == VIEW_CANCEL_PREPARE)
            CHECK(r.result.main.has_finish && r.result.main.finish == MU_CANCELLED &&
                  r.main.calls == 5 && r.main.executes == 4 && r.main.discards == 1);
        else if (cases[i] == VIEW_VERSIONED_OK)
            CHECK(r.result.error == MU_SESSION_POLICY && r.main.calls == 3 && r.main.executes == 3);
        else {
            CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED);
            CHECK(r.main.executes == 6 && r.result.main.context_generation == 2);
            CHECK(is(r.records[19].data.decision.text, "7"));
        }
    }
}

static int version_execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    fixture_t *f = state;
    mu_bytes_t data = bytes("unchanged");
    mu_decision_evidence_t selected;
    if (!is(request->data.action.action.arguments, "lookup")) return execute(state, request, cancel, out);
    ++f->executes;
    CHECK(mu_decision_query(f->lookup, request, bytes("api/unit"), MU_EVIDENCE_LATEST,
                            &selected) == MU_INVALID_ARGUMENT);
    CHECK(mu_decision_resolve(f->lookup, request, 16, 3, &data) == MU_REQUEST_MISMATCH);
    CHECK(mu_decision_resolve(f->lookup, request, 16, 9, &data) == MU_REQUEST_MISMATCH);
    CHECK(mu_decision_resolve(f->lookup, request, 13, f->selected, &data) == MU_REQUEST_MISMATCH);
    CHECK(is(data, "unchanged"));
    CHECK(mu_decision_resolve(f->lookup, request, 16, f->selected, &data) == MU_OK);
    CHECK(data.size < sizeof(f->output));
    memcpy(f->output, data.data, data.size);
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, {(const unsigned char *)f->output, data.size}};
    return 0;
}

static int version_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                           size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    static const char *const calls[] = {"old", "first", "B", "C", "head", "lookup"};
    fixture_t *f = state;
    mu_decision_evidence_t selected = {.record = 77};
    mu_bytes_t key = bytes("api/unit");
    (void)tools; (void)cancel;
    CHECK(count == 1 && f->calls < 7);
    *out = (mu_model_output_t){.request_id = request->id};
    if (!input->generation) {
        CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_CURRENT, &selected) == MU_INVALID_STATE);
        CHECK(selected.record == 77);
    }
    if (f->calls == 5) {
        mu_json_t json = {0};
        yyjson_val *row, *current;
        mu_request_t stale = *request;
        stale.id -= 2;
        CHECK(mu_decision_query(f->lookup, &stale, key, MU_EVIDENCE_CURRENT, &selected) == MU_REQUEST_MISMATCH);
        CHECK(mu_decision_query(f->lookup, request, bytes(""), MU_EVIDENCE_CURRENT, &selected) == MU_INVALID_ARGUMENT);
        CHECK(mu_decision_query(f->lookup, request, key, (mu_evidence_time_t)7, &selected) == MU_INVALID_ARGUMENT);
        CHECK(selected.record == 77);
        CHECK(mu_decision_query(f->lookup, request, bytes("API/unit"), MU_EVIDENCE_LATEST, &selected) == MU_OK);
        CHECK(selected.kind == MU_EVIDENCE_UNKNOWN && !selected.record && !selected.value.size);
        CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_LATEST, &selected) == MU_OK);
        CHECK(selected.source_revision == 16 && selected.kind == MU_EVIDENCE_RESULT &&
              selected.record == 12 && selected.value.size);
        CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_CURRENT, &selected) == MU_OK);
        CHECK(selected.source_revision == 16 && selected.kind == MU_EVIDENCE_RESULT && !selected.value.size);
        /* The A result is reusable, but it predates this return to A. */
        f->selected = selected.record;
        CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_AFTER_INPUT, &selected) == MU_OK);
        CHECK(selected.source_revision == 16 && selected.kind == MU_EVIDENCE_UNCHECKED &&
              selected.record == 15 && !selected.value.size);
        CHECK(mu_json_read(&json, input->summary.data, input->summary.size, 512));
        row = yyjson_arr_get_first(yyjson_obj_get(yyjson_doc_get_root(json.doc), "states"));
        CHECK(yyjson_equals_str(yyjson_obj_get(row, "applicability"), "changed"));
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "input_record")) == 15);
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "record")) == 12);
        current = yyjson_obj_get(row, "current");
        CHECK(!yyjson_obj_get(current, "value") && yyjson_get_uint(yyjson_obj_get(current, "record")) == 6);
        CHECK(f->selected == yyjson_get_uint(yyjson_obj_get(current, "record")));
        f->progress_bytes = input->summary.size;
        mu_json_close(&json);
    }
    if (f->calls == 6) {
        const mu_record_t *last = &input->context->records[input->context->count-1];
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_OK);
        out->decision.kind = MU_DECISION_COMPLETE;
        out->text = last->data.observation.output;
    } else {
        f->action = (mu_action_t){1, bytes("sample"), bytes(calls[f->calls])};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    }
    ++f->calls;
    return 0;
}

static void rollback(mu_host_journal_t *journal, run_t *r, size_t limit, int first, mu_session_error_t expected)
{
    mu_decision_memory_t memory = {.describe = version_fact, .context = &r->main};
    setup(r, MU_MEMORY_DECISION, 7, first);
    r->options.trigger_groups = 0; r->options.keep_groups = 2;
    r->config.host.kernel.max_steps = 13;
    r->config.host.journal = journal;
    r->config.summary_bytes = limit;
    r->config.decision = r->main.lookup = &memory;
    r->main_model.prepare = version_prepare;
    r->tools.execute = version_execute;
    run(r);
    CHECK(!memory.private_snapshot && !r->result.summary_dispatches);
    CHECK(r->result.error == expected);
    if (expected == MU_SESSION_RESOURCE) {
        CHECK(r->main.calls == 5 && r->main.executes == 5);
    } else {
        const mu_context_t *c = &r->result.main.context;
        CHECK(!r->result.error && !r->result.main.error && r->result.main.finish == MU_COMPLETED);
        CHECK(r->main.calls == 7 && r->main.executes == 6 && r->main.progress_bytes > 1);
        CHECK(number(c->records[c->count-1].data.decision.text) == first);
    }
    r->main.lookup = r->config.decision = NULL;
}

/* A later attempt can fail or be denied after the same input passed.
 * Exercise it in the raw suffix and again after it leaves the window. */
static int recheck_approve(void *context, const mu_action_t *action)
{
    fixture_t *f = context;
    return !(f->view == VIEW_DENIED && is(action->arguments, "first")) &&
           !(f->view == VIEW_DENIED_LOOKUP && is(action->arguments, "lookup"));
}

static int recheck_execute(void *state, const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    fixture_t *f = state;
    mu_bytes_t args = request->data.action.action.arguments, data;
    (void)cancel;
    ++f->executes;
    *out = (mu_tool_output_t){request->id, MU_ACTION_OK, bytes("PASS")};
    if (is(args, "lookup")) {
        CHECK(mu_decision_resolve(f->lookup, request, f->revision, f->selected, &data) == MU_OK);
        CHECK(data.size <= sizeof(f->output));
        memcpy(f->output, data.data, data.size);
        out->output = (mu_bytes_t){(const unsigned char *)f->output, data.size};
    } else if (is(args, "first")) {
        if (f->view == VIEW_COMPLETE || f->view == VIEW_DENIED_LOOKUP || f->view == VIEW_LOOKUP_EDIT)
            out->output = bytes(f->first ? "PASS" : "FAIL");
        else {
            out->status = MU_ACTION_ERROR;
            out->output = bytes("exit=1");
            if (f->view == VIEW_ERROR) out->output = bytes("interrupted");
            if (f->view == VIEW_ERROR_MESSAGE) out->output = bytes("PASS");
        }
    } else if (is(args, "audit") && f->view == VIEW_ERROR_REFERENCE) {
        /* The event is still in the suffix. A reference does not exist yet. */
        CHECK(mu_decision_resolve(f->lookup, request, 10, 9, &data) == MU_REQUEST_MISMATCH);
    }
    return 0;
}

/* Only this fixture defines exit=1 as a failed check. A successful lookup
 * cannot turn an error whose diagnostic reads PASS into a passing result. */
static const char *recheck_answer(fixture_t *f, const mu_model_input_t *input, const mu_request_t *request)
{
    mu_decision_evidence_t e, reusable;
    mu_bytes_t key = bytes("api/unit"), value;
    CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_AFTER_INPUT, &e) == MU_OK);
    CHECK(e.source_revision == input->source_revision);
    if (f->calls == 2) {
        CHECK(e.kind == MU_EVIDENCE_RESULT && e.record == 6 && is(e.value, "PASS"));
        return NULL;
    }
    if (e.kind == MU_EVIDENCE_UNCHECKED) {
        /* The receipt is authentic, but the preceding edit in this same
         * batch means that the retrieved pass is no longer applicable. */
        const mu_record_t *last = &input->context->records[input->context->count - 1];
        CHECK(f->view == VIEW_LOOKUP_EDIT && f->calls == 5 && f->selected == 9);
        CHECK(e.source_revision == 18 && e.record == 16 && !e.value.size);
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_OK);
        CHECK(is(last->data.observation.output, "PASS"));
        return "UNKNOWN";
    }
    if (e.kind != MU_EVIDENCE_RESULT) {
        CHECK(mu_decision_query(f->lookup, request, key, MU_EVIDENCE_CURRENT, &reusable) == MU_OK);
        CHECK(reusable.kind == MU_EVIDENCE_RESULT && reusable.record == 6 && is(reusable.value, "PASS"));
    }
    if (e.kind == MU_EVIDENCE_UNKNOWN) {
        CHECK(!e.record && !e.value.size);
        return f->calls == 3 ? NULL : "UNKNOWN";
    }
    CHECK((e.kind == MU_EVIDENCE_ERROR || e.kind == MU_EVIDENCE_RESULT) && e.record == 9);
    if (f->calls == 3) return NULL;
    value = e.value;
    if (!value.size) {
        const mu_record_t *last = &input->context->records[input->context->count - 1];
        if (f->calls == 4) {
            f->revision = e.source_revision;
            f->selected = e.record;
            return NULL;
        }
        CHECK(last->kind == MU_RECORD_OBSERVATION && e.record == f->selected);
        if (last->data.observation.status != MU_ACTION_OK) return "UNKNOWN";
        value = last->data.observation.output;
    }
    if (e.kind == MU_EVIDENCE_ERROR) return is(value, "exit=1") ? "FAIL" : "UNKNOWN";
    if (is(value, "PASS")) return "PASS";
    return is(value, "FAIL") ? "FAIL" : "UNKNOWN";
}

static int recheck_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                           size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    static const char *const calls[] = {"head", "old", "first", "audit", "lookup"};
    fixture_t *f = state;
    const char *answer = NULL;
    (void)tools; (void)cancel;
    CHECK(count == 1 && f->calls <= 5);
    *out = (mu_model_output_t){.request_id = request->id};
    if (f->calls >= 2) answer = recheck_answer(f, input, request);
    if (answer) {
        out->decision.kind = MU_DECISION_COMPLETE;
        out->text = bytes(answer);
    } else if (f->calls == 4 && f->view == VIEW_LOOKUP_EDIT) {
        static const mu_action_t batch[] = {
            {1, {(const unsigned char *)"sample", 6}, {(const unsigned char *)"edit", 4}},
            {2, {(const unsigned char *)"sample", 6}, {(const unsigned char *)"lookup", 6}}
        };
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, batch, 2};
    } else {
        CHECK(f->calls < 5);
        f->action = (mu_action_t){1, bytes("sample"), bytes(calls[f->calls])};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    }
    ++f->calls;
    return 0;
}

static void recheck(mu_host_journal_t *journal, run_t *r, view_case_t view, int pass,
                    const char *expected, int executions)
{
    mu_decision_memory_t memory = {.describe = version_fact, .context = &r->main};
    int lookup = view == VIEW_COMPLETE || view == VIEW_DENIED_LOOKUP ||
                 view == VIEW_ERROR_REFERENCE || view == VIEW_LOOKUP_EDIT;
    char large[65537];
    setup(r, MU_MEMORY_DECISION, 6, pass);
    if (view == VIEW_ERROR_CAPACITY) {
        memset(large, 'e', sizeof(large)-1);
        large[sizeof(large)-1] = 0;
        r->main.large = large;
    }
    r->options.trigger_groups = 0; r->options.keep_groups = 1;
    r->config.host.kernel.max_steps = 11;
    if (view == VIEW_LOOKUP_EDIT) {
        r->main_model.max_actions = r->config.host.kernel.max_actions = 2;
        r->config.host.kernel.max_steps = 12;
    }
    r->config.host.journal = journal;
    r->config.host.authorize = recheck_approve; r->config.host.authorization_context = &r->main;
    r->config.decision = r->main.lookup = &memory;
    r->main.view = view; r->main_model.prepare = recheck_prepare;
    r->tools.execute = recheck_execute;
    run(r);
    r->main.lookup = r->config.decision = NULL;
    CHECK(!memory.private_snapshot && !r->result.summary_dispatches && r->main.executes == executions);
    if (view == VIEW_ERROR_CAPACITY) {
        CHECK(r->result.error == MU_SESSION_RESOURCE && r->result.main.error == MU_HOST_ABORTED && r->main.calls == 3);
        return;
    }
    CHECK(!r->result.error && !r->result.main.error && r->result.main.finish == MU_COMPLETED);
    CHECK(r->main.calls == (lookup ? 6 : 5));
    CHECK(r->main.selected == (lookup ? 9u : 0u));
    CHECK(is(r->records[r->result.main.context.count - 1].data.decision.text, expected));
}

/* All three errors remain in the raw suffix. Their public outputs survive,
 * but only the final diagnostic has to fit in the private query state. */
static int series_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                          size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    (void)tools; (void)cancel;
    CHECK(count == 1);
    *out = (mu_model_output_t){.request_id = request->id};
    if (f->calls < 4) {
        f->action = (mu_action_t){1, bytes("sample"), bytes(f->calls ? "first" : "head")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
    } else {
        mu_decision_evidence_t e;
        CHECK(input->first_record == 4 && input->source_revision == 13);
        CHECK(mu_decision_query(f->lookup, request, bytes("api/unit"), MU_EVIDENCE_AFTER_INPUT, &e) == MU_OK);
        CHECK(e.kind == MU_EVIDENCE_ERROR && e.record == 12 && e.value.size == 24576);
        f->large[0] = 'x';
        CHECK(e.value.data[0] == '8');
        out->decision.kind = MU_DECISION_COMPLETE;
    }
    ++f->calls;
    return 0;
}

static void bounded_errors(void)
{
    run_t r;
    mu_decision_memory_t memory = {.describe = version_fact, .context = &r.main};
    char diagnostic[24577];
    memset(diagnostic, 'e', sizeof(diagnostic)-1);
    diagnostic[sizeof(diagnostic)-1] = 0;
    setup(&r, MU_MEMORY_DECISION, 5, 0);
    r.options.trigger_groups = 0; r.options.keep_groups = 3;
    r.config.host.kernel.max_steps = 9;
    r.config.decision = r.main.lookup = &memory;
    r.main.view = VIEW_ERROR_CAPACITY; r.main.large = diagnostic;
    r.main_model.prepare = series_prepare; r.tools.execute = recheck_execute;
    run(&r);
    CHECK(!memory.private_snapshot && !r.result.error && !r.result.main.error);
    CHECK(r.result.main.finish == MU_COMPLETED && r.main.calls == 5 && r.main.executes == 4);
    for (size_t i = 6; i <= 12; i += 3) {
        CHECK(r.records[i].data.observation.status == MU_ACTION_ERROR);
        CHECK(is(r.records[i].data.observation.output, "exit=1"));
    }
}

static void adaptive(void)
{
    run_t r;
    mu_host_journal_t journal = {NULL, 0, fail_publication, NULL};
    size_t limit;
    setup_adaptive(&r, 4096, 4); run(&r);
    limit = r.main.progress_bytes;
    CHECK(limit > 1 && !r.summary.calls && r.result.main.finish == MU_COMPLETED);
    setup_adaptive(&r, limit, 4); run(&r);
    CHECK(!r.result.error && !r.result.summary_dispatches && !r.result.summary_has_finish);
    CHECK(r.main.progress_bytes == limit && r.result.main.context_generation == 1);
    CHECK(r.result.main.finish == MU_COMPLETED && is(r.records[10].data.decision.text, "29"));
    setup_adaptive(&r, limit-1, 5); run(&r);
    CHECK(!r.result.error && r.summary.calls == 1 && r.summary.progress_bytes == limit && !r.main.progress_bytes);
    CHECK(r.result.main.finish == MU_COMPLETED && is(r.records[10].data.decision.text, "29"));
    setup_adaptive(&r, limit-1, 3); run(&r);
    CHECK(r.result.error == MU_SESSION_BUDGET && !r.summary.calls && !r.result.main.context_generation);
    setup_adaptive(&r, limit-1, 5); r.summary.fault = 6; run(&r);
    CHECK(r.result.error == MU_SESSION_SUMMARY && r.summary.calls == 1 && r.main.calls == 3);
    CHECK(!r.result.main.context_generation && r.result.main.error == MU_HOST_ABORTED);
    setup_adaptive(&r, limit, 5); r.config.json_workspace_bytes = 1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && !r.summary.calls && r.main.calls == 3);
    setup_adaptive(&r, limit-1, 5); r.config.summary_input_bytes = 1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && !r.summary.calls && r.main.calls == 3);
    setup_adaptive(&r, limit, 4); r.main.fault = 1; run(&r);
    CHECK(r.result.main.finish == MU_CANCELLED && !r.result.main.context_generation && r.main.discards == 1);
    setup_adaptive(&r, limit, 4); r.config.host.journal = &journal; run(&r);
    CHECK(r.result.main.error == MU_HOST_JOURNAL && r.result.main.context_generation == 1);
    CHECK(r.main.calls == 4 && r.main.executes == 3 && !r.summary.calls);
}
#ifdef MU_WITH_STORE
static int missing(void *context, size_t first, size_t count, mu_record_t *records, unsigned char *pool, size_t size)
{
    (void)context; (void)records; (void)pool; (void)size;
    CHECK(first == 1 && count == 6);
    return 1;
}

static int rolling_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                           size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    fixture_t *f = state;
    const mu_context_t *c = input->context;
    size_t done = (size_t)f->calls++, generation = done ? (done-1)/2 : 0, i;
    (void)tools; (void)cancel;
    CHECK(count == 1 && request->id == 2*done+1 && is(c->records[0].data.user, "task"));
    CHECK(input->generation == generation && input->source_revision == 3*done+1 && !input->summary.size);
    CHECK(input->first_record == 6*generation+1 && c->count == 1+3*(done-2*generation));
    for (i = 1; i < c->count; i += 3) {
        const mu_record_t *g = c->records+i;
        size_t model = 4*generation+2*((i-1)/3)+1;
        CHECK(g[0].request_id == model && is(g[0].data.decision.text, "step"));
        CHECK(g[1].request_id == model && is(g[1].data.action.name, "sample") && is(g[1].data.action.arguments, "second"));
        CHECK(g[2].request_id == model+1 && number(g[2].data.observation.output) == 11);
    }
    out->request_id = request->id;
    if (done == (size_t)f->rounds) {
        out->decision.kind = MU_DECISION_COMPLETE;
        CHECK(snprintf(f->output, sizeof(f->output), "%d", number(c->records[c->count-1].data.observation.output)) > 0);
        out->text = bytes(f->output);
    } else {
        f->action = (mu_action_t){1, bytes("sample"), bytes("second")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
        out->text = bytes("step");
    }
    return 0;
}

static void cold_window(void)
{
    char dir[] = MU_TEST_TMP "/mu-window-cold-XXXXXX", work[] = MU_TEST_TMP "/mu-window-work-XXXXXX", path[128];
    mu_store_t *s = NULL;
    mu_host_journal_t journal;
    size_t id;
    run_t r;
    CHECK(mkdtemp(dir) && mkdtemp(work));
    setup(&r, MU_MEMORY_WINDOW, 49, 7);
    r.options.trigger_groups = 2; r.options.keep_groups = 1;
    r.main.rounds = 48; r.config.host.kernel.max_steps = 97;
    r.main_model.prepare = rolling_prepare;
    r.storage.record_capacity = 12; r.storage.byte_capacity = 576;
    CHECK(!mu_store_open(dir, work, 1, &s) && !mu_store_start(s, 0, "task", "sample", &journal, &id));
    r.config.host.journal = &journal;
    run(&r);
    CHECK(r.result.main.error == MU_HOST_NO_ERROR && r.result.main.finish == MU_COMPLETED);
    CHECK(r.main.executes == 48 && r.result.main.context_generation == 23 && r.result.main.archived_records == 138);
    CHECK(r.result.main.context.count == 8 && is(r.records[7].data.decision.text, "11"));
    CHECK(!mu_store_finish(s, &r.result) && !mu_store_close(s));
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
    CHECK(!unlink(path) && !rmdir(dir) && !rmdir(work));
}

static int check_handoff(void *context, const char *json)
{
    mu_json_t item = {0};
    yyjson_val *root;
    int *summaries = context;
    CHECK(mu_json_read(&item, json, strlen(json), 4096));
    root = yyjson_doc_get_root(item.doc);
    CHECK(!yyjson_get_uint(yyjson_obj_get(root, "stream")));
    if (yyjson_equals_str(yyjson_obj_get(root, "kind"), "derived_summary")) ++*summaries;
    mu_json_close(&item);
    return 0;
}

typedef struct { int runs, states, attempts; } admission_report_t;

static int inspect_admission(void *context, const char *text)
{
    admission_report_t *report = context;
    mu_json_t json = {0};
    yyjson_val *row, *kind;
    CHECK(mu_json_read(&json, text, strlen(text), 4096));
    row = yyjson_doc_get_root(json.doc);
    kind = yyjson_obj_get(row, "kind");
    if (yyjson_equals_str(kind, "run")) {
        ++report->runs;
        CHECK(yyjson_get_sint(yyjson_obj_get(row, "finish")) == -1);
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "host_error")) == MU_HOST_BUDGET);
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "session_error")) == MU_SESSION_BUDGET);
    } else if (yyjson_equals_str(kind, "attempt")) {
        ++report->attempts;
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "request")) == (size_t)report->attempts);
    } else if (yyjson_equals_str(kind, "task_state")) {
        ++report->states;
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "charged")) == 1);
    }
    mu_json_close(&json);
    return 0;
}

static void journaled_admission(void)
{
    char dir[] = MU_TEST_TMP "/mu-admit-XXXXXX", work[] = MU_TEST_TMP "/mu-admit-work-XXXXXX", path[128];
    mu_store_t *store = NULL;
    mu_host_journal_t journal;
    mu_receipt_t receipt = {0};
    mu_store_pending_t pending;
    mu_record_t record;
    unsigned char pool[32];
    admission_report_t report = {0};
    size_t id;
    run_t r;
    CHECK(mkdtemp(dir) && mkdtemp(work) && !mu_store_open(dir, work, 1, &store));
    CHECK(!mu_store_fund(store, 0, 7, &receipt) && !mu_store_start(store, 0, "task", NULL, &journal, &id));
    native_admission(&r, &journal, DECLINE_NEXT);
    CHECK(!mu_store_finish(store, &r.result) && !mu_store_pending(store, &pending) && !pending.run);
    CHECK(!receipt.uncertain && receipt.budget.charged == 1);
    CHECK(!journal.read(journal.context, 3, 1, &record, pool, sizeof(pool)));
    CHECK(record.kind == MU_RECORD_OBSERVATION && record.request_id == 2 && is(record.data.observation.output, "7"));
    CHECK(!mu_store_visit(store, MU_STORE_INSPECT, 0, 0, inspect_admission, &report));
    CHECK(report.runs == 1 && report.states == 1 && report.attempts == 2);
    CHECK(!mu_store_close(store));
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
    CHECK(!unlink(path) && !rmdir(dir) && !rmdir(work));
}

static void cold_summary(void)
{
    char dir[] = MU_TEST_TMP "/mu-session-cold-XXXXXX", work[] = MU_TEST_TMP "/mu-session-work-XXXXXX", path[128];
    mu_store_t *store = NULL;
    mu_host_journal_t journal;
    mu_record_t cold[12];
    unsigned char pool[256];
    size_t id = 0;
    run_t r;
    int fault;
    CHECK(mkdtemp(dir) && mkdtemp(work));
    for (fault = 0; fault <= 3; ++fault) {
        int summaries = 0;
        setup(&r, MU_MEMORY_SUMMARY, fault == 3 ? 3u : 7u, 7);
        r.main.rounds = 4; r.config.host.kernel.max_steps = 9;
        /* Nine slots hold the live prefix plus one worst-case model result,
         * but not all fourteen records. Neither record nor byte capacity grows. */
        r.storage.record_capacity = 9;
        r.storage.byte_capacity = 575;
        CHECK(!mu_store_open(dir, work, !id, &store));
        CHECK(!mu_store_start(store, id, "task", "sample", &journal, &id));
        if (fault == 1) journal.read = missing;
        if (fault == 2) journal.read = NULL;
        r.config.host.journal = &journal;
        run(&r);
        CHECK(!mu_store_finish(store, &r.result));
        CHECK(!mu_store_visit(store, MU_STORE_HANDOFF, id, 0, check_handoff, &summaries));
        CHECK(summaries == (fault != 3));
        if (!fault) {
            CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED);
            CHECK(r.result.main.archived_records == 12 && r.result.main.context.count == 2);
            CHECK(r.main.calls == 5 && r.main.executes == 4 && r.summary.calls == 2);
            CHECK(is(r.records[1].data.decision.text, "40") && r.result.main.context_generation == 2);
            CHECK(!journal.read(store, 1, 12, cold, pool, sizeof(pool)));
            CHECK(number(cold[2].data.observation.output) == 7 && number(cold[11].data.observation.output) == 11);
            CHECK(journal.read(store, 1, 12, cold, pool, 1) && journal.read(store, 7, 12, cold, pool, sizeof(pool)));
        } else if (fault == 1) {
            CHECK(r.result.error == MU_SESSION_ARCHIVE && r.result.main.error == MU_HOST_ABORTED);
            CHECK(r.main.calls == 4 && r.summary.calls == 1 && r.result.main.archived_records == 6);
        } else if (fault == 2) {
            CHECK(r.result.main.error == MU_HOST_CAPACITY && r.result.main.archived_records == 0);
            CHECK(r.main.calls == 3 && r.main.executes == 2);
        } else {
            CHECK(r.result.error == MU_SESSION_BUDGET && r.summary.calls == 1 && r.main.calls == 2);
            CHECK(r.result.summary_has_finish && r.result.summary_finish == MU_COMPLETED);
            CHECK(!r.result.main.context_generation && !r.result.main.archived_records);
        }
        CHECK(!mu_store_close(store));
    }
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
    CHECK(!unlink(path) && !rmdir(dir) && !rmdir(work));
}
#endif

int main(void)
{
    run_t r;
    size_t budget;
    int first, fault;
    adaptive(); decision(); checkpoint(MU_MEMORY_CHECKPOINT); checkpoint(MU_MEMORY_CAPACITY);
    native_session(); preserve_public_group(); inline_budget(); bounded_errors();
    native_admission(&r, NULL, DECLINE_FIRST);
    native_admission(&r, NULL, DECLINE_NEXT);
    native_admission(&r, NULL, CANCEL_AFTER_OBSERVATION);
    event_budget(MU_MEMORY_DECISION);
    event_budget(MU_MEMORY_CHECKPOINT);
    recheck(NULL, &r, VIEW_COMPLETE, 1, "PASS", 5);
    recheck(NULL, &r, VIEW_COMPLETE, 0, "FAIL", 5);
    recheck(NULL, &r, VIEW_DENIED_LOOKUP, 1, "UNKNOWN", 4);
    recheck(NULL, &r, VIEW_LOOKUP_EDIT, 1, "UNKNOWN", 6);
    recheck(NULL, &r, VIEW_DENIED, 1, "UNKNOWN", 3);
    recheck(NULL, &r, VIEW_ERROR, 1, "UNKNOWN", 4);
    recheck(NULL, &r, VIEW_KNOWN_ERROR, 0, "FAIL", 4);
    recheck(NULL, &r, VIEW_STALE_ERROR, 0, "UNKNOWN", 4);
    recheck(NULL, &r, VIEW_ERROR_REFERENCE, 0, "FAIL", 5);
    recheck(NULL, &r, VIEW_ERROR_MESSAGE, 0, "UNKNOWN", 4);
    recheck(NULL, &r, VIEW_ERROR_CAPACITY, 0, NULL, 3);
    rollback(NULL, &r, 512, 7, MU_SESSION_OK);
    rollback(NULL, &r, r.main.progress_bytes-1, 7, MU_SESSION_RESOURCE);
#ifdef MU_WITH_STORE
    cold_summary(); cold_window(); journaled_admission();
    {
        char dir[] = MU_TEST_TMP "/mu-match-XXXXXX", work[] = MU_TEST_TMP "/mu-match-work-XXXXXX", path[128];
        mu_store_t *s = NULL;
        mu_host_journal_t journal;
        size_t id;
        CHECK(mkdtemp(dir) && mkdtemp(work));
        CHECK(!mu_store_open(dir, work, 1, &s) && !mu_store_start(s, 0, "task", "sample", &journal, &id));
        rollback(&journal, &r, 512, 9, MU_SESSION_OK);
        CHECK(r.result.main.archived_records == 12);
        CHECK(!mu_store_finish(s, &r.result) && !mu_store_close(s));
        CHECK(!mu_store_open(dir, work, 0, &s) && !mu_store_start(s, id, "task", "sample", &journal, &id));
        recheck(&journal, &r, VIEW_ERROR_REFERENCE, 0, "FAIL", 5);
        CHECK(r.result.main.archived_records == 12);
        CHECK(!mu_store_finish(s, &r.result) && !mu_store_close(s));
        CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
        CHECK(!unlink(path) && !rmdir(dir) && !rmdir(work));
    }
#endif
    for (first = 7; first <= 9; first += 2) {
        char answer[32]; CHECK(snprintf(answer, sizeof(answer), "%d", first + 11) > 0);
        setup(&r, MU_MEMORY_KEEP, 4, first); run(&r);
        CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED);
        CHECK(r.summary.calls == 0 && r.main.calls == 3 && r.main.executes == 2 && r.result.main.context_generation == 0);
        CHECK(is(r.records[7].data.decision.text, answer));
        setup(&r, MU_MEMORY_SUMMARY, 4, first); run(&r);
        CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED && r.result.main.context.count == 8);
        CHECK(r.summary.calls == 1 && r.summary.commits == 1 && r.summary.closes == 1);
        CHECK(r.main.calls == 3 && r.main.executes == 2 && r.result.main.context_generation == 1);
        CHECK(is(r.records[7].data.decision.text, answer) && number(r.records[3].data.observation.output) == first);
        CHECK(number(r.records[6].data.observation.output) == 11);
    }
    /* A successful summary can precede a proposal on the last kernel step.
     * The proposal is committed, but there is no step left to execute it. */
    setup(&r, MU_MEMORY_SUMMARY, 4, 7);
    r.main.rounds = 3;
    r.config.host.kernel.max_steps = 5;
    run(&r);
    CHECK(r.result.error == MU_SESSION_OK && r.result.main.error == MU_HOST_NO_ERROR);
    CHECK(r.result.main.has_finish && r.result.main.finish == MU_BUDGET_EXHAUSTED);
    CHECK(r.result.summary_has_finish && r.result.summary_finish == MU_COMPLETED);
    CHECK(r.result.main_dispatches == 3 && r.result.summary_dispatches == 1);
    CHECK(r.main.calls == 3 && r.summary.calls == 1 && r.main.executes == 2);
    CHECK(r.result.main.context_generation == 1 && r.result.main.context.count == 9);
    CHECK(r.records[8].kind == MU_RECORD_ACTION && r.records[8].request_id == 5);

    /* The second compaction cannot dispatch. The first auxiliary Host is
     * still the last one that actually ran, even though the main Host aborts. */
    setup(&r, MU_MEMORY_SUMMARY, 5, 7); r.main.rounds = 4; r.config.host.kernel.max_steps = 9; run(&r);
    CHECK(r.result.error == MU_SESSION_BUDGET && r.result.main.error == MU_HOST_ABORTED);
    CHECK(r.result.main_dispatches == 4 && r.result.summary_dispatches == 1 && r.summary.calls == 1);
    CHECK(r.result.main.context_generation == 1 && r.summary.commits == 1 && r.summary.closes == 1);
    CHECK(r.result.summary_has_finish && r.result.summary_finish == MU_COMPLETED && r.result.summary_error == MU_HOST_NO_ERROR);

    setup(&r, MU_MEMORY_SUMMARY, 7, 7); r.main.rounds = 4; r.config.host.kernel.max_steps = 9; run(&r);
    CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_COMPLETED && r.result.main.context_generation == 2);
    CHECK(r.result.main.context.count == 14 && is(r.records[13].data.decision.text, "40"));
    CHECK(r.main.calls == 5 && r.main.executes == 4 && r.summary.calls == 2 && r.summary.closes == 2);
    CHECK(r.result.main_dispatches == 5 && r.result.summary_dispatches == 2);
    setup(&r, MU_MEMORY_WINDOW, 4, 7); run(&r);
    CHECK(r.result.error == MU_SESSION_OK && r.result.main.finish == MU_REFUSED && r.summary.calls == 0);
    CHECK(r.result.main.context.count == 8 && r.result.main.context_generation == 1);
    for (budget = 0; budget < 4; ++budget) {
        setup(&r, MU_MEMORY_SUMMARY, budget, 7); run(&r);
        CHECK(r.result.error == MU_SESSION_BUDGET && r.result.main.error == MU_HOST_ABORTED);
        CHECK(r.result.main.context_generation == 0 && r.result.main_dispatches + r.result.summary_dispatches == budget);
        CHECK(r.main.calls == (budget > 2 ? 2 : (int)budget) && r.main.executes == r.main.calls);
        CHECK(r.summary.calls == (budget == 3 ? 1 : 0));
    }
    for (fault = 1; fault <= 6; ++fault) {
        setup(&r, MU_MEMORY_SUMMARY, 8, 7); r.summary.fault = fault; run(&r);
        CHECK(r.result.error == MU_SESSION_SUMMARY && r.main.calls == 2 && r.main.executes == 2);
        CHECK(r.result.main.context_generation == 0 && r.result.main.context.count == 7);
        CHECK(r.summary.calls == 1 && r.result.main_dispatches == 2 && r.result.summary_dispatches == 1);
        if (fault == 3) CHECK(r.result.main.has_finish && r.result.main.finish == MU_CANCELLED && r.summary.discards == 1);
        else CHECK(r.result.main.error == MU_HOST_ABORTED);
        if (fault == 4) {
            CHECK(r.result.unclosed_summary == &r.summary && r.summary.closes == 1);
            CHECK(r.summary_model.close(r.result.unclosed_summary) == 0);
        } else CHECK(r.result.unclosed_summary == NULL && r.summary.closes == 1);
    }
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.config.summary_bytes = 1; run(&r);
    CHECK(r.result.error == MU_SESSION_SUMMARY && r.main.calls == 2 && r.summary.calls == 1);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.config.summary_input_bytes = 1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && r.main.calls == 2 && r.summary.calls == 0);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.config.json_workspace_bytes = 1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && r.main.calls == 2 && r.summary.calls == 0);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.storage.byte_capacity = 515; run(&r);
    CHECK(r.result.main.error == MU_HOST_CAPACITY && r.main.calls == 0 && r.result.main_dispatches == 1);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.main.fault = 4; run(&r);
    CHECK(r.result.main.error == MU_HOST_CLEANUP && r.result.main.unclosed_model == &r.main && r.main.closes == 1);
    CHECK(r.main_model.close(r.result.main.unclosed_model) == 0);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.summary_model.max_actions = (size_t)-1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && r.summary.calls == 0 && r.summary.closes == 0 && r.main.calls == 2);
    setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.summary_model.max_bytes = (size_t)-1; run(&r);
    CHECK(r.result.error == MU_SESSION_RESOURCE && r.summary.calls == 0 && r.summary.closes == 0 && r.main.calls == 2);
    {
        unsigned char before[sizeof(r.result)];
        setup(&r, MU_MEMORY_SUMMARY, 4, 7); r.config.summary_bytes = (size_t)-1;
        memset(&r.result, 0x77, sizeof(r.result)); memcpy(before, &r.result, sizeof(before));
        CHECK(mu_session_run(&r.config, &r.main_model, &r.summary_model, &r.tools, &r.storage,
                             bytes("task"), &r.result) == MU_SIZE_OVERFLOW);
        CHECK(!memcmp(before, &r.result, sizeof(before)) && r.main.calls == 0 && r.main.closes == 0);
        r.config.summary_bytes = 512; r.storage.record_capacity = (size_t)-1;
        CHECK(mu_session_run(&r.config, &r.main_model, &r.summary_model, &r.tools, &r.storage,
                             bytes("task"), &r.result) == MU_SIZE_OVERFLOW);
        CHECK(!memcmp(before, &r.result, sizeof(before)) && r.main.calls == 0 && r.main.closes == 0);
    }
    puts("memory session tests passed");
    return 0;
}
