#include "codex.h"
#include "models/fields.h"
#include "models/usage.h"
#include "models/vision.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Fixed pools bound private protocol growth. No parser/serializer allocation is
 * deferred to commit; it only publishes already prepared buffers and mappings.
 */

typedef struct {
    const mu_codex_config_t *config;
    char history[2][MU_CODEX_JSON_CAP + 1u];
    mu_projection_t projection;
    int repeat_last_batch;
    size_t next_calls;
    char call_ids[MU_CODEX_ACTIONS][MU_MODEL_ID_CAP], next_ids[MU_CODEX_ACTIONS][MU_MODEL_ID_CAP];
    char wire[MU_CODEX_WIRE_CAP], event[MU_CODEX_JSON_CAP + 1u];
    unsigned char output[MU_CODEX_OUTPUT_CAP];
    mu_action_t actions[MU_CODEX_ACTIONS];
} codex_t;

static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
static int failure(codex_t *s, mu_model_output_t *out, const char *message)
{
    size_t size = strlen(message);
    memcpy(s->output, message, size);
    out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 };
    out->text = (mu_bytes_t){ s->output, size };
    return 0;
}
static int message(yyjson_mut_doc *doc, yyjson_mut_val *input, const char *role, mu_bytes_t span)
{
    yyjson_mut_val *item = yyjson_mut_obj(doc);
    return item != NULL && text(doc, item, "role", role) &&
        add(doc, item, "content", json_span(doc, span)) &&
        yyjson_mut_arr_append(input, item);
}
/* mu_projection_begin already validated the entire suffix. Stop at the
 * last decision so no older group or derived summary can supply a result.
 * Serialize into one string, outside the native call ID namespace. */
static int last_batch(mu_json_writer_t *w, yyjson_mut_val *input, const mu_context_t *context)
{
    yyjson_mut_doc *doc = w->doc;
    yyjson_mut_val *items;
    const char *encoded;
    size_t i = context->count, size;
    if (i == 1) return 1;
    while (i > 1 && context->records[i-1].kind != MU_RECORD_DECISION) --i;
    items = yyjson_mut_arr(doc);
    if (i == 1 || !items) return 0;
    for (; i < context->count; ++i) {
        const mu_record_t *r = &context->records[i];
        int call = r->kind == MU_RECORD_ACTION;
        size_t request = call ? r->request_id : r->data.observation.model_request_id;
        size_t action = call ? r->data.action.id : r->data.observation.action_id;
        char id[MU_MODEL_ID_CAP];
        int length = snprintf(id, sizeof(id), "fc_mu_%zu_%zu", request, action);
        yyjson_mut_val *item = yyjson_mut_obj(doc);
        if (length < 0 || (size_t)length >= sizeof(id) || !item ||
            !text(doc, item, "type", call ? "function_call" : "function_call_output") ||
            (call && !text(doc, item, "id", id)) ||
            !text(doc, item, "call_id", id + sizeof("fc_") - 1)) return 0;
        if (call) {
            if (!add(doc, item, "name", json_span(doc, r->data.action.name)) ||
                !add(doc, item, "arguments", json_span(doc, r->data.action.arguments))) return 0;
        } else {
            const char *result = mu_projection_result_text(w, r);
            if (!result || !text(doc, item, "output", result)) return 0;
        }
        if (!yyjson_mut_arr_append(items, item)) return 0;
    }
    encoded = yyjson_mut_val_write_opts(items, 0, &w->allocator, &size, NULL);
    return encoded && message(doc, input, "user", (mu_bytes_t){(const unsigned char *)encoded, size});
}
static int build_input(codex_t *s, mu_json_writer_t *w, yyjson_mut_val **input,
                       const mu_model_input_t *model_input, size_t request_id)
{
    mu_projection_delta_t delta;
    yyjson_mut_doc *doc = w->doc;
    size_t i;
    if (!mu_projection_begin(w, &s->projection, model_input, request_id, s->history[s->projection.current],
                             MU_CODEX_JSON_CAP, &delta)) return 0;
    *input = delta.messages;
    if (delta.fresh) {
        mu_bytes_t policy = { (const unsigned char *)s->config->instructions, strlen(s->config->instructions) };
        if (!message(doc, *input, "developer", policy)) return 0;
    }
    if (delta.user) {
        if (!message(doc, *input, "user", delta.user->data.user)) return 0;
        if (!delta.evidence) return 1;
        if (!message(doc, *input, "user",
            (mu_bytes_t){ (const unsigned char *)delta.evidence, strlen(delta.evidence) })) return 0;
        return !s->repeat_last_batch || last_batch(w, *input, model_input->context);
    }
    for (i = 0; i < delta.observations.count; ++i) {
        const mu_record_t *r = &delta.observations.records[i];
        yyjson_mut_val *item = yyjson_mut_obj(doc);
        const char *encoded = mu_projection_result_text(w, r);
        if (!encoded || !item || !text(doc, item, "type", "function_call_output") ||
            !text(doc, item, "call_id", s->call_ids[r->data.observation.action_id - 1]) ||
            !text(doc, item, "output", encoded) || !yyjson_mut_arr_append(*input, item)) return 0;
    }
    return !delta.steering.size || message(doc, *input, "user", delta.steering);
}
static int strict_schema(yyjson_val *root)
{
    yyjson_val *properties, *required, *key, *value;
    size_t i, count;
    if (!mu_json_object(root) || !equal(root, "type", "object") ||
        !yyjson_is_false(yyjson_obj_get(root, "additionalProperties"))) return 0;
    properties = yyjson_obj_get(root, "properties");
    required = yyjson_obj_get(root, "required");
    if (!mu_json_object(properties) || !yyjson_is_arr(required) || yyjson_obj_size(properties) != yyjson_arr_size(required)) return 0;
    yyjson_obj_foreach(properties, i, count, key, value) {
        size_t j, total, matches = 0;
        yyjson_val *name;
        (void)value;
        yyjson_arr_foreach(required, j, total, name)
            if (yyjson_equals_str(name, yyjson_get_str(key))) ++matches;
        if (matches != 1) return 0;
    }
    return 1;
}
static const char *build_request(codex_t *s, mu_json_writer_t *w, yyjson_mut_val *input,
                         const mu_tool_spec_t *tools, size_t count)
{
    yyjson_mut_doc *doc = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(doc), *definitions = yyjson_mut_arr(doc), *include = yyjson_mut_arr(doc);
    size_t i;
    if (root == NULL || definitions == NULL || include == NULL ||
        !text(doc, root, "model", s->config->model) ||
        !yyjson_mut_obj_add_bool(doc, root, "store", false) ||
        !yyjson_mut_obj_add_bool(doc, root, "stream", true) ||
        !yyjson_mut_obj_add_bool(doc, root, "parallel_tool_calls", false) ||
        !text(doc, root, "tool_choice", "auto") || !add(doc, root, "input", input) ||
        !yyjson_mut_arr_add_str(doc, include, "reasoning.encrypted_content") || !add(doc, root, "include", include)) return NULL;
    if (s->config->reasoning_effort) {
        yyjson_mut_val *reasoning = yyjson_mut_obj(doc);
        if (!reasoning || !text(doc, reasoning, "effort", s->config->reasoning_effort) ||
            !add(doc, root, "reasoning", reasoning)) return NULL;
    }
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0};
        yyjson_mut_val *tool = yyjson_mut_obj(doc), *parameters = NULL;
        int valid = mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_CODEX_JSON_CAP);
        if (valid && strict_schema(yyjson_doc_get_root(schema.doc)))
            parameters = yyjson_val_mut_copy(doc, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (tool == NULL || parameters == NULL || !text(doc, tool, "type", "function") ||
            !add(doc, tool, "name", yyjson_mut_strncpy(doc, (const char *)tools[i].name.data, tools[i].name.size)) ||
            !add(doc, tool, "description", json_span(doc, tools[i].description)) ||
            !add(doc, tool, "parameters", parameters) || !yyjson_mut_obj_add_bool(doc, tool, "strict", true) ||
            !yyjson_mut_arr_append(definitions, tool)) return NULL;
    }
    if (!add(doc, root, "tools", definitions)) return NULL;
    return mu_vision_encode(w, &s->projection, root, MU_IMAGE_RESPONSES, MU_CODEX_JSON_CAP, NULL);
}

/* Keep the provenance ledger within one output budget, independently of
 * fragmentation. Even a single byte may arrive in many transport writes. */
typedef struct {
    char id[MU_MODEL_ID_CAP];
    uint64_t item, part;
    size_t size;
} preview_part_t;
typedef struct {
    char event[MU_CODEX_JSON_CAP];
    preview_part_t parts[MU_CODEX_OUTPUT_CAP / sizeof(preview_part_t)];
} stream_storage_t;

/* The immutable request body is still borrowed by the transport. A live
 * stream gets separate event scratch. The ordinary path can reuse request
 * storage once its synchronous transfer is over. Both scan each byte once. */
typedef struct {
    codex_t *model;
    const mu_cancel_t *cancel;
    size_t request_id, cursor, line, used;
    char *event;
    char response_id[MU_MODEL_ID_CAP], item_id[MU_MODEL_ID_CAP];
    mu_json_t terminal;
    uint64_t item, part;
    stream_storage_t *storage;
    size_t displayed, count;
    int ended, invalid, text_part, incomplete, receiving;
} sse_t;

static void interrupt_preview(sse_t *s)
{
    const mu_codex_stream_t *stream = s->model->config->stream;
    if (s->incomplete || !stream) return;
    s->incomplete = 1;
    stream->preview(stream->context, s->request_id, (mu_bytes_t){NULL, 0});
}

static int same_index(yyjson_val *event, const char *key, uint64_t index)
{
    yyjson_val *v = yyjson_obj_get(event, key);
    return yyjson_is_uint(v) && yyjson_get_uint(v) == index;
}

static int remember(sse_t *s, size_t size)
{
    preview_part_t *parts = s->storage->parts, *last = s->count ? &parts[s->count - 1] : NULL;
    if (last) {
        if (s->item < last->item || (s->item == last->item && s->part < last->part)) return 0;
        if (s->item == last->item && strcmp(s->item_id, last->id)) return 0;
        if (s->item == last->item && s->part == last->part) { last->size += size; return 1; }
    }
    if (s->count == sizeof(s->storage->parts) / sizeof(*parts)) return 0;
    last = &parts[s->count++];
    strcpy(last->id, s->item_id);
    last->item = s->item; last->part = s->part; last->size = size;
    return 1;
}

/* Match both content and provenance before parse_output reuses the text
 * buffer. Equal concatenations need not have come from the same items. */
static int matches_preview(const sse_t *s, yyjson_val *response)
{
    yyjson_val *items = yyjson_obj_get(response, "output");
    size_t i, offset = 0;
    for (i = 0; i < s->count; ++i) {
        const preview_part_t *p = &s->storage->parts[i];
        yyjson_val *item, *content, *part;
        const char *value;
        if (p->item >= yyjson_arr_size(items)) return 0;
        item = yyjson_arr_get(items, (size_t)p->item);
        content = yyjson_obj_get(item, "content");
        if (!equal(item, "id", p->id) || !equal(item, "type", "message") ||
            !equal(item, "role", "assistant") || p->part >= yyjson_arr_size(content)) return 0;
        part = yyjson_arr_get(content, (size_t)p->part);
        value = string(part, "text");
        if (!equal(part, "type", "output_text") || !value || strlen(value) != p->size ||
            memcmp(value, s->model->output + offset, p->size)) return 0;
        offset += p->size;
    }
    return 1;
}

/* Preview only an open assistant output_text part. A standalone delta, a
 * private item or a mismatched index never establishes public provenance.
 * Losing the preview cannot authorize a call or veto a valid final response. */
static void preview(sse_t *s, yyjson_val *event, const char *type)
{
    const mu_codex_stream_t *stream = s->model->config->stream;
    const char *delta;
    size_t size;
    int current;
    if (!stream || s->incomplete) return;
    if (yyjson_obj_get(event, "response_id") && !equal(event, "response_id", s->response_id)) {
        interrupt_preview(s); return;
    }
    if (!strcmp(type, "response.output_item.added")) {
        yyjson_val *item = yyjson_obj_get(event, "item");
        yyjson_val *index = yyjson_obj_get(event, "output_index");
        yyjson_val *phase = yyjson_obj_get(item, "phase");
        const char *id = string(item, "id");
        s->item_id[0] = 0; s->text_part = 0;
        if (*s->response_id && mu_json_object(item) && identifier(id) && yyjson_is_uint(index) &&
            equal(item, "type", "message") && equal(item, "role", "assistant") && equal(item, "status", "in_progress") &&
            (!phase || yyjson_is_null(phase) || yyjson_equals_str(phase, "commentary") || yyjson_equals_str(phase, "final_answer"))) {
            strcpy(s->item_id, id); s->item = yyjson_get_uint(index);
        }
        return;
    }
    current = *s->item_id && equal(event, "item_id", s->item_id) && same_index(event, "output_index", s->item);
    if (!strcmp(type, "response.output_item.done") && *s->item_id) {
        yyjson_val *item = yyjson_obj_get(event, "item");
        if (yyjson_is_uint(yyjson_obj_get(event, "output_index")) && !same_index(event, "output_index", s->item)) return;
        if (!same_index(event, "output_index", s->item) || !mu_json_object(item) || !equal(item, "id", s->item_id))
            interrupt_preview(s);
        else { s->item_id[0] = 0; s->text_part = 0; }
        return;
    }
    if ((!strcmp(type, "response.content_part.done") || !strcmp(type, "response.output_text.done")) && s->text_part) {
        if (yyjson_is_uint(yyjson_obj_get(event, "output_index")) && !same_index(event, "output_index", s->item)) return;
        if (!current || !yyjson_is_uint(yyjson_obj_get(event, "content_index"))) interrupt_preview(s);
        else if (same_index(event, "content_index", s->part)) s->text_part = 0;
        return;
    }
    if (!strcmp(type, "response.content_part.added")) {
        yyjson_val *part = yyjson_obj_get(event, "part");
        yyjson_val *index = yyjson_obj_get(event, "content_index");
        s->text_part = current && yyjson_is_uint(index) && mu_json_object(part) && equal(part, "type", "output_text");
        if (s->text_part) s->part = yyjson_get_uint(index);
        return;
    }
    if (strcmp(type, "response.output_text.delta")) return;
    delta = string(event, "delta");
    if (!s->receiving || !current || !s->text_part || !same_index(event, "content_index", s->part) ||
        !delta || (size = strlen(delta)) > MU_CODEX_OUTPUT_CAP - s->displayed || stopped(s->cancel)) {
        interrupt_preview(s); return;
    }
    if (!size) return;
    if (!remember(s, size)) { interrupt_preview(s); return; }
    memcpy(s->model->output + s->displayed, delta, size);
    s->displayed += size;
    stream->preview(stream->context, s->request_id, (mu_bytes_t){(const unsigned char *)delta, size});
}

static int dispatch(sse_t *s)
{
    mu_json_t event = {0};
    yyjson_val *root;
    const char *type;
    size_t length = s->used - 1;
    int complete, valid = 0;
    s->event[length] = 0; s->used = 0;
    if (!strcmp(s->event, "[DONE]")) {
        if (!s->terminal.doc || s->ended) return 0;
        s->ended = 1; return 1;
    }
    if (s->terminal.doc || s->ended || !mu_json_read(&event, s->event, length, MU_CODEX_JSON_CAP)) goto done;
    root = yyjson_doc_get_root(event.doc);
    type = string(root, "type");
    if (!mu_json_object(root) || !type || !strcmp(type, "error") ||
        !strcmp(type, "response.failed") || !strcmp(type, "response.incomplete")) goto done;
    complete = !strcmp(type, "response.completed") || !strcmp(type, "response.done");
    if (complete || !strcmp(type, "response.created") || !strcmp(type, "response.in_progress")) {
        yyjson_val *response = yyjson_obj_get(root, "response");
        const char *id = string(response, "id");
        if (!mu_json_object(response) || !identifier(id) ||
            (*s->response_id && strcmp(s->response_id, id))) goto done;
        strcpy(s->response_id, id);
    }
    if (complete) { s->terminal = event; return 1; }
    preview(s, root, type);
    valid = 1;
done:
    mu_json_close(&event);
    return valid;
}
static int line(sse_t *s, size_t end)
{
    const char *p = s->model->wire + s->line;
    size_t length = end - s->line;
    if (!s->line && length >= 3 && !memcmp(p, "\xef\xbb\xbf", 3)) { p += 3; length -= 3; }
    if (!length) return !s->used || dispatch(s);
    if (length >= 5 && !memcmp(p, "data:", 5)) {
        p += 5; length -= 5;
        if (length && *p == ' ') { ++p; --length; }
        if (length >= MU_CODEX_JSON_CAP - s->used) return 0;
        memcpy(s->event + s->used, p, length);
        s->used += length; s->event[s->used++] = '\n';
        return 1;
    }
    return *p == ':' || (length >= 6 && !memcmp(p, "event:", 6)) ||
        (length >= 3 && !memcmp(p, "id:", 3)) || (length >= 6 && !memcmp(p, "retry:", 6));
}
static void receive(void *context, size_t bytes)
{
    sse_t *s = context;
    const char *wire = s->model->wire;
    if (bytes > MU_CODEX_WIRE_CAP || bytes < s->cursor) s->invalid = 1;
    while (!s->invalid && s->cursor < bytes) {
        size_t pos = s->cursor++;
        if (!wire[pos]) s->invalid = 1;
        if (wire[pos] != '\r' && wire[pos] != '\n') continue;
        /* A CR completes the line immediately. A subsequent LF belongs to
         * the same delimiter, even across two writes. */
        if (!(wire[pos] == '\n' && pos && wire[pos - 1] == '\r') && !line(s, pos)) s->invalid = 1;
        s->line = s->cursor;
    }
}

static int unique_id(yyjson_mut_val *input, const char *key, const char *id)
{
    yyjson_mut_val *item;
    size_t i, count;
    yyjson_mut_arr_foreach(input, i, count, item) {
        const char *old = yyjson_mut_get_str(yyjson_mut_obj_get(item, key));
        if (old != NULL && strcmp(old, id) == 0) return 0;
    }
    return 1;
}
static int native_item(mu_json_writer_t *w, yyjson_mut_val *input, yyjson_val *item)
{
    static const char *keys[] = { "type", "id", "role", "content", "phase", "summary", "encrypted_content", "call_id", "name", "arguments" };
    yyjson_mut_val *copy = yyjson_mut_obj(w->doc);
    size_t i;
    if (copy == NULL) return 0;
    for (i = 0; i < sizeof(keys) / sizeof(keys[0]); ++i) {
        yyjson_val *value = yyjson_obj_get(item, keys[i]);
        if (value != NULL && !add(w->doc, copy, keys[i], yyjson_val_mut_copy(w->doc, value))) return 0;
    }
    return yyjson_mut_arr_append(input, copy);
}
static int text_parts(yyjson_val *parts, const char *type)
{
    yyjson_val *part;
    size_t i, count;
    if (!yyjson_is_arr(parts)) return 0;
    yyjson_arr_foreach(parts, i, count, part)
        if (!mu_json_object(part) || !equal(part, "type", type) || string(part, "text") == NULL) return 0;
    return 1;
}
static int parse_output(codex_t *s, mu_json_writer_t *w, yyjson_mut_val *input, yyjson_val *response, mu_model_output_t *out)
{
    mu_model_buffer_t buffer = {s->output, sizeof(s->output), 0};
    yyjson_val *items = yyjson_obj_get(response, "output"), *item;
    size_t i, count, text_size = 0;
    int final = 0, refused = 0;
    if (!mu_json_object(response) || !equal(response, "status", "completed") || !yyjson_is_arr(items) ||
        (yyjson_obj_get(response, "error") != NULL && !yyjson_is_null(yyjson_obj_get(response, "error"))) ||
        (yyjson_obj_get(response, "incomplete_details") != NULL && !yyjson_is_null(yyjson_obj_get(response, "incomplete_details")))) return 0;
    s->next_calls = 0;
    /* Text first keeps the public text span contiguous, independently of how
     * messages and calls are interleaved in the native output array.
     */
    yyjson_arr_foreach(items, i, count, item) {
        if (!mu_json_object(item)) return 0;
        if (equal(item, "type", "message")) {
            yyjson_val *contents = yyjson_obj_get(item, "content"), *part, *phase = yyjson_obj_get(item, "phase");
            size_t j, n;
            int message_final = phase == NULL || yyjson_is_null(phase) || yyjson_equals_str(phase, "final_answer");
            if (!equal(item, "role", "assistant") || !equal(item, "status", "completed") || !yyjson_is_arr(contents) ||
                (!message_final && !yyjson_equals_str(phase, "commentary"))) return 0;
            yyjson_arr_foreach(contents, j, n, part) {
                const char *value;
                if (!mu_json_object(part)) return 0;
                if (equal(part, "type", "output_text")) value = string(part, "text");
                else if (equal(part, "type", "refusal")) { value = string(part, "refusal"); refused = 1; }
                else return 0;
                if (value == NULL || !copy_output(&buffer, value, NULL)) return 0;
                if (has_visible_text(value) && message_final) final = 1;
            }
        }
    }
    text_size = buffer.used;
    yyjson_arr_foreach(items, i, count, item) {
        const char *id = string(item, "id");
        if (!identifier(id) || !unique_id(input, "id", id)) return 0;
        if (equal(item, "type", "function_call")) {
            const char *call = string(item, "call_id"), *name = string(item, "name"), *arguments = string(item, "arguments");
            mu_action_t *action;
            if (!equal(item, "status", "completed") || !identifier(call) || !unique_id(input, "call_id", call) ||
                name == NULL || *name == 0 || arguments == NULL || s->next_calls == MU_CODEX_ACTIONS) return 0;
            action = &s->actions[s->next_calls];
            action->id = s->next_calls + 1;
            if (!copy_action_fields(&buffer, action, name, arguments)) return 0;
            strcpy(s->next_ids[s->next_calls++], call);
        } else if (equal(item, "type", "reasoning")) {
            yyjson_val *encrypted = yyjson_obj_get(item, "encrypted_content");
            yyjson_val *status = yyjson_obj_get(item, "status"), *content = yyjson_obj_get(item, "content");
            if (!text_parts(yyjson_obj_get(item, "summary"), "summary_text") ||
                (content != NULL && !yyjson_is_null(content) && !text_parts(content, "reasoning_text")) ||
                (status != NULL && !yyjson_is_null(status) && !yyjson_equals_str(status, "completed")) ||
                (encrypted != NULL && !yyjson_is_null(encrypted) && mu_json_string(encrypted) == NULL)) return 0;
        } else if (!equal(item, "type", "message")) return 0;
        if (!native_item(w, input, item)) return 0;
    }
    if (!refused && s->next_calls == 0 && !final) return 0;
    out->text = (mu_bytes_t){ s->output, text_size };
    out->decision = (mu_decision_t){ refused ? MU_DECISION_REFUSE :
        s->next_calls ? MU_DECISION_ACTIONS : MU_DECISION_COMPLETE, NULL, 0 };
    if (out->decision.kind == MU_DECISION_ACTIONS) {
        out->decision.actions = s->actions;
        out->decision.count = s->next_calls;
    }
    return 1;
}
static int open_model(void *configuration, void **state)
{
    mu_codex_config_t *config = configuration;
    codex_t *s;
    *state = NULL;
    if (config == NULL || config->model == NULL || !*config->model || strlen(config->model) >= MU_MODEL_ID_CAP ||
        config->instructions == NULL || strlen(config->instructions) > 16384 ||
        (config->post == NULL) == (config->stream == NULL) ||
        (config->stream && (!config->stream->post || !config->stream->preview))) return 1;
    if (config->reasoning_effort) {
        size_t length = strspn(config->reasoning_effort, "abcdefghijklmnopqrstuvwxyz");
        if (!length || length > 127 || config->reasoning_effort[length]) return 1;
    }
    s = calloc(1, sizeof(*s));
    if (s == NULL) return 1;
    s->config = config;
    *state = s;
    return 0;
}
static int prepare(void *state, const mu_model_input_t *model_input, const mu_tool_spec_t *tools,
                   size_t tool_count, const mu_request_t *request, const mu_cancel_t *cancel,
                   mu_model_output_t *out)
{
    codex_t *s = state;
    const char *body;
    mu_json_writer_t w = {0};
    const mu_codex_stream_t *stream = s->config->stream;
    sse_t events = {.model = s, .cancel = cancel, .request_id = request->id};
    yyjson_val *response, *usage;
    yyjson_mut_val *input = NULL;
    size_t size = 0;
    long status = 0;
    mu_http_result_t io;
    const char *error = "Codex request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0};
    out->request_id = request->id;
    if (stopped(cancel)) return failure(s, out, "Codex request cancelled before transmission");
    if (!mu_vision_open(&w, &s->projection, model_input, MU_IMAGE_RESPONSES) || !build_input(s, &w, &input, model_input, request->id) ||
        !(body = build_request(s, &w, input, tools, tool_count))) goto done;
    if (stream) {
        const mu_http_receiver_t receiver = {receive, &events};
        error = "Codex event scratch allocation failed";
        events.storage = malloc(sizeof(*events.storage));
        if (!events.storage) goto done;
        events.event = events.storage->event; events.receiving = 1;
        io = stream->post(s->config->transport, body, cancel, s->wire, sizeof(s->wire), &size, &status, &receiver);
        events.receiving = 0;
    } else {
        events.event = s->event;
        io = s->config->post(s->config->transport, body, cancel, s->wire, sizeof(s->wire), &size, &status);
    }
    error = "Codex transport failed (no automatic retry)";
    if (io != MU_HTTP_OK) {
        if (io == MU_HTTP_TIMEOUT) error = "Codex request timed out";
        if (io == MU_HTTP_CANCELLED) error = "Codex request cancelled";
        if (io == MU_HTTP_CAPACITY) error = "Codex response exceeds byte capacity";
        if (io == MU_HTTP_BUDGET) error = "Codex model-request budget exhausted";
        goto done;
    }
    error = "Codex HTTP request rejected (body suppressed; no retry or model substitution)";
    if (status != 200) goto done;
    error = "Codex SSE missing, invalid, mismatched or unsuccessful terminal response";
    receive(&events, size);
    if (events.invalid || events.line != size || events.used || !events.terminal.doc) goto done;
    error = "Codex output incomplete, unsupported, ambiguous or beyond output/history capacity";
    response = yyjson_obj_get(yyjson_doc_get_root(events.terminal.doc), "response");
    if (!matches_preview(&events, response)) interrupt_preview(&events);
    if (!parse_output(s, &w, input, response, out) ||
        !mu_json_write(&w, input, s->history[1u - s->projection.current], sizeof(s->history[0])) ||
        !mu_projection_stage(&s->projection, model_input, out)) goto done;
    usage = yyjson_obj_get(response, "usage");
    out->usage = mu_usage_checked(mu_usage_pair(usage, "input_tokens", "output_tokens"), yyjson_obj_get(usage, "total_tokens"));
    error = NULL;
done:
    if (events.displayed && (error || events.displayed != out->text.size)) interrupt_preview(&events);
    mu_json_close(&events.terminal);
    free(events.storage);
    mu_json_writer_close(&w);
    return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    codex_t *s = state;
    if (mu_projection_commit(&s->projection)) memcpy(s->call_ids, s->next_ids, sizeof(s->call_ids));
    return 0;
}
static void discard(void *state) { mu_projection_discard(&((codex_t *)state)->projection); }
static int close_model(void *state)
{
    mu_projection_close(&((codex_t *)state)->projection);
    free(state); return 0;
}
mu_model_adapter_t mu_codex_model(mu_codex_config_t *configuration)
{
    mu_model_adapter_t adapter = { configuration, MU_CODEX_ACTIONS, MU_CODEX_OUTPUT_CAP,
        open_model, prepare, commit, discard, close_model };
    return adapter;
}
static int open_with_last_batch(void *configuration, void **state)
{
    if (open_model(configuration, state)) return 1;
    ((codex_t *)*state)->repeat_last_batch = 1;
    return 0;
}
mu_model_adapter_t mu_codex_model_with_last_batch(mu_codex_config_t *configuration)
{
    mu_model_adapter_t adapter = mu_codex_model(configuration);
    adapter.open = open_with_last_batch;
    return adapter;
}
