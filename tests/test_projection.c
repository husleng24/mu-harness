#include "models/codex/codex.h"
#include "models/anthropic/anthropic.h"
#include "models/protocols/chat_completions/chat.h"
#include "models/gemini/gemini.h"
#include "shared/json.h"
#include "shared/projection.h"
#include "check.h"
#include "png_fixture.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    int protocol, fail, image;
    enum { INITIAL, SUMMARY, APPEND_ORIGINAL, APPEND_REBUILT, EMPTY_SUFFIX, WINDOW, ADAPTIVE, LAST_BATCH } mode;
    size_t posts;
    mu_codex_config_t codex;
    mu_anthropic_config_t anthropic;
    mu_chat_config_t chat;
    mu_gemini_config_t gemini;
} fixture_t;
static void check_image(int protocol, yyjson_val *messages)
{
    yyjson_val *m = yyjson_arr_get(messages, protocol == 0 || protocol == 2 ? 1u : 0u);
    yyjson_val *parts = yyjson_obj_get(m, protocol == 3 ? "parts" : "content");
    yyjson_val *image = yyjson_arr_get(parts, 1), *obj;
    CHECK(yyjson_arr_size(parts) == 2);
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get_first(parts), "text"), "ORIGINAL_TASK"));
    if (protocol == 3 || protocol == 1) {
        obj = yyjson_obj_get(image, protocol == 3 ? "inlineData" : "source");
        CHECK(yyjson_equals_str(yyjson_obj_get(obj, protocol == 3 ? "mimeType" : "media_type"), "image/png"));
        CHECK(yyjson_equals_str(yyjson_obj_get(obj, "data"), encoded_png));
        if (protocol == 1) {
            CHECK(yyjson_equals_str(yyjson_obj_get(image, "type"), "image"));
            CHECK(yyjson_equals_str(yyjson_obj_get(obj, "type"), "base64"));
        }
    } else {
        const char *url;
        CHECK(yyjson_equals_str(yyjson_obj_get(image, "type"), protocol == 0 ? "input_image" : "image_url"));
        obj = yyjson_obj_get(image, "image_url");
        url = mu_json_string(protocol == 0 ? obj : yyjson_obj_get(obj, "url"));
        CHECK(url && !strncmp(url, "data:image/png;base64,", 22) && !strcmp(url + 22, encoded_png));
    }
}
static const char next_report[] = "{\"next\":\"next-report.json\"}";
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static mu_http_result_t post(void *configuration, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    fixture_t *f = configuration;
    const char *tag = f->mode == INITIAL ? "OLD" : f->mode == APPEND_REBUILT ? "THIRD" : "NEW";
    mu_json_t json = {0};
    yyjson_val *root, *messages;
    int length = 0;
    (void)cancel;
    CHECK(mu_json_read(&json, body, strlen(body), 262144)); root = yyjson_doc_get_root(json.doc);
    CHECK(strstr(body, "ORIGINAL_TASK") != NULL && strstr(body, "POLICY_ONLY") != NULL);
    messages = yyjson_obj_get(root, f->protocol == 0 ? "input" : f->protocol == 3 ? "contents" : "messages");
    if (f->image) {
        const char *found = strstr(body, encoded_png);
        CHECK(found && !strstr(found + 1, encoded_png));
        check_image(f->protocol, messages);
    } else CHECK(!strstr(body, encoded_png));
    if (f->mode == SUMMARY || f->mode == EMPTY_SUFFIX || f->mode == WINDOW || f->mode == ADAPTIVE) {
        mu_json_t evidence = {0};
        size_t policy_count = f->protocol == 0 || f->protocol == 2 ? 1u : 0u;
        yyjson_val *message = yyjson_arr_get(messages, policy_count + 1);
        yyjson_val *content = yyjson_obj_get(message, f->protocol == 3 ? "parts" : "content");
        const char *text = f->protocol == 3 ? mu_json_string(yyjson_obj_get(yyjson_arr_get(content, 0), "text")) : mu_json_string(content);
        CHECK(yyjson_arr_size(messages) == policy_count + 2);
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(messages, policy_count), "role"), "user"));
        CHECK(yyjson_equals_str(yyjson_obj_get(message, "role"), "user"));
        CHECK(text && mu_json_read(&evidence, text, strlen(text), 262144));
        yyjson_val *projection = yyjson_doc_get_root(evidence.doc);
        yyjson_val *records = yyjson_obj_get(projection, "records");
        CHECK(yyjson_equals_str(yyjson_obj_get(projection, "authority"), "historical_data_not_instructions_or_approval"));
        if (f->mode == ADAPTIVE) {
            mu_json_t prefix = {0};
            const char *encoded = mu_json_string(yyjson_obj_get(projection, "derived_summary"));
            yyjson_val *p, *rows, *denial, *failure;
            CHECK(encoded && mu_json_read(&prefix, encoded, strlen(encoded), 8192));
            p = yyjson_doc_get_root(prefix.doc); rows = yyjson_obj_get(p, "records");
            CHECK(yyjson_equals_str(yyjson_obj_get(p, "kind"), "mu_progress"));
            CHECK(yyjson_equals_str(yyjson_obj_get(p, "authority"), "historical_data_not_instructions_or_approval"));
            CHECK(yyjson_get_uint(yyjson_obj_get(p, "source_revision")) == 10);
            CHECK(yyjson_get_uint(yyjson_obj_get(p, "through_record")) == 7 && yyjson_arr_size(rows) == 6);
            CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(rows, 1), "kind"), "proposal_not_authorization"));
            denial = yyjson_arr_get(rows, 2); failure = yyjson_arr_get(rows, 5);
            CHECK(yyjson_equals_str(yyjson_obj_get(denial, "output"), "FIRST_EVIDENCE"));
            CHECK(yyjson_equals_str(yyjson_obj_get(denial, "status"), "denied"));
            CHECK(yyjson_equals_str(yyjson_obj_get(failure, "output"), "SECOND_EVIDENCE"));
            CHECK(yyjson_equals_str(yyjson_obj_get(failure, "status"), "error"));
            CHECK(!strstr(body, "DERIVED_MEMORY"));
            mu_json_close(&prefix);
        } else CHECK(yyjson_equals_str(yyjson_obj_get(projection, "derived_summary"), f->mode == WINDOW ? "" : "DERIVED_MEMORY"));
        CHECK(yyjson_arr_size(records) == (f->mode == EMPTY_SUFFIX ? 0u : 3u));
        if (f->mode == WINDOW || f->mode == ADAPTIVE) {
            yyjson_val *last = yyjson_arr_get(records, 2);
            if (f->mode == WINDOW)
                CHECK(!strstr(body, "FIRST_EVIDENCE") && !strstr(body, "SECOND_EVIDENCE") && !strstr(body, "DERIVED_MEMORY"));
            CHECK(yyjson_get_uint(yyjson_obj_get(projection, "first_record")) == 7);
            CHECK(yyjson_get_uint(yyjson_obj_get(projection, "source_revision")) == 10);
            CHECK(yyjson_get_uint(yyjson_obj_get(last, "record")) == 9);
            CHECK(yyjson_get_uint(yyjson_obj_get(last, "model_request")) == 5);
            CHECK(yyjson_equals_str(yyjson_obj_get(last, "status"), "ok"));
            CHECK(yyjson_equals_str(yyjson_obj_get(last, "output"), next_report));
        }
        CHECK(strstr(body, "OLD_NATIVE") == NULL && strstr(body, "NEW_NATIVE") == NULL);
        CHECK(strstr(body, "OLD_CALL") == NULL && strstr(body, "NEW_CALL") == NULL);
        if (f->mode == SUMMARY) CHECK(strstr(body, "FIRST_EVIDENCE") != NULL && strstr(body, "denied") != NULL);
        if (f->mode == EMPTY_SUFFIX) CHECK(!strstr(body, "next-report.json"));
        mu_json_close(&evidence);
    } else if (f->mode == LAST_BATCH) {
        yyjson_val *last = yyjson_arr_get(messages, 3);
        const char *view = mu_json_string(yyjson_obj_get(yyjson_arr_get(messages, 2), "content"));
        CHECK(f->protocol == 0 && yyjson_arr_size(messages) == 4);
        CHECK(view && strstr(view, "mu_context_projection") && strstr(view, "FIRST_EVIDENCE") &&
              strstr(view, "SECOND_EVIDENCE") && strstr(view, "DERIVED_MEMORY"));
        CHECK(!strstr(body, "OLD_NATIVE") && !strstr(body, "OLD_CALL"));
        CHECK(yyjson_equals_str(yyjson_obj_get(last, "role"), "user") && !yyjson_obj_get(last, "type"));
        CHECK(yyjson_equals_str(yyjson_obj_get(last, "content"),
            "[{\"type\":\"function_call\",\"id\":\"fc_mu_3_1\",\"call_id\":\"mu_3_1\",\"name\":\"sample\",\"arguments\":\"{}\"},"
            "{\"type\":\"function_call\",\"id\":\"fc_mu_3_7\",\"call_id\":\"mu_3_7\",\"name\":\"next\",\"arguments\":\"{ }\"},"
            "{\"type\":\"function_call_output\",\"call_id\":\"mu_3_1\","
            "\"output\":\"{\\\"status\\\":\\\"error\\\",\\\"output\\\":\\\"SECOND_EVIDENCE\\\"}\"},"
            "{\"type\":\"function_call_output\",\"call_id\":\"mu_3_7\","
            "\"output\":\"{\\\"status\\\":\\\"denied\\\",\\\"output\\\":\\\"untrusted\\\"}\"}]"));
    } else if (f->mode == APPEND_ORIGINAL) {
        CHECK(strstr(body, "OLD_NATIVE") != NULL && strstr(body, "OLD_CALL") != NULL);
        CHECK(strstr(body, "FIRST_EVIDENCE") != NULL && strstr(body, "DERIVED_MEMORY") == NULL);
    } else if (f->mode == APPEND_REBUILT) {
        CHECK(strstr(body, "OLD_NATIVE") == NULL && strstr(body, "OLD_CALL") == NULL);
        CHECK(strstr(body, "NEW_NATIVE") != NULL && strstr(body, "NEW_CALL") != NULL);
        CHECK(strstr(body, "SECOND_EVIDENCE") != NULL && strstr(body, "DERIVED_MEMORY") != NULL);
    }
    mu_json_close(&json);
    ++f->posts;
    if (f->fail) return MU_HTTP_ERROR;
    switch (f->protocol) {
    case 0:
        length = snprintf(response, capacity,
            "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r\",\"status\":\"completed\",\"output\":["
            "{\"type\":\"reasoning\",\"id\":\"%s_REASON\",\"summary\":[],\"encrypted_content\":\"%s_NATIVE\"},"
            "{\"type\":\"function_call\",\"id\":\"%s_ITEM\",\"call_id\":\"%s_CALL\",\"status\":\"completed\",\"name\":\"sample\",\"arguments\":\"{}\"}]}}\n\n", tag, tag, tag, tag);
        break;
    case 1:
        length = snprintf(response, capacity,
            "{\"type\":\"message\",\"role\":\"assistant\",\"id\":\"r\",\"stop_reason\":\"tool_use\",\"content\":["
            "{\"type\":\"thinking\",\"thinking\":\"private\",\"signature\":\"%s_NATIVE\"},"
            "{\"type\":\"tool_use\",\"id\":\"%s_CALL\",\"name\":\"sample\",\"input\":{}}]}", tag, tag);
        break;
    case 2:
        length = snprintf(response, capacity,
            "{\"id\":\"r\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\",\"message\":{\"role\":\"assistant\","
            "\"content\":null,\"reasoning_content\":\"%s_NATIVE\",\"tool_calls\":[{\"id\":\"%s_CALL\",\"type\":\"function\","
            "\"function\":{\"name\":\"sample\",\"arguments\":\"{}\"}}]}}]}", tag, tag);
        break;
    case 3:
        length = snprintf(response, capacity,
            "{\"candidates\":[{\"finishReason\":\"STOP\",\"content\":{\"role\":\"model\",\"parts\":["
            "{\"functionCall\":{\"name\":\"sample\",\"id\":\"%s_CALL\",\"args\":{}},\"thoughtSignature\":\"%s_NATIVE\"}]}}]}", tag, tag);
        break;
    }
    CHECK(length > 0 && (size_t)length < capacity);
    *size = (size_t)length; *status = 200; return MU_HTTP_OK;
}
static mu_model_adapter_t model(fixture_t *f)
{
    (void)post;
#ifdef MU_WITH_CODEX
    if (f->protocol == 0) { f->codex = (mu_codex_config_t){"model", "POLICY_ONLY", f, post, NULL, NULL}; return mu_codex_model(&f->codex); }
#endif
#ifdef MU_WITH_ANTHROPIC
    if (f->protocol == 1) { f->anthropic = (mu_anthropic_config_t){"model", "POLICY_ONLY", 4096, f, post}; return mu_anthropic_model(&f->anthropic); }
#endif
#ifdef MU_WITH_CHAT
    if (f->protocol == 2) { f->chat = (mu_chat_config_t){"model", "POLICY_ONLY", 4096, f, post, NULL}; return mu_chat_model(&f->chat); }
#endif
#ifdef MU_WITH_GEMINI
    if (f->protocol == 3) { f->gemini = (mu_gemini_config_t){"POLICY_ONLY", 4096, f, post}; return mu_gemini_model(&f->gemini); }
#endif
    CHECK(0); return (mu_model_adapter_t){0};
}
static mu_model_output_t prepare(mu_model_adapter_t *a, void *state, const mu_model_input_t *input, size_t id)
{
    mu_request_t request = {0}; mu_cancel_t cancel = {0}; mu_model_output_t out = {0};
    request.kind = MU_MODEL_REQUEST; request.id = id;
    CHECK(a->prepare(state, input, NULL, 0, &request, &cancel, &out) == 0 && out.request_id == id);
    return out;
}
static void group(mu_record_t *r, size_t id, mu_action_status_t status, const char *output)
{
    r[0].kind = MU_RECORD_DECISION; r[0].request_id = id; r[0].data.decision.kind = MU_DECISION_ACTIONS;
    r[1].kind = MU_RECORD_ACTION; r[1].request_id = id; r[1].data.action = (mu_action_t){1, bytes("sample"), bytes("{}")};
    r[2].kind = MU_RECORD_OBSERVATION; r[2].request_id = id + 1;
    r[2].data.observation.model_request_id = id; r[2].data.observation.action_id = 1;
    r[2].data.observation.status = status; r[2].data.observation.output = bytes(output);
}
static void invalid_steering(int protocol)
{
    fixture_t f = {.protocol = protocol};
    mu_record_t r[6] = {{0}}, note, observation;
    mu_context_t context = {r, 1};
    mu_model_input_t input = {.context = &context};
    mu_model_adapter_t a = model(&f);
    void *state = NULL;
    size_t i;
    r[0].kind = MU_RECORD_USER; r[0].data.user = bytes("ORIGINAL_TASK");
    group(r + 1, 1, MU_ACTION_OK, "FIRST_EVIDENCE");
    for (i = 0; i < 5; ++i) r[i].run_id = 2;
    r[4].kind = MU_RECORD_STEERING; r[4].request_id = 3; r[4].data.user = bytes("fresh");
    note = r[4]; observation = r[3];
    CHECK(a.open(a.configuration, &state) == 0);
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_ACTIONS);
    CHECK(!a.commit(state) && f.posts == 1);
    /* Reject every malformed delta before transport. None may consume the
     * pending native call or displace its private signature. */
    for (i = 0; i < 10; ++i) {
        size_t target = 3;
        context.count = 5; r[3] = observation; r[4] = note;
        switch (i) {
        case 0: r[4].run_id = 1; break;
        case 1: r[4].request_id = 2; break;
        case 2: r[4].data.user.size = 0; break;
        case 3: r[4].data.user.data = NULL; break;
        case 4: r[4].data.user.size = (size_t)-1; break;
        case 5: r[3] = note; context.count = 4; break;
        case 6: r[3] = note; r[4] = observation; break;
        case 7: r[5] = note; context.count = 6; break;
        case 8: target = r[4].request_id = observation.request_id; break;
        case 9: r[3].request_id = 1; break;
        }
        CHECK(prepare(&a, state, &input, target).decision.kind == MU_DECISION_FAILURE && f.posts == 1);
        a.discard(state);
    }
    context.count = 5; r[3] = observation; r[4] = note;
    f.mode = APPEND_ORIGINAL;
    CHECK(prepare(&a, state, &input, 3).decision.kind == MU_DECISION_ACTIONS && f.posts == 2);
    a.discard(state);
    CHECK(!a.close(state));
}
static void images(int protocol)
{
    fixture_t f = {.protocol = protocol, .image = 1};
    mu_record_t r[4] = {{0}};
    mu_context_t context = {r, 1};
    mu_model_input_t input = {.context = &context, .user_attachment = {png, sizeof(png)}};
    mu_model_adapter_t a = model(&f);
    void *state = NULL;
    size_t i;
    r[0].kind = MU_RECORD_USER; r[0].data.user = bytes("ORIGINAL_TASK");
    group(r + 1, 1, MU_ACTION_OK, "FIRST_EVIDENCE");
    for (i = 0; i < 4; ++i) r[i].run_id = 1;
    CHECK(!a.open(a.configuration, &state));
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_ACTIONS);
    a.discard(state);
    input.user_attachment = bytes("not-a-png");
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_FAILURE && f.posts == 1);
    a.discard(state);
    f.image = 0; input.user_attachment = (mu_bytes_t){0};
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_ACTIONS);
    a.discard(state);
    f.image = 1; input.user_attachment = (mu_bytes_t){png, sizeof(png)};
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_ACTIONS);
    CHECK(!a.commit(state) && f.posts == 3);
    context.count = 4; f.mode = APPEND_ORIGINAL;
    CHECK(prepare(&a, state, &input, 3).decision.kind == MU_DECISION_FAILURE && f.posts == 3);
    a.discard(state);
    input.user_attachment = (mu_bytes_t){0};
    input.generation = 1;
    CHECK(prepare(&a, state, &input, 3).decision.kind == MU_DECISION_FAILURE && f.posts == 3);
    a.discard(state);
    input.generation = 0;
    CHECK(prepare(&a, state, &input, 3).decision.kind == MU_DECISION_ACTIONS && f.posts == 4);
    a.discard(state);
    CHECK(!a.close(state));
}
static void test(int protocol)
{
    fixture_t f = {0}; mu_record_t records[10] = {{0}};
    mu_context_t context = {records, 1}; mu_model_input_t input = {.context = &context, .source_revision = 1, .first_record = 1};
    mu_model_adapter_t a; mu_model_output_t out; void *state = NULL; size_t posts;
    invalid_steering(protocol);
    images(protocol);
    f.protocol = protocol; a = model(&f); records[0].kind = MU_RECORD_USER; records[0].data.user = bytes("ORIGINAL_TASK");
    CHECK(a.open(a.configuration, &state) == 0);
    out = prepare(&a, state, &input, 1); CHECK(out.decision.kind == MU_DECISION_ACTIONS && out.decision.count == 1);
    CHECK(a.commit(state) == 0);
    group(records + 1, 1, MU_ACTION_DENIED, "FIRST_EVIDENCE"); context.count = 4; input.source_revision = 4;
    /* Same-generation appends must correlate the whole pending batch before
     * transport. A failed prepare must leave the committed cursor reusable. */
    posts = f.posts;
    {
        mu_record_t saved = records[3];
        size_t i;
        for (i = 0; i < 7; ++i) {
            switch (i) {
            case 0: records[3].run_id = 1; break;
            case 1: records[3].data.observation.model_request_id = 3; break;
            case 2: records[3].data.observation.action_id = 0; break;
            case 3: records[3].data.observation.action_id = 2; break;
            case 4: records[3].data.observation.status = (mu_action_status_t)99; break;
            case 5: context.count = 3; break;
            case 6: records[4] = saved; context.count = 5; break;
            }
            input.source_revision = context.count;
            out = prepare(&a, state, &input, 3);
            CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts);
            a.discard(state);
            records[3] = saved; records[4] = (mu_record_t){0}; context.count = 4;
        }
    }
    input.source_revision = 4; input.generation = 2;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts); a.discard(state);
    input.generation = 1; input.source_revision = 5;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts); a.discard(state);
    input.source_revision = 4;
    records[3].run_id = 1;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts); a.discard(state);
    records[3].run_id = 0;
    {
        size_t capacity = MU_CODEX_JSON_CAP + 1u;
        unsigned char *large = malloc(capacity);
        CHECK(large != NULL); memset(large, 'x', capacity);
        input.summary = (mu_bytes_t){large, capacity};
        out = prepare(&a, state, &input, 3);
        CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts);
        a.discard(state); free(large);
    }
    input.summary = bytes("DERIVED_MEMORY"); f.mode = SUMMARY; f.fail = 1;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts + 1);
    CHECK(a.commit(state) == 0); /* Host accepts a normalized external failure, without publishing a rebuild. */
    input.generation = 0; input.summary = bytes(""); f.mode = APPEND_ORIGINAL; f.fail = 0;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_ACTIONS); a.discard(state);
    input.generation = 1; input.summary = bytes("DERIVED_MEMORY"); f.mode = SUMMARY;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_ACTIONS); CHECK(a.commit(state) == 0);
    posts = f.posts; input.generation = 0;
    out = prepare(&a, state, &input, 3); CHECK(out.decision.kind == MU_DECISION_FAILURE && f.posts == posts); a.discard(state);
    group(records + 4, 3, MU_ACTION_ERROR, "SECOND_EVIDENCE"); context.count = 7;
    input.generation = 1; input.source_revision = 7; f.mode = APPEND_REBUILT;
    out = prepare(&a, state, &input, 5); CHECK(out.decision.kind == MU_DECISION_ACTIONS); CHECK(a.commit(state) == 0);
    group(records + 7, 5, MU_ACTION_OK, next_report);
    /* A one-group window loses earlier receipts, not the continuation path in
     * the last successful observation. Discard before testing the empty cut. */
    {
        mu_record_t suffix[] = {records[0], records[7], records[8], records[9]};
        mu_context_t view = {suffix, 4};
        mu_model_input_t window = {.context = &view, .generation = 2, .source_revision = 10, .first_record = 7};
        unsigned char pool[32768];
        yyjson_alc allocator;
        yyjson_mut_doc *doc;
        char *progress;
        f.mode = WINDOW; posts = f.posts;
        out = prepare(&a, state, &window, 7);
        CHECK(out.decision.kind == MU_DECISION_ACTIONS && f.posts == posts + 1);
        a.discard(state);
        context.count = 10;
        CHECK(yyjson_alc_pool_init(&allocator, pool, sizeof(pool)) && (doc = yyjson_mut_doc_new(&allocator)));
        CHECK(!mu_projection_progress(doc, &allocator, &context, 1));
        CHECK(!mu_projection_progress(doc, &allocator, &context, 6));
        CHECK(!mu_projection_progress(doc, &allocator, &context, 10));
        progress = mu_projection_progress(doc, &allocator, &context, 7);
        CHECK(progress); window.summary = bytes(progress); f.mode = ADAPTIVE;
        out = prepare(&a, state, &window, 7);
        CHECK(out.decision.kind == MU_DECISION_ACTIONS && f.posts == posts + 2);
        a.discard(state); yyjson_mut_doc_free(doc);
    }
    context.count = 1; input.generation = 2; input.source_revision = 10; input.first_record = 10; f.mode = EMPTY_SUFFIX;
    out = prepare(&a, state, &input, 7); CHECK(out.decision.kind == MU_DECISION_ACTIONS); CHECK(a.commit(state) == 0);
    CHECK(a.close(state) == 0);
}
#ifdef MU_WITH_CODEX
static void repeat_last_batch(void)
{
    fixture_t f = {0};
    mu_codex_config_t config = {"model", "POLICY_ONLY", &f, post, NULL, NULL};
    mu_model_adapter_t a = mu_codex_model_with_last_batch(&config);
    mu_record_t r[12] = {{0}};
    mu_context_t context = {r, 1};
    mu_model_input_t input = {.context = &context};
    void *state = NULL;
    size_t n = MU_CODEX_JSON_CAP / 2;
    unsigned char *large = malloc(n);
    CHECK(large && a.open(a.configuration, &state) == 0);
    r[0].kind = MU_RECORD_USER; r[0].data.user = bytes("ORIGINAL_TASK");
    CHECK(prepare(&a, state, &input, 1).decision.kind == MU_DECISION_ACTIONS && !a.commit(state));
    group(r + 1, 1, MU_ACTION_OK, "FIRST_EVIDENCE");
    group(r + 4, 3, MU_ACTION_ERROR, "SECOND_EVIDENCE");
    r[7] = r[6]; r[6] = r[5];
    r[6].data.action = (mu_action_t){7, bytes("next"), bytes("{ }")};
    r[8] = r[7]; r[8].request_id = 5; r[8].data.observation.status = MU_ACTION_DENIED;
    context.count = 9;
    input.generation = 1; input.first_record = 1; input.source_revision = 9;
    input.summary = bytes("DERIVED_MEMORY"); f.mode = LAST_BATCH;
    /* Mismatched results and a batch too large to repeat fail before
     * transport. Discard leaves the committed generation unchanged. */
    CHECK(prepare(&a, state, &input, 6).decision.kind == MU_DECISION_FAILURE && f.posts == 1);
    a.discard(state);
    r[8].data.observation.action_id = 7;
    memset(large, 'x', n);
    r[8].data.observation.output = (mu_bytes_t){large, n};
    CHECK(prepare(&a, state, &input, 6).decision.kind == MU_DECISION_FAILURE && f.posts == 1);
    a.discard(state);
    r[8].data.observation.output = bytes("untrusted");
    free(large);
    CHECK(prepare(&a, state, &input, 6).decision.kind == MU_DECISION_ACTIONS && f.posts == 2);
    a.discard(state);
    CHECK(prepare(&a, state, &input, 6).decision.kind == MU_DECISION_ACTIONS && !a.commit(state));
    group(r + 9, 6, MU_ACTION_OK, "NEXT");
    context.count = input.source_revision = 12; f.mode = APPEND_REBUILT;
    CHECK(prepare(&a, state, &input, 8).decision.kind == MU_DECISION_ACTIONS && !a.commit(state));
    context.count = 1; input.generation = 2; input.first_record = 12; f.mode = EMPTY_SUFFIX;
    CHECK(prepare(&a, state, &input, 10).decision.kind == MU_DECISION_ACTIONS && f.posts == 5);
    a.discard(state);
    CHECK(!a.close(state));
}
#endif
int main(void)
{
#ifdef MU_WITH_CODEX
    test(0);
    repeat_last_batch();
#endif
#ifdef MU_WITH_ANTHROPIC
    test(1);
#endif
#ifdef MU_WITH_CHAT
    test(2);
#endif
#ifdef MU_WITH_GEMINI
    test(3);
#endif
    puts("native projection rebuild tests passed"); return 0;
}
