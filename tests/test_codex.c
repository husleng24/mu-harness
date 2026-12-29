#define _POSIX_C_SOURCE 200809L
#include "models/codex/codex.h"
#include "models/codex/codex_http.h"
#include "actions/local_tools.h"
#include "mu_host.h"
#include "shared/json.h"
#include "check.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MESSAGE "{\"type\":\"message\",\"id\":\"message_one\",\"role\":\"assistant\",\"status\":\"completed\",\"phase\":\"final_answer\",\"content\":[{\"type\":\"output_text\",\"text\":\"answer\"}]}"
#define CALL "{\"type\":\"function_call\",\"id\":\"item_one\",\"call_id\":\"native_call_one\",\"status\":\"completed\",\"name\":\"read_file\",\"arguments\":\"{\\\"path\\\":\\\"f\\\",\\\"offset\\\":0,\\\"length\\\":4096}\"}"
#define CALL_TWO "{\"type\":\"function_call\",\"id\":\"item_two\",\"call_id\":\"native_call_two\",\"status\":\"completed\",\"name\":\"read_file\",\"arguments\":\"{\\\"path\\\":\\\"f\\\",\\\"offset\\\":0,\\\"length\\\":4096}\"}"
#define REASON "{\"type\":\"reasoning\",\"id\":\"reason_one\",\"summary\":[],\"encrypted_content\":\"opaque-test-data\"}"
#define COMMENT "{\"type\":\"message\",\"id\":\"comment_one\",\"role\":\"assistant\",\"status\":\"completed\",\"phase\":\"commentary\",\"content\":[{\"type\":\"output_text\",\"text\":\"reading\"}]}"
#define PREFIX "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"response_one\",\"status\":\"completed\",\"output\":["
#define SUFFIX "]}}\n\n"
#define STREAM PREFIX REASON "," COMMENT "," CALL SUFFIX

typedef struct {
    const char *response;
    const char *effort;
    long status;
    mu_http_result_t io;
    size_t calls, authorizations, outputs;
    int feedback, allow, cancel, cancel_after_post, oversized;
    size_t chunk, delivered, gaps, notify_limit;
    int inside_post, cancel_on_preview, disconnect;
    char preview[MU_CODEX_OUTPUT_CAP + 1u];
} fixture_t;
typedef struct {
    unsigned char kernel[70000], bytes[524288];
    mu_record_t records[128];
    mu_host_result_t result;
} run_t;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int cancelled(void *context) { return ((fixture_t *)context)->cancel; }
static int authorize(void *context, const mu_action_t *action)
{
    fixture_t *f = context;
    CHECK(action->id != 0);
    ++f->authorizations;
    return f->allow;
}
static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel,
                                char *response, size_t capacity, size_t *size, long *status)
{
    fixture_t *f = context;
    mu_json_t json = {0};
    yyjson_val *root, *input, *tools;
    char generated[2048];
    const char *wire = f->response;
    (void)cancel;
    ++f->calls;
    CHECK(mu_json_read(&json, body, strlen(body), MU_CODEX_JSON_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "model"), "test-model"));
    CHECK(yyjson_obj_get(root, "reasoning_effort") == NULL);
    if (f->effort) CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(root, "reasoning"), "effort"), f->effort));
    else CHECK(yyjson_obj_get(root, "reasoning") == NULL);
    CHECK(yyjson_is_false(yyjson_obj_get(root, "store")) && yyjson_is_true(yyjson_obj_get(root, "stream")));
    CHECK(yyjson_is_false(yyjson_obj_get(root, "parallel_tool_calls")));
    CHECK(yyjson_equals_str(yyjson_arr_get(yyjson_obj_get(root, "include"), 0), "reasoning.encrypted_content"));
    tools = yyjson_obj_get(root, "tools");
    CHECK(yyjson_is_true(yyjson_obj_get(yyjson_arr_get(tools, 0), "strict")));
    input = yyjson_obj_get(root, "input");
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(input, 0), "role"), "developer"));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get(input, 1), "role"), "user"));
    if (f->feedback && f->calls == 2) {
        size_t i, n;
        yyjson_val *item;
        int number = 0, reasoning = 0, commentary = 0;
        yyjson_arr_foreach(input, i, n, item) {
            if (yyjson_equals_str(yyjson_obj_get(item, "type"), "reasoning")) {
                CHECK(yyjson_equals_str(yyjson_obj_get(item, "encrypted_content"), "opaque-test-data")); reasoning = 1;
            }
            if (yyjson_equals_str(yyjson_obj_get(item, "id"), "comment_one")) {
                CHECK(yyjson_equals_str(yyjson_obj_get(item, "phase"), "commentary")); commentary = 1;
            }
            if (yyjson_equals_str(yyjson_obj_get(item, "type"), "function_call_output")) {
                mu_json_t outer = {0}, inner = {0};
                const char *text = mu_json_string(yyjson_obj_get(item, "output"));
                CHECK(yyjson_equals_str(yyjson_obj_get(item, "call_id"), f->outputs == 0 ? "native_call_one" : "native_call_two"));
                CHECK(text != NULL && mu_json_read(&outer, text, strlen(text), MU_LOCAL_OUTPUT_CAP * 2u));
                if (f->feedback == 2) {
                    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "status"), "error"));
                } else if (f->allow) {
                    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "status"), "ok"));
                    text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "output"));
                    CHECK(text != NULL && mu_json_read(&inner, text, strlen(text), MU_LOCAL_OUTPUT_CAP));
                    text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(inner.doc), "content"));
                    CHECK(text != NULL); number = atoi(text);
                } else CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "status"), "denied"));
                ++f->outputs;
                mu_json_close(&inner); mu_json_close(&outer);
            }
        }
        CHECK(reasoning && commentary && f->outputs > 0);
        CHECK(snprintf(generated, sizeof(generated),
            "data: {\"type\":\"response.done\",\"response\":{\"id\":\"response_two\",\"status\":\"completed\",\"output\":[{\"type\":\"message\",\"id\":\"message_two\",\"role\":\"assistant\",\"status\":\"completed\",\"phase\":\"final_answer\",\"content\":[{\"type\":\"output_text\",\"text\":\"%d\"}]}]}}\r\n\r\ndata: [DONE]\r\n\r\n", number + 1) > 0);
        wire = generated;
    }
    mu_json_close(&json);
    if (f->cancel_after_post) f->cancel = 1;
    if (f->io != MU_HTTP_OK) return f->io;
    *size = strlen(wire);
    CHECK(*size <= capacity);
    memcpy(response, wire, *size);
    if (f->oversized) *size = capacity + 1;
    *status = f->status;
    return MU_HTTP_OK;
}
static fixture_t fixture(const char *response)
{
    fixture_t f = {0};
    f.response = response; f.status = 200; f.allow = 1;
    return f;
}
static void preview(void *context, size_t id, mu_bytes_t delta)
{
    fixture_t *f = context;
    CHECK(id == 1 && !f->authorizations);
    if (!delta.size) { ++f->gaps; return; }
    CHECK(f->inside_post && f->delivered + delta.size < sizeof(f->preview));
    memcpy(f->preview + f->delivered, delta.data, delta.size);
    f->delivered += delta.size;
    f->preview[f->delivered] = 0;
    if (f->cancel_on_preview) f->cancel = 1;
}
static mu_http_result_t post_stream(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status, const mu_http_receiver_t *receiver)
{
    fixture_t *f = context;
    size_t before = strlen(body), end = 0;
    mu_http_result_t rc = post(context, body, cancel, response, capacity, size, status);
    if (rc != MU_HTTP_OK || *status != 200) return rc;
    f->inside_post = 1;
    while (end < *size && (!f->notify_limit || end < f->notify_limit)) {
        end += *size - end < f->chunk ? *size - end : f->chunk;
        receiver->received(receiver->context, end);
        CHECK(strlen(body) == before);
        if (f->cancel) return MU_HTTP_CANCELLED;
    }
    f->inside_post = 0;
    return f->disconnect ? MU_HTTP_ERROR : MU_HTTP_OK;
}
static void run(fixture_t *f, const char *workspace, size_t steps, size_t actions, run_t *r)
{
    const mu_codex_stream_t stream = {post_stream, preview, f};
    mu_codex_config_t model_config = {"test-model", "Read facts before answering", f,
        f->chunk ? NULL : post, f->effort, f->chunk ? &stream : NULL};
    mu_model_adapter_t model = mu_codex_model(&model_config);
    mu_local_selection_t readers = {.workspace = workspace};
    mu_tool_adapter_t tool = mu_local_select(&readers, (mu_local_scope_t){0});
    mu_host_config_t config = {
        .kernel = {steps, actions, MU_CODEX_OUTPUT_CAP}, .cancel = {cancelled, f},
        .authorize = authorize, .authorization_context = f
    };
    mu_host_storage_t storage = {r->kernel, sizeof(r->kernel), r->records, 128, r->bytes, sizeof(r->bytes)};
    CHECK(mu_host_run(&config, &model, &tool, &storage, bytes("Read f and add one"), &r->result) == MU_OK);
    CHECK(r->result.kind == MU_HOST_KERNEL_FINISH && r->result.has_finish);
    CHECK(r->result.unclosed_model == NULL && r->result.unclosed_tool == NULL);
}
static void test_feedback(const char *workspace, const char *file, run_t *r)
{
    const char *values[] = {"7", "9"}, *answers[] = {"8", "10"};
    size_t i;
    fixture_t f;
    for (i = 0; i < 2; ++i) {
        int fd = open(file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        CHECK(fd >= 0 && write(fd, values[i], 1) == 1 && close(fd) == 0);
        f = fixture(STREAM); f.feedback = 1;
        if (i == 1) f.effort = "xhigh";
        run(&f, workspace, 3, 8, r);
        CHECK(r->result.finish == MU_COMPLETED && f.calls == 2 && f.authorizations == 1 && f.outputs == 1);
        CHECK(r->records[2].kind == MU_RECORD_ACTION && r->records[2].request_id == 1 && r->records[2].data.action.id == 1);
        CHECK(r->records[3].kind == MU_RECORD_OBSERVATION && r->records[3].request_id == 2);
        CHECK(r->records[4].request_id == 3 && r->records[4].data.decision.text.size == strlen(answers[i]));
        CHECK(memcmp(r->records[4].data.decision.text.data, answers[i], strlen(answers[i])) == 0);
    }
    f = fixture(PREFIX REASON "," COMMENT "," CALL "," CALL_TWO SUFFIX); f.feedback = 1;
    run(&f, workspace, 4, 8, r);
    CHECK(r->result.finish == MU_COMPLETED && f.calls == 2 && f.authorizations == 2 && f.outputs == 2);
    CHECK(r->records[4].request_id == 2 && r->records[5].request_id == 3 && r->records[6].request_id == 4);
    f = fixture(STREAM); f.feedback = 1; f.allow = 0;
    run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_COMPLETED && f.outputs == 1 && r->records[3].data.observation.status == MU_ACTION_DENIED);
    {
        char bad[sizeof(STREAM)];
        char *name;
        strcpy(bad, STREAM);
        name = strstr(bad, "read_file"); CHECK(name != NULL);
        memcpy(name, "bad__tool", 9);
        f = fixture(bad); f.feedback = 2;
        run(&f, workspace, 3, 8, r);
        CHECK(r->result.finish == MU_COMPLETED && f.authorizations == 0 && f.outputs == 1);
        CHECK(r->records[3].data.observation.status == MU_ACTION_ERROR);
    }
    f = fixture(PREFIX REASON "," COMMENT ","
        "{\"type\":\"function_call\",\"id\":\"item_one\",\"call_id\":\"native_call_one\",\"status\":\"completed\",\"name\":\"read_file\",\"arguments\":\"not-json\"}" SUFFIX);
    f.feedback = 2;
    run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_COMPLETED && f.outputs == 1 && f.authorizations == 0);
    CHECK(r->records[3].data.observation.status == MU_ACTION_ERROR);
    f = fixture(STREAM);
    run(&f, workspace, 4, 8, r);
    CHECK(r->result.finish == MU_MODEL_FAILURE && f.calls == 2 && f.authorizations == 1);
}
#define START "\xef\xbb\xbf" "data: {\"type\":\"response.created\",\r\ndata: \"response\":{\"id\":\"response_one\"}}\r\n\r\n"
#define ADDED "data: {\"type\":\"response.output_item.added\",\"output_index\":1,\"item\":{\"type\":\"message\"," \
    "\"id\":\"message_one\",\"role\":\"assistant\",\"status\":\"in_progress\"}}\n\n" \
    "data: {\"type\":\"response.content_part.added\",\"output_index\":1,\"item_id\":\"message_one\"," \
    "\"content_index\":0,\"part\":{\"type\":\"output_text\",\"text\":\"\"}}\n\n"
#define DELTA(s) "data: {\"type\":\"response.output_text.delta\",\"output_index\":1,\"item_id\":\"message_one\"," \
    "\"content_index\":0,\"delta\":\"" s "\"}\r\r"
#define PRIVATE_EVENTS "data: {\"type\":\"response.reasoning_summary_text.delta\",\"delta\":\"SECRET\"}\n\n" \
    "data: {\"type\":\"response.function_call_arguments.delta\",\"delta\":\"EXECUTE_ME\"}\n\n"
static void test_stream(const char *workspace, run_t *r)
{
    const char *success = START PRIVATE_EVENTS ADDED DELTA("an") DELTA("swer") PREFIX REASON "," MESSAGE SUFFIX;
    const char *untrusted[] = {
        START ADDED "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"reason_one\","
            "\"output_index\":1,\"content_index\":0,\"delta\":\"NO\"}\n\n" PREFIX MESSAGE SUFFIX,
        START ADDED "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"message_one\","
            "\"output_index\":1,\"content_index\":1,\"delta\":\"NO\"}\n\n" PREFIX MESSAGE SUFFIX,
        START ADDED "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"message_one\","
            "\"response_id\":\"response_other\",\"output_index\":1,\"content_index\":0,\"delta\":\"NO\"}\n\n" PREFIX MESSAGE SUFFIX,
        START ADDED "data: {\"type\":\"response.output_item.done\"}\n\n" DELTA("NO") PREFIX MESSAGE SUFFIX,
        START ADDED "data: {\"type\":\"response.output_item.added\",\"output_index\":1,"
            "\"item\":{\"id\":\"message_one\",\"type\":\"reasoning\"}}\n\n" DELTA("NO") PREFIX MESSAGE SUFFIX
    };
    size_t width, i;
    fixture_t f;
    for (width = 1; width <= 4096; width *= 2) {
        f = fixture(success); f.chunk = width;
        run(&f, workspace, 3, 8, r);
        CHECK(f.calls == 1 && f.gaps == 0 && !strcmp(f.preview, "answer") && !f.authorizations);
        CHECK(r->result.finish == MU_COMPLETED && r->result.context.count == 2);
        CHECK(r->records[1].kind == MU_RECORD_DECISION && r->records[1].data.decision.text.size == 6);
    }
    f = fixture(START ADDED DELTA("中文") PRIVATE_EVENTS); f.chunk = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "中文") && f.gaps == 1 && !f.authorizations && r->result.finish == MU_MODEL_FAILURE);
    f = fixture(START ADDED DELTA("text") PREFIX CALL SUFFIX); f.chunk = 5; f.disconnect = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "text") && f.gaps == 1 && !f.authorizations && r->result.finish == MU_MODEL_FAILURE);
    f = fixture(success); f.chunk = 1; f.cancel_on_preview = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "an") && f.gaps == 1 && !f.authorizations && r->result.finish == MU_CANCELLED);
    f = fixture(START DELTA("NO_PROVENANCE") PREFIX MESSAGE SUFFIX); f.chunk = 5;
    run(&f, workspace, 3, 8, r);
    CHECK(!f.delivered && f.gaps == 1 && r->result.finish == MU_COMPLETED);
    f = fixture(START ADDED DELTA("different") PREFIX MESSAGE SUFFIX); f.chunk = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "different") && f.gaps == 1 && r->result.finish == MU_COMPLETED);
    /* Same text, different output index. Never certify a mismatched preview. */
    f = fixture(START ADDED DELTA("answer") PREFIX MESSAGE SUFFIX); f.chunk = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "answer") && f.gaps == 1 && r->result.finish == MU_COMPLETED);
    f = fixture(START ADDED DELTA("an")
        "data: {\"type\":\"response.output_item.done\",\"output_index\":0,\"item\":{\"id\":\"reason_one\"}}\n\n"
        DELTA("swer") PREFIX REASON "," MESSAGE SUFFIX); f.chunk = 2;
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "answer") && !f.gaps && r->result.finish == MU_COMPLETED);
    f = fixture(START ADDED DELTA("answer")
        "data: {\"type\":\"response.output_text.done\",\"output_index\":1,\"item_id\":\"stale\",\"content_index\":0}\n\n"
        PREFIX REASON "," MESSAGE SUFFIX); f.chunk = 1;
    run(&f, workspace, 3, 8, r);
    CHECK(f.gaps == 1 && r->result.finish == MU_COMPLETED);
    f = fixture(success); f.chunk = 1; f.notify_limit = strlen(START PRIVATE_EVENTS ADDED DELTA("an"));
    run(&f, workspace, 3, 8, r);
    CHECK(!strcmp(f.preview, "an") && f.gaps == 1 && r->result.finish == MU_COMPLETED);
    f = fixture(success); f.chunk = 1; f.status = 403;
    run(&f, workspace, 3, 8, r);
    CHECK(!f.delivered && r->result.finish == MU_MODEL_FAILURE);
    for (i = 0; i < sizeof(untrusted)/sizeof(*untrusted); ++i) {
        f = fixture(untrusted[i]); f.chunk = 2;
        run(&f, workspace, 3, 8, r);
        CHECK(!f.delivered && f.gaps == 1 && r->result.finish == MU_COMPLETED);
    }
    {
        char *wire = malloc(MU_CODEX_OUTPUT_CAP + 2048u);
        int n;
        CHECK(wire);
        n = snprintf(wire, MU_CODEX_OUTPUT_CAP + 2048u, START ADDED DELTA("%0*d") DELTA("x") PREFIX MESSAGE SUFFIX,
            (int)MU_CODEX_OUTPUT_CAP, 0);
        CHECK(n > 0 && (size_t)n < MU_CODEX_OUTPUT_CAP + 2048u);
        f = fixture(wire); f.chunk = 31;
        run(&f, workspace, 3, 8, r);
        CHECK(f.delivered == MU_CODEX_OUTPUT_CAP && f.gaps == 1 && r->result.finish == MU_COMPLETED);
        CHECK(r->records[1].data.decision.text.size == 6 && !memcmp(r->records[1].data.decision.text.data, "answer", 6));
        free(wire);
    }
}
static void test_protocol(const char *workspace, run_t *r)
{
    const char *invalid[] = {
        "", "data: [DONE]\n\n", "data: {invalid}\n\n", PREFIX MESSAGE "]}}",
        "data: {\"type\":\"response.incomplete\"}\n\n", "data: {\"type\":\"response.failed\"}\n\n",
        "data: {\"type\":\"error\"}\n\n", PREFIX COMMENT SUFFIX, PREFIX REASON SUFFIX, PREFIX SUFFIX,
        PREFIX CALL "," CALL SUFFIX,
        PREFIX CALL "," "{\"type\":\"reasoning\",\"id\":\"bad_reason\",\"summary\":[[]]}" SUFFIX,
        PREFIX CALL "," "{\"type\":\"reasoning\",\"id\":\"bad_reason\",\"summary\":[],\"status\":\"incomplete\"}" SUFFIX,
        PREFIX "{\"type\":\"web_search_call\",\"id\":\"web_one\"}" SUFFIX,
        PREFIX CALL "," "{\"type\":\"web_search_call\",\"id\":\"web_one\"}" SUFFIX,
        PREFIX "{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"output_text\",\"text\":\" \\n\\t\"}]}" SUFFIX,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r\",\"status\":\"incomplete\",\"output\":[" CALL "]}}\n\n",
        "data: {\"type\":\"response.created\",\"response\":{\"id\":\"different\"}}\n\n" PREFIX MESSAGE SUFFIX,
        PREFIX MESSAGE SUFFIX PREFIX MESSAGE SUFFIX,
        PREFIX CALL SUFFIX "data: {\"type\":\"error\"}\n\n",
        "data: {\"type\":\"response.completed\",\"type\":\"response.completed\",\"response\":{\"id\":\"r\",\"status\":\"completed\",\"output\":[" MESSAGE "]}}\n\n",
        PREFIX "{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\",\"phase\":\"commentary\",\"phase\":\"final_answer\",\"content\":[{\"type\":\"output_text\",\"text\":\"x\"}]}" SUFFIX,
        PREFIX "{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"output_text\",\"text\":\"\xc0\xaf\"}]}" SUFFIX,
        PREFIX MESSAGE "]}} trailing\n\n"
    };
    size_t i;
    fixture_t f;
    f = fixture("\xef\xbb\xbf" ": heartbeat\r\n\r\nevent: response.completed\r\ndata: {\"type\":\"response.completed\",\n"
        "data: \"response\":{\"id\":\"response_one\",\"status\":\"completed\",\"output\":[" MESSAGE "]}}\r\n\r\n");
    run(&f, workspace, 1, 8, r);
    CHECK(r->result.finish == MU_COMPLETED);
    f = fixture(PREFIX "{\"type\":\"reasoning\",\"id\":\"r\",\"summary\":[{\"type\":\"summary_text\",\"text\":\"synthetic summary\"}],\"encrypted_content\":\"opaque\"}," MESSAGE SUFFIX);
    run(&f, workspace, 1, 8, r);
    CHECK(r->result.finish == MU_COMPLETED);
    f = fixture(PREFIX MESSAGE SUFFIX);
    run(&f, workspace, 1, 8, r);
    CHECK(r->result.finish == MU_COMPLETED && f.calls == 1 && f.authorizations == 0);
    f = fixture(PREFIX "{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"refusal\",\"refusal\":\"no\"}]}" SUFFIX);
    run(&f, workspace, 1, 8, r);
    CHECK(r->result.finish == MU_REFUSED && f.authorizations == 0);
    f = fixture(PREFIX CALL "," "{\"type\":\"message\",\"id\":\"refusal_msg\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"refusal\",\"refusal\":\"declined\"}]}" SUFFIX);
    run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_REFUSED && f.calls == 1 && f.authorizations == 0);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        f = fixture(invalid[i]); run(&f, workspace, 3, 8, r);
        CHECK(r->result.finish == MU_MODEL_FAILURE && f.calls == 1 && f.authorizations == 0);
    }
    f = fixture(STREAM); f.oversized = 1; run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_MODEL_FAILURE && f.authorizations == 0);
    f = fixture(STREAM); run(&f, workspace, 3, 0, r);
    CHECK(r->result.finish == MU_CAPACITY_EXHAUSTED && f.authorizations == 0);
    f = fixture(STREAM); f.cancel_after_post = 1; run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_CANCELLED && f.calls == 1 && f.authorizations == 0 && r->result.context.count == 1);
    f = fixture(STREAM); f.cancel = 1; run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_CANCELLED && f.calls == 0);
    for (i = MU_HTTP_ERROR; i <= MU_HTTP_BUDGET; ++i) {
        f = fixture(STREAM); f.io = (mu_http_result_t)i; run(&f, workspace, 3, 8, r);
        CHECK(r->result.finish == MU_MODEL_FAILURE && f.calls == 1 && f.authorizations == 0);
    }
    {
        const long statuses[] = {401, 403, 429, 500, 503};
        for (i = 0; i < sizeof(statuses) / sizeof(statuses[0]); ++i) {
            f = fixture(STREAM); f.status = statuses[i]; run(&f, workspace, 3, 8, r);
            CHECK(r->result.finish == MU_MODEL_FAILURE && f.calls == 1 && f.authorizations == 0);
        }
    }
}
static void test_capacities(const char *workspace, run_t *r)
{
    const char prefix[] = PREFIX "{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"output_text\",\"text\":\"";
    const char suffix[] = "\"}]}" SUFFIX;
    size_t n, used;
    char *wire = malloc(MU_CODEX_OUTPUT_CAP + 1024u);
    fixture_t f;
    CHECK(wire != NULL);
    for (n = MU_CODEX_OUTPUT_CAP; n <= MU_CODEX_OUTPUT_CAP + 1u; ++n) {
        memcpy(wire, prefix, sizeof(prefix) - 1);
        memset(wire + sizeof(prefix) - 1, 'x', n);
        strcpy(wire + sizeof(prefix) - 1 + n, suffix);
        f = fixture(wire); run(&f, workspace, 1, 8, r);
        CHECK(r->result.finish == (n == MU_CODEX_OUTPUT_CAP ? MU_COMPLETED : MU_MODEL_FAILURE));
        CHECK(f.calls == 1 && f.authorizations == 0);
    }
    strcpy(wire, PREFIX); used = strlen(wire);
    for (n = 0; n <= MU_CODEX_ACTIONS; ++n) {
        int count = snprintf(wire + used, MU_CODEX_OUTPUT_CAP - used,
            "%s{\"type\":\"function_call\",\"id\":\"item%zu\",\"call_id\":\"call%zu\",\"status\":\"completed\",\"name\":\"read_file\",\"arguments\":\"{}\"}",
            n ? "," : "", n, n);
        CHECK(count > 0 && (size_t)count < MU_CODEX_OUTPUT_CAP - used); used += (size_t)count;
    }
    strcpy(wire + used, SUFFIX);
    f = fixture(wire); run(&f, workspace, 3, 8, r);
    CHECK(r->result.finish == MU_MODEL_FAILURE && f.calls == 1 && f.authorizations == 0);
    free(wire);
}
static void test_effort(void)
{
    char level[129];
    const char *bad[] = {"", "High", "a b", "a\n", level};
    mu_codex_config_t config = {"test-model", "policy", NULL, post, NULL, NULL};
    mu_model_adapter_t model = mu_codex_model(&config);
    void *state;
    size_t i;
    memset(level, 'x', sizeof(level) - 1); level[sizeof(level) - 1] = 0;
    for (i = 0; i < sizeof(bad) / sizeof(*bad); ++i) {
        config.reasoning_effort = bad[i];
        state = &config;
        CHECK(model.open(model.configuration, &state) != 0 && state == NULL);
    }
    level[127] = 0;
    CHECK(model.open(model.configuration, &state) == 0 && state != NULL);
    CHECK(model.close(state) == 0);
}
static void test_no_network_guards(void)
{
    mu_codex_http_t transport = {NULL, {0, 0, 1000, 0}};
    fixture_t f = fixture("");
    mu_cancel_t cancel = {cancelled, &f};
    char output[1]; size_t size = 99; long status = 99;
    mu_auth_credential_t *credential = calloc(1, sizeof(*credential));
    CHECK(credential != NULL);
    CHECK(mu_codex_post(&transport, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_BUDGET);
    CHECK(transport.http.calls == 0 && size == 99 && status == 99);
    transport.http.limit = 1; transport.credential = credential;
    strcpy(credential->access, "not-a-token\r\nInjected: yes"); strcpy(credential->account_id, "synthetic");
    CHECK(mu_codex_post(&transport, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_ERROR);
    f.cancel = 1;
    CHECK(mu_codex_post(&transport, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_CANCELLED);
    CHECK(transport.http.calls == 0);
    free(credential);
}
int main(void)
{
    char workspace[] = MU_TEST_TMP "/mu-codex-test-XXXXXX", file[256];
    run_t *r = calloc(1, sizeof(*r));
    CHECK(r != NULL && mkdtemp(workspace) != NULL);
    CHECK(snprintf(file, sizeof(file), "%s/f", workspace) > 0);
    test_feedback(workspace, file, r);
    test_stream(workspace, r);
    test_protocol(workspace, r);
    test_capacities(workspace, r);
    test_effort();
    test_no_network_guards();
    CHECK(unlink(file) == 0 && rmdir(workspace) == 0);
    free(r);
    puts("codex: same Host, synthetic SSE, real read_file, no network; all checks passed");
    return 0;
}
