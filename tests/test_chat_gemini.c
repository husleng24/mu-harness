#include "models/protocols/chat_completions/chat.h"
#include "models/gemini/gemini.h"
#include "shared/json.h"
#include "check.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define J_REPLY(reason, message) "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"" reason "\",\"message\":" message "}]}"
#define J_TEXT "{\"role\":\"assistant\",\"content\":\"done\"}"
#define J_CALL "{\"id\":\"c\",\"type\":\"function\",\"function\":{\"name\":\"read_file\",\"arguments\":\"{}\"}}"
#define J_ACTIONS(calls) "{\"role\":\"assistant\",\"content\":null,\"tool_calls\":[" calls "]}"
#define G_REPLY(reason, parts) "{\"candidates\":[{\"finishReason\":\"" reason "\",\"content\":{\"role\":\"model\",\"parts\":[" parts "]}}]}"
#define G_TEXT "{\"text\":\"done\"}"
#define G_CALL "{\"functionCall\":{\"name\":\"read_file\",\"id\":\"c\",\"args\":{}}}"

typedef struct {
    const char *wire;
    size_t posts, request_bytes;
    int gemini, replay;
    mu_chat_config_t chat;
    mu_gemini_config_t google;
} fixture_t;
static mu_bytes_t bytes(const char *v) { return (mu_bytes_t){(const unsigned char *)v, strlen(v)}; }
static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    fixture_t *f = context;
    (void)cancel;
    if (f->replay) {
        mu_json_t json = {0}; yyjson_val *messages, *parts; size_t i;
        CHECK(mu_json_read(&json, body, strlen(body), MU_GEMINI_JSON_CAP));
        messages = yyjson_obj_get(yyjson_doc_get_root(json.doc), "contents");
        CHECK(yyjson_arr_size(messages) == 3);
        parts = yyjson_obj_get(yyjson_arr_get(messages, 1), "parts");
        CHECK(yyjson_arr_size(parts) == 2);
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(parts, 0), "thoughtSignature"), "signature-one"));
        parts = yyjson_obj_get(yyjson_arr_get(messages, 2), "parts");
        CHECK(yyjson_arr_size(parts) == 2);
        for (i = 0; i < 2; ++i) {
            yyjson_val *fn = yyjson_obj_get(yyjson_arr_get(parts, i), "functionResponse"), *result = yyjson_obj_get(fn, "response");
            CHECK(yyjson_obj_get(fn, "id") == NULL && yyjson_equals_str(yyjson_obj_get(fn, "name"), "same"));
            CHECK(yyjson_equals_str(yyjson_obj_get(result, "output"), i ? "two" : "one"));
            CHECK(yyjson_equals_str(yyjson_obj_get(result, "status"), i ? "denied" : "error"));
            CHECK(yyjson_equals_str(yyjson_obj_get(result, "error"), i ? "denied" : "error"));
        }
        mu_json_close(&json);
    }
    ++f->posts; f->request_bytes = strlen(body);
    *size = strlen(f->wire); CHECK(*size <= capacity);
    memcpy(response, f->wire, *size); *status = 200; return MU_HTTP_OK;
}
static mu_model_adapter_t model(fixture_t *f)
{
#ifdef MU_WITH_GEMINI
    if (f->gemini) { f->google = (mu_gemini_config_t){"policy", 4096, f, post}; return mu_gemini_model(&f->google); }
#endif
#ifdef MU_WITH_CHAT
    f->chat = (mu_chat_config_t){"explicit-model", "policy", 4096, f, post, NULL, NULL}; return mu_chat_model(&f->chat);
#else
    CHECK(0); return (mu_model_adapter_t){0};
#endif
}
static mu_model_output_t prepare(mu_model_adapter_t *adapter, void *state, const mu_context_t *context)
{
    mu_request_t request = {0}; mu_model_output_t out; mu_cancel_t cancel = {0};
    mu_model_input_t input = { .context = context };
    request.kind = MU_MODEL_REQUEST; request.id = context->count == 1 ? 5u : 8u;
    CHECK(adapter->prepare(state, &input, NULL, 0, &request, &cancel, &out) == 0 && out.request_id == request.id);
    return out;
}
static const char *expect(int gemini, const char *wire, mu_decision_kind_t expected)
{
    const char *failure = NULL;
    fixture_t f = {0}; mu_record_t record = {0}; mu_context_t context = {&record, 1};
    mu_model_adapter_t adapter; mu_model_output_t out; void *state = NULL;
    f.gemini = gemini; f.wire = wire; adapter = model(&f);
    record.kind = MU_RECORD_USER; record.data.user = bytes("task");
    CHECK(adapter.open(adapter.configuration, &state) == 0 && state != NULL);
    out = prepare(&adapter, state, &context);
    if (out.decision.kind != expected) fprintf(stderr, "protocol=%s fixture=%.180s\n", gemini ? "gemini" : "chat", wire);
    CHECK(out.decision.kind == expected && f.posts == 1);
    CHECK(out.text.size <= adapter.max_bytes);
    if (expected == MU_DECISION_FAILURE || expected == MU_DECISION_REFUSE) CHECK(out.decision.count == 0 && out.decision.actions == NULL);
    if (expected == MU_DECISION_ACTIONS) CHECK(out.decision.count > 0 && out.decision.count <= 8);
#ifdef MU_WITH_CHAT
    if (!gemini && expected == MU_DECISION_FAILURE) {
        failure = mu_chat_failure_code(out.text);
        CHECK(strcmp(failure, "unknown") != 0);
    }
#endif
    adapter.discard(state); CHECK(adapter.close(state) == 0);
    return failure;
}
#ifdef MU_WITH_CHAT
static void chat_request_bounds(void)
{
    fixture_t f = {.wire = J_REPLY("stop", J_TEXT)};
    mu_model_adapter_t adapter = model(&f);
    mu_record_t user = {.kind = MU_RECORD_USER, .data.user = bytes("task")};
    mu_context_t context = {&user, 1};
    mu_model_input_t input = {.context = &context};
    mu_request_t request = {.kind = MU_MODEL_REQUEST, .id = 1};
    mu_cancel_t cancel = {0};
    mu_model_output_t out;
    unsigned char *description = malloc(MU_CHAT_JSON_CAP);
    mu_tool_spec_t tool = {bytes("probe"), {description, 1}, bytes("{\"type\":\"object\"}")};
    void *state;
    CHECK(description && adapter.open(adapter.configuration, &state) == 0);
    memset(description, 'x', MU_CHAT_JSON_CAP);
    /* Measure fixed overhead so a changed request envelope tests the same boundary. */
    CHECK(!adapter.prepare(state, &input, &tool, 1, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_COMPLETE && f.posts == 1 &&
          f.request_bytes > 1 && f.request_bytes < MU_CHAT_JSON_CAP);
    adapter.discard(state);
    tool.description.size += MU_CHAT_JSON_CAP - f.request_bytes;
    CHECK(!adapter.prepare(state, &input, &tool, 1, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_COMPLETE && f.posts == 2 && f.request_bytes == MU_CHAT_JSON_CAP);
    adapter.discard(state);
    ++tool.description.size;
    CHECK(!adapter.prepare(state, &input, &tool, 1, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == 2 &&
          !strcmp(mu_chat_failure_code(out.text), "request_capacity"));
    adapter.discard(state);
    tool.description.size = 1;
    tool.parameters_schema = bytes("[]");
    CHECK(!adapter.prepare(state, &input, &tool, 1, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == 2 && !strcmp(mu_chat_failure_code(out.text), "request"));
    adapter.discard(state);
    CHECK(!adapter.close(state));
    free(description);
}

static void flash_continuity(void)
{
    fixture_t f = {.wire = J_REPLY("stop", J_TEXT)};
    mu_chat_config_t config = {"deepseek-flash", "policy", 4096, &f, post, "high", NULL};
    mu_model_adapter_t a = mu_chat_native(&config);
    mu_record_t r[4] = {{.kind = MU_RECORD_USER, .data.user = bytes("x")}};
    mu_context_t context = {r, 1};
    mu_model_input_t input = {.context = &context};
    mu_request_t request = {.kind = MU_MODEL_REQUEST, .id = 5};
    mu_model_output_t out;
    mu_model_measurement_t first, m;
    void *state = NULL;
    unsigned char *text = malloc(MU_CHAT_NATIVE_REQUEST_CAP);
    char *wire = malloc(MU_CHAT_WIRE_CAP);
    size_t i, j, base, prefix;
    {
        mu_model_adapter_t ordinary = mu_chat_model(&config);
        CHECK(text && wire && mu_chat_measurement(&a) && mu_chat_measurement(&ordinary));
        CHECK(!mu_chat_measurement(NULL) && !mu_chat_measurement(&(mu_model_adapter_t){0}));
    }
    memset(text, 'x', MU_CHAT_NATIVE_REQUEST_CAP);
    config.model = "other";
    CHECK(a.open(a.configuration, &state) && !state);
    config.model = "deepseek-flash";
    CHECK(!a.open(a.configuration, &state));
    first = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
    CHECK(first.fit == MU_MODEL_FITS && first.output_reserve == 4096 && first.window == 1000000);
    CHECK(first.request_bytes > 1 && first.request_bytes < 1024 && first.input_tokens > 0);
    base = first.request_bytes - 1;
    r[0].data.user.data = text;
    for (i = MU_CHAT_JSON_CAP; i <= MU_CHAT_WIRE_CAP; i *= 2) {
        for (j = i - 1; j <= i + 1; ++j) {
            r[0].data.user.size = j - base;
            m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
            CHECK(m.fit == MU_MODEL_FITS && m.request_bytes == j && f.posts == 0);
        }
    }
    /* Choose a cold request whose estimate fills the shared window
     * exactly after reserving output. One more byte exceeds the budget. */
    i = ((first.window - first.output_reserve) / 9) * 24;
    r[0].data.user.size = i - base;
    m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
    CHECK(m.fit == MU_MODEL_FITS && m.input_tokens + m.output_reserve == m.window);
    ++r[0].data.user.size;
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_WINDOW);
    /* A large input with no previous usage can exhaust tokens or local bytes
     * independently. Neither the measurement nor a refused prepare can post. */
    r[0].data.user.size = MU_CHAT_NATIVE_REQUEST_CAP - base;
    m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
    CHECK(m.fit == MU_MODEL_WINDOW && m.request_bytes == MU_CHAT_NATIVE_REQUEST_CAP);
    out = prepare(&a, state, &context);
    CHECK(out.decision.kind == MU_DECISION_FAILURE && !strcmp(mu_chat_failure_code(out.text), "context_window"));
    a.discard(state);
    ++r[0].data.user.size;
    m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
    CHECK(m.fit == MU_MODEL_EXCEEDS && m.request_bytes == MU_CHAT_NATIVE_REQUEST_CAP + 1u);
    out = prepare(&a, state, &context);
    CHECK(out.decision.kind == MU_DECISION_FAILURE && !strcmp(mu_chat_failure_code(out.text), "request_capacity"));
    a.discard(state);
    CHECK(!f.posts);

    /* A committed prompt count already covers the old request and its reply
     * includes private text. Charge only new tool results on the next turn. */
    r[0].data.user.size = MU_CHAT_WIRE_CAP + 1u;
    strcpy(wire, "{\"usage\":{\"prompt_tokens\":300000,\"completion_tokens\":30000},"
                 "\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\","
                 "\"message\":{\"role\":\"assistant\",\"reasoning_content\":\"");
    prefix = strlen(wire);
    i = 3 * MU_CHAT_JSON_CAP;
    memset(wire + prefix, 'p', i);
    strcpy(wire + prefix + i, "\",\"tool_calls\":[" J_CALL "]}}]}");
    f.wire = wire;
    out = prepare(&a, state, &context);
    CHECK(f.posts == 1 && f.request_bytes > MU_CHAT_WIRE_CAP && out.decision.kind == MU_DECISION_ACTIONS);
    CHECK(out.usage.known && !a.commit(state));
    r[1] = (mu_record_t){.kind = MU_RECORD_DECISION, .request_id = 5};
    r[1].data.decision.kind = MU_DECISION_ACTIONS;
    r[2] = (mu_record_t){.kind = MU_RECORD_ACTION, .request_id = 5};
    r[2].data.action = (mu_action_t){1, bytes("read_file"), bytes("{}")};
    r[3] = (mu_record_t){.kind = MU_RECORD_OBSERVATION, .request_id = 7};
    r[3].data.observation.model_request_id = 5;
    r[3].data.observation.action_id = 1;
    r[3].data.observation.status = MU_ACTION_OK;
    r[3].data.observation.output = bytes("result");
    request.id = 8;
    context.count = 4;
    m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
    CHECK(m.fit == MU_MODEL_FITS && m.request_bytes > MU_CHAT_WIRE_CAP + i);
    CHECK(m.input_tokens > 330000 && m.input_tokens < 331000 && f.posts == 1);
    f.wire = J_REPLY("stop", J_TEXT);
    out = prepare(&a, state, &context);
    CHECK(f.posts == 2 && f.request_bytes == m.request_bytes && out.decision.kind == MU_DECISION_COMPLETE);
    a.discard(state);
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).input_tokens == m.input_tokens);
    CHECK(!a.close(state));
    free(text);
    free(wire);
}

static mu_http_result_t inspect_snapshot(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    fixture_t *f = context;
    mu_json_t request = {0}, envelope = {0};
    yyjson_val *messages, *last, *content, *root, *budget;
    CHECK(mu_json_read(&request, body, strlen(body), MU_CHAT_NATIVE_REQUEST_CAP));
    messages = yyjson_obj_get(yyjson_doc_get_root(request.doc), "messages");
    last = yyjson_arr_get_last(messages);
    CHECK(yyjson_arr_size(messages) == (f->posts == 0 ? 2u : f->posts == 1 ? 4u : 3u));
    CHECK(yyjson_equals_str(yyjson_obj_get(last, "role"), f->posts == 1 ? "tool" : "user"));
    if (f->posts) CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(messages, 1), "content"),
                                         "{\"task\":\"original\"} "));
    content = yyjson_obj_get(last, "content");
    CHECK(mu_json_read(&envelope, yyjson_get_str(content), yyjson_get_len(content), MU_CHAT_NATIVE_REQUEST_CAP));
    root = yyjson_doc_get_root(envelope.doc);
    budget = yyjson_obj_get(root, "budget");
    CHECK(mu_json_tree(root) && yyjson_is_uint(yyjson_obj_get(budget, "left")));
    CHECK(yyjson_get_uint(yyjson_obj_get(yyjson_doc_get_root(request.doc), "max_tokens")) ==
          (f->posts == 1 ? 7u : 4096u));
    if (f->posts == 1) CHECK(yyjson_get_uint(yyjson_obj_get(budget, "max_tokens")) == 7);
    CHECK(yyjson_get_uint(yyjson_obj_get(budget, "left")) == (f->posts ? 0u : 1u));
    if (!f->posts) CHECK(yyjson_equals_str(yyjson_obj_get(root, "task"), "original"));
    else if (f->posts == 1) {
        CHECK(yyjson_equals_str(yyjson_obj_get(last, "tool_call_id"), "c"));
        CHECK(yyjson_equals_str(yyjson_obj_get(root, "output"), "{\"budget\":999}"));
    } else CHECK(yyjson_equals_str(yyjson_obj_get(root, "kind"), "mu_context_projection"));
    mu_json_close(&envelope);
    mu_json_close(&request);
    return post(context, body, cancel, response, capacity, size, status);
}

static void flash_snapshot(void)
{
    fixture_t f = {.wire = "{\"usage\":{\"prompt_tokens\":2000,\"completion_tokens\":11},"
                           "\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\","
                           "\"message\":" J_ACTIONS(J_CALL) "}]}"};
    char snapshot[1024] = "{\"left\":1,\"left\":2}";
    mu_chat_config_t config = {"deepseek-flash", "policy", 4096, &f, inspect_snapshot, "high", snapshot};
    mu_model_adapter_t a = mu_chat_native(&config);
    mu_record_t records[4] = {
        {.kind=MU_RECORD_USER, .data.user=bytes("{\"task\":\"original\"} ")},
        {.kind=MU_RECORD_DECISION, .request_id=5, .data.decision.kind=MU_DECISION_ACTIONS},
        {.kind=MU_RECORD_ACTION, .request_id=5, .data.action={1, bytes("read_file"), bytes("{}")}},
        {.kind=MU_RECORD_OBSERVATION, .request_id=7, .data.observation={.model_request_id=5,
            .action_id=1, .status=MU_ACTION_OK, .output=bytes("{\"budget\":999}")}}
    };
    mu_context_t context = {records, 1};
    mu_model_input_t input = {.context = &context};
    mu_request_t request = {.kind=MU_MODEL_REQUEST, .id=5};
    mu_model_output_t out;
    mu_model_measurement_t m;
    mu_cancel_t cancel = {0};
    void *state;
    size_t turn;
    CHECK(!a.open(a.configuration, &state));
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_UNMEASURED);
    CHECK(prepare(&a, state, &context).decision.kind == MU_DECISION_FAILURE && !f.posts);
    a.discard(state);
    {
        const char *invalid[] = {"0", "-1", "1.0", "true", "null", "4097", "1,\"max_tokens\":1"};
        size_t i;
        for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
            snprintf(snapshot, sizeof(snapshot), "{\"max_tokens\":%s}", invalid[i]);
            CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_UNMEASURED);
            CHECK(prepare(&a, state, &context).decision.kind == MU_DECISION_FAILURE && !f.posts);
            a.discard(state);
        }
    }
    /* This first snapshot exceeds the entire next request. Its removal
     * must not invalidate coverage of the remaining metered prefix. */
    memset(snapshot, ' ', sizeof(snapshot));
    strcpy(snapshot + sizeof(snapshot) - sizeof("{\"left\":1}"), "{\"left\":1}");
    records[0].data.user = bytes("{\"budget\":false}");
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_UNMEASURED);
    records[0].data.user = bytes("{\"task\":\"original\"} ");
    for (turn = 0; turn < 3; ++turn) {
        if (turn == 1) {
            strcpy(snapshot, "{\"left\":0,\"max_tokens\":7}");
            f.wire = J_REPLY("stop", J_TEXT);
            context.count = 4;
            request.id = 8;
        } else if (turn == 2) {
            strcpy(snapshot, "{\"left\":0}");
            input.generation = 1;
            input.source_revision = 4;
            input.first_record = 1;
        }
        m = mu_chat_measurement(&a)(state, &input, NULL, 0, &request);
        CHECK(m.fit == MU_MODEL_FITS && f.posts == turn);
        CHECK(m.output_reserve == (turn == 1 ? 7u : 4096u));
        if (turn == 1) CHECK(m.request_bytes < sizeof(snapshot) && m.input_tokens > 2011);
        if (turn == 2) CHECK(m.input_tokens < 2011);
        CHECK(!a.prepare(state, &input, NULL, 0, &request, &cancel, &out));
        CHECK(f.request_bytes == m.request_bytes && f.posts == turn + 1);
        CHECK(out.decision.kind == (turn ? MU_DECISION_COMPLETE : MU_DECISION_ACTIONS));
        if (turn == 1) a.discard(state);
        else CHECK(!a.commit(state));
    }
    CHECK(!a.close(state));
}

static void flash_new_generation(void)
{
    fixture_t f = {.wire = "{\"usage\":{\"prompt_tokens\":995900,\"completion_tokens\":100},"
                           "\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\","
                           "\"message\":" J_ACTIONS(J_CALL) "}]}"};
    mu_chat_config_t config = {"deepseek-flash", "policy", 4096, &f, post, NULL, NULL};
    mu_model_adapter_t a = mu_chat_native(&config);
    mu_record_t records[4] = {
        {.kind=MU_RECORD_USER, .data.user=bytes("test")},
        {.kind=MU_RECORD_DECISION, .request_id=5, .data.decision.kind=MU_DECISION_ACTIONS},
        {.kind=MU_RECORD_ACTION, .request_id=5, .data.action={1, bytes("read_file"), bytes("{}")}},
        {.kind=MU_RECORD_OBSERVATION, .request_id=7, .data.observation={.model_request_id=5,
            .action_id=1, .status=MU_ACTION_OK, .output=bytes("saved")}}
    };
    mu_context_t context = {records, 1};
    mu_model_input_t input = {.context = &context}, replacement = {.context = &context,
                              .generation=1, .source_revision=4, .first_record=1};
    mu_request_t request = {.kind=MU_MODEL_REQUEST, .id=8};
    mu_model_output_t out;
    mu_cancel_t cancel = {0};
    void *state;
    CHECK(!a.open(a.configuration, &state));
    out = prepare(&a, state, &context);
    CHECK(out.decision.kind == MU_DECISION_ACTIONS && !a.commit(state));
    context.count = 4;
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_WINDOW);
    CHECK(mu_chat_measurement(&a)(state, &replacement, NULL, 0, &request).fit == MU_MODEL_FITS);
    CHECK(f.posts == 1);
    f.wire = J_REPLY("stop", J_TEXT);
    CHECK(!a.prepare(state, &replacement, NULL, 0, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_COMPLETE && !out.usage.known && f.posts == 2);
    a.discard(state);
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_WINDOW);
    CHECK(!a.prepare(state, &replacement, NULL, 0, &request, &cancel, &out));
    CHECK(out.decision.kind == MU_DECISION_COMPLETE && !a.commit(state));
    CHECK(mu_chat_measurement(&a)(state, &input, NULL, 0, &request).fit == MU_MODEL_UNMEASURED);
    CHECK(!a.close(state));
}

static void chat_protocol(void)
{
    {
        fixture_t f = {0}; mu_model_adapter_t adapter = model(&f); void *state = NULL;
        const char *bad_effort[] = {"", "with space", "bad\nvalue", "\x80"}; size_t j; char oversized[129];
        for (j = 0; j < sizeof(bad_effort) / sizeof(bad_effort[0]); ++j) {
            f.chat.reasoning_effort = bad_effort[j];
            CHECK(adapter.open(adapter.configuration, &state) != 0 && state == NULL && f.posts == 0);
        }
        memset(oversized, 'x', 127); oversized[127] = 0; f.chat.reasoning_effort = oversized;
        CHECK(adapter.open(adapter.configuration, &state) == 0 && state != NULL && f.posts == 0);
        CHECK(adapter.close(state) == 0); state = NULL;
        oversized[127] = 'x'; oversized[128] = 0;
        CHECK(adapter.open(adapter.configuration, &state) != 0 && state == NULL && f.posts == 0);
    }
    const char *bad[] = {
        "", "{", "{}", "[]", J_REPLY("length", J_TEXT), J_REPLY("network_error", J_TEXT), J_REPLY("unknown", J_TEXT),
        J_REPLY("stop", J_ACTIONS(J_CALL)), J_REPLY("tool_calls", J_TEXT),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\" \\n\\t\"}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":null,\"reasoning_content\":\"private\"}"),
        J_REPLY("stop", "{\"role\":\"user\",\"content\":\"done\"}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":[{\"text\":\"done\"}]}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\",\"audio\":{}}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\",\"function_call\":{}}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\\u0000y\"}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\",\"content\":\"y\"}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\",\"reasoning_content\":{}}"),
        J_REPLY("stop", "{\"role\":\"assistant\",\"content\":\"x\",\"encrypted_content\":5}"),
        J_REPLY("tool_calls", J_ACTIONS(J_CALL "," J_CALL)),
        J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"type\":\"mcp\",\"function\":{\"name\":\"read_file\",\"arguments\":\"{}\"}}")),
        J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"type\":\"function\",\"function\":{\"name\":\"read_file\",\"arguments\":\"[]\"}}")),
        J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"type\":\"function\",\"function\":{\"name\":\"read_file\",\"arguments\":\"{\\\"x\\\":{\\\"a\\\":1,\\\"a\\\":2}}\"}}")),
        J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"type\":\"function\",\"index\":1,\"function\":{\"name\":\"read_file\",\"arguments\":\"{}\"}}")),
        J_REPLY("tool_calls", J_ACTIONS("{\"type\":\"function\",\"function\":{\"name\":\"read_file\",\"arguments\":\"{}\"}}")),
        J_REPLY("stop", J_TEXT) "{}",
        "{\"id\":\"r\",\"choices\":[{\"index\":1,\"finish_reason\":\"stop\",\"message\":" J_TEXT "}]}",
        "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"stop\",\"message\":" J_TEXT "},{}]}",
        "{\"id\":\"r\",\"choices\":[],\"choices\":[]}",
        "{\"id\":\"r\",\"object\":\"chat.completion.chunk\",\"choices\":[]}"
    };
    size_t i;
    for (i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) expect(0, bad[i], MU_DECISION_FAILURE);
    CHECK(strcmp(mu_chat_failure_code(bytes("private")), "unknown") == 0);
    CHECK(strcmp(expect(0, J_REPLY("length", J_ACTIONS(J_CALL)), MU_DECISION_FAILURE), "length") == 0);
    CHECK(strcmp(expect(0, J_REPLY("tool_calls", J_ACTIONS(J_CALL "," J_CALL)), MU_DECISION_FAILURE), "duplicate_id") == 0);
    CHECK(strcmp(expect(0, J_REPLY("stop", "{\"role\":\"assistant\",\"function_call\":{}}"),
                        MU_DECISION_FAILURE), "unsupported_field") == 0);
    CHECK(strcmp(expect(0, J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"type\":\"function\","
                        "\"function\":{\"name\":\"read_file\",\"arguments\":\"[]\"}}")),
                        MU_DECISION_FAILURE), "arguments") == 0);
    expect(0, J_REPLY("stop", J_TEXT), MU_DECISION_COMPLETE);
    expect(0, J_REPLY("tool_calls", J_ACTIONS(J_CALL)), MU_DECISION_ACTIONS);
    expect(0, J_REPLY("tool_calls", J_ACTIONS("{\"id\":\"c\",\"index\":0,\"type\":\"function\",\"function\":{\"name\":\"read_file\",\"arguments\":\"{}\"}}")), MU_DECISION_ACTIONS);
    expect(0, J_REPLY("content_filter", J_ACTIONS(J_CALL)), MU_DECISION_REFUSE);
    expect(0, J_REPLY("sensitive", J_TEXT), MU_DECISION_REFUSE);
    expect(0, J_REPLY("stop", "{\"role\":\"assistant\",\"content\":null,\"refusal\":\"declined\"}"), MU_DECISION_REFUSE);
}
#endif
#ifdef MU_WITH_GEMINI
static void gemini_protocol(void)
{
    const char *bad[] = {
        "", "{", "{}", "[]", G_REPLY("MAX_TOKENS", G_CALL), G_REPLY("MALFORMED_FUNCTION_CALL", G_CALL),
        G_REPLY("UNEXPECTED_TOOL_CALL", G_CALL), G_REPLY("CONTINUATION", G_TEXT), G_REPLY("OTHER", G_TEXT),
        G_REPLY("STOP", ""), G_REPLY("STOP", "{\"text\":\" \\n\"}"),
        G_REPLY("STOP", "{\"text\":\"private\",\"thought\":true}"),
        G_REPLY("STOP", "{\"thoughtSignature\":\"opaque\"}"),
        G_REPLY("STOP", "{\"text\":\"done\",\"thought\":\"false\"}"),
        G_REPLY("STOP", "{\"text\":\"done\",\"thoughtSignature\":{}}"),
        G_REPLY("STOP", "{\"text\":\"done\",\"text\":\"other\"}"),
        G_REPLY("STOP", "{\"text\":\"x\\u0000y\"}"),
        G_REPLY("STOP", "{\"inlineData\":{}}"), G_REPLY("STOP", "{\"executableCode\":{}}"),
        G_REPLY("STOP", "{\"text\":\"done\",\"functionCall\":{\"name\":\"read_file\"}}"),
        G_REPLY("STOP", "{\"thought\":true,\"functionCall\":{\"name\":\"read_file\"}}"),
        G_REPLY("STOP", G_CALL "," G_CALL),
        G_REPLY("STOP", "{\"functionCall\":{\"name\":\"read_file\",\"args\":[]}}"),
        G_REPLY("STOP", "{\"functionCall\":{\"name\":\"read_file\",\"id\":null}}"),
        G_REPLY("STOP", "{\"functionCall\":{\"name\":\"read_file\",\"args\":{\"x\":{\"a\":1,\"a\":2}}}}"),
        G_REPLY("STOP", "{\"functionCall\":{\"name\":\"read_file\",\"new_execution\":{}}}"),
        G_REPLY("STOP", G_TEXT) "{}", "{\"candidates\":[],\"candidates\":[]}",
        "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"user\",\"parts\":[" G_TEXT "]}}]}",
        "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"model\",\"parts\":[" G_TEXT "]}},{}]}",
        "{\"promptFeedback\":{\"blockReason\":\"UNKNOWN\"}}",
        "{\"promptFeedback\":{\"blockReason\":\"SAFETY\"},\"candidates\":[{}]}"
    };
    size_t i;
    for (i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) expect(1, bad[i], MU_DECISION_FAILURE);
    expect(1, G_REPLY("STOP", G_TEXT), MU_DECISION_COMPLETE);
    expect(1, G_REPLY("STOP", G_CALL), MU_DECISION_ACTIONS);
    expect(1, G_REPLY("SAFETY", G_CALL), MU_DECISION_REFUSE);
    expect(1, "{\"promptFeedback\":{\"blockReason\":\"PROHIBITED_CONTENT\"}}", MU_DECISION_REFUSE);
    expect(1, "{\"candidates\":[{\"finishReason\":\"RECITATION\"}]}", MU_DECISION_REFUSE);
    {
        fixture_t f = {0}; mu_model_adapter_t adapter; void *state = NULL;
        mu_record_t records[6] = {{0}}; mu_context_t context = {records, 1}; mu_model_output_t out;
        f.gemini = 1; f.wire = G_REPLY("STOP", "{\"functionCall\":{\"name\":\"same\"},\"thoughtSignature\":\"signature-one\"},{\"functionCall\":{\"name\":\"same\",\"args\":{}}}");
        adapter = model(&f); records[0].kind = MU_RECORD_USER; records[0].data.user = bytes("task");
        CHECK(adapter.open(adapter.configuration, &state) == 0);
        out = prepare(&adapter, state, &context); CHECK(out.decision.kind == MU_DECISION_ACTIONS && out.decision.count == 2);
        CHECK(out.decision.actions[0].arguments.size == 2 && memcmp(out.decision.actions[0].arguments.data, "{}", 2) == 0);
        CHECK(adapter.commit(state) == 0 && f.posts == 1);
        records[1].kind = MU_RECORD_DECISION; records[1].request_id = 5; records[1].data.decision.kind = MU_DECISION_ACTIONS;
        records[2].kind = records[3].kind = MU_RECORD_ACTION; records[2].request_id = records[3].request_id = 5;
        records[2].data.action = (mu_action_t){1, bytes("same"), bytes("{}")};
        records[3].data.action = (mu_action_t){2, bytes("same"), bytes("{}")};
        for (i = 0; i < 2; ++i) {
            mu_record_t *r = &records[4 + i]; r->kind = MU_RECORD_OBSERVATION; r->request_id = 6 + i;
            r->data.observation.model_request_id = 5; r->data.observation.action_id = 2 - i;
            r->data.observation.status = i ? MU_ACTION_ERROR : MU_ACTION_DENIED;
            r->data.observation.output = bytes(i ? "one" : "two");
        }
        context.count = 6; f.wire = G_REPLY("STOP", G_TEXT);
        /* Two results for the same call do not complete a two-call batch. */
        records[5].data.observation.action_id = 2;
        out = prepare(&adapter, state, &context); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == 1);
        adapter.discard(state);
        /* Distinct calls cannot share the same action request either. */
        records[5].data.observation.action_id = 1;
        records[5].request_id = records[4].request_id;
        out = prepare(&adapter, state, &context); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == 1);
        adapter.discard(state);
        records[5].request_id = 7; f.replay = 1;
        out = prepare(&adapter, state, &context); CHECK(out.decision.kind == MU_DECISION_COMPLETE && f.posts == 2);
        adapter.discard(state); CHECK(adapter.close(state) == 0);
    }
}
#endif
static void capacities(int gemini)
{
    char *wire = malloc(MU_CHAT_JSON_CAP + 4096u);
    const char *prefix = gemini ? "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"model\",\"parts\":[{\"text\":\"" :
        "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"stop\",\"message\":{\"role\":\"assistant\",\"content\":\"";
    size_t i, offset = strlen(prefix);
    CHECK(wire != NULL);
    for (i = MU_CHAT_OUTPUT_CAP; i <= MU_CHAT_OUTPUT_CAP + 1u; ++i) {
        memcpy(wire, prefix, offset); memset(wire + offset, 'x', i); strcpy(wire + offset + i, gemini ? "\"}]}}]}" : "\"}}]}");
        const char *code = expect(gemini, wire, i == MU_CHAT_OUTPUT_CAP ? MU_DECISION_COMPLETE : MU_DECISION_FAILURE);
        if (!gemini && i > MU_CHAT_OUTPUT_CAP) CHECK(strcmp(code, "output_capacity") == 0);
    }
    prefix = gemini ? "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"model\",\"parts\":[{\"text\":\"done\",\"thoughtSignature\":\"" :
        "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"stop\",\"message\":{\"role\":\"assistant\",\"content\":\"done\",\"reasoning_content\":\"";
    offset = strlen(prefix); memcpy(wire, prefix, offset); memset(wire + offset, 'x', MU_CHAT_JSON_CAP);
    strcpy(wire + offset + MU_CHAT_JSON_CAP, gemini ? "\"}]}}]}" : "\"}}]}");
    const char *failure = expect(gemini, wire, MU_DECISION_FAILURE);
    if (!gemini) CHECK(strcmp(failure, "history") == 0);
    for (i = 8; i <= 9; ++i) {
        size_t j, used;
        strcpy(wire, gemini ? "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"model\",\"parts\":[" :
            "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\",\"message\":{\"role\":\"assistant\",\"tool_calls\":[");
        used = strlen(wire);
        for (j = 0; j < i; ++j) {
            int n = gemini ? snprintf(wire + used, 512, "%s{\"functionCall\":{\"name\":\"tool\",\"id\":\"id_%zu\",\"args\":{}}}", j ? "," : "", j) :
                snprintf(wire + used, 512, "%s{\"id\":\"id_%zu\",\"type\":\"function\",\"function\":{\"name\":\"tool\",\"arguments\":\"{}\"}}", j ? "," : "", j);
            CHECK(n > 0 && n < 512); used += (size_t)n;
        }
        strcpy(wire + used, "]}}]}"); failure = expect(gemini, wire, i == 8 ? MU_DECISION_ACTIONS : MU_DECISION_FAILURE);
        if (!gemini && i == 9) CHECK(strcmp(failure, "action_limit") == 0);
    }
    free(wire);
}
static void json_boundaries(void)
{
    char nested[140]; size_t depth; mu_json_t json = {0};
    for (depth = 63; depth <= 64; ++depth) {
        memset(nested, '[', depth); nested[depth] = '0'; memset(nested + depth + 1, ']', depth); nested[depth * 2 + 1] = 0;
        CHECK(mu_json_read(&json, nested, strlen(nested), sizeof(nested)));
        CHECK(mu_json_tree(yyjson_doc_get_root(json.doc)) == (depth == 63)); mu_json_close(&json);
    }
    CHECK(mu_json_read(&json, "{\"x\":\"a\\u0000b\"}", 16, 32));
    CHECK(!mu_json_tree(yyjson_doc_get_root(json.doc))); mu_json_close(&json);
    {
        char object[2048]; size_t count;
        for (count = 64; count <= 65; ++count) {
            size_t i, used = 1; object[0] = '{';
            for (i = 0; i < count; ++i) {
                int n = snprintf(object + used, sizeof(object) - used, "%s\"key%zu\":0", i ? "," : "", i);
                CHECK(n > 0 && (size_t)n < sizeof(object) - used); used += (size_t)n;
            }
            object[used++] = '}'; object[used] = 0;
            CHECK(mu_json_read(&json, object, used, sizeof(object)));
            CHECK(mu_json_tree(yyjson_doc_get_root(json.doc)) == (count == 64)); mu_json_close(&json);
        }
    }
}
int main(void)
{
#ifdef MU_WITH_CHAT
    chat_protocol(); chat_request_bounds(); capacities(0); flash_continuity(); flash_new_generation(); flash_snapshot();
#endif
#ifdef MU_WITH_GEMINI
    gemini_protocol(); capacities(1);
#endif
    json_boundaries(); puts("chat/gemini: native grammar, private replay and exact bounds; no network"); return 0;
}
