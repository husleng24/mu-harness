#include "chat.h"
#include "shared/json.h"
#include "models/usage.h"
#include "models/vision.h"
#include <stdlib.h>
#include <string.h>

#define ID_CAP 128u

/* Keep the wire protocol and all diagnostic vocabulary inside this adapter.
 * The Host copies only the public message, never a response or native ID. */
typedef enum {
    CHAT_OK, CHAT_INPUT, CHAT_REQUEST, CHAT_REQUEST_CAPACITY, CHAT_TRANSPORT, CHAT_TIMEOUT, CHAT_CANCELLED,
    CHAT_WIRE, CHAT_BUDGET, CHAT_HTTP, CHAT_PROTOCOL, CHAT_LENGTH, CHAT_FIELD,
    CHAT_DUPLICATE, CHAT_ACTIONS, CHAT_ARGUMENTS, CHAT_OUTPUT, CHAT_HISTORY
} chat_error_t;

static const struct { const char *code, *message; } errors[] = {
    [CHAT_INPUT] = {"input", "Chat context projection failed"},
    [CHAT_REQUEST] = {"request", "Chat request exceeds bounds or contains an invalid schema"},
    [CHAT_REQUEST_CAPACITY] = {"request_capacity", "Chat request exceeds byte capacity before transmission"},
    [CHAT_TRANSPORT] = {"transport", "Chat transport failed (no automatic retry)"},
    [CHAT_TIMEOUT] = {"timeout", "Chat request timed out"},
    [CHAT_CANCELLED] = {"cancelled", "Chat request cancelled"},
    [CHAT_WIRE] = {"wire_capacity", "Chat response exceeds byte capacity"},
    [CHAT_BUDGET] = {"http_budget", "Chat model-request budget exhausted"},
    [CHAT_HTTP] = {"http", "Chat HTTP request rejected (body suppressed)"},
    [CHAT_PROTOCOL] = {"protocol", "Chat response has invalid or unsupported structure"},
    [CHAT_LENGTH] = {"length", "Chat generation stopped at the output length limit"},
    [CHAT_FIELD] = {"unsupported_field", "Chat message contains an unsupported field"},
    [CHAT_DUPLICATE] = {"duplicate_id", "Chat tool call ID was reused"},
    [CHAT_ACTIONS] = {"action_limit", "Chat tool batch exceeds the action limit"},
    [CHAT_ARGUMENTS] = {"arguments", "Chat tool arguments require a valid JSON object"},
    [CHAT_OUTPUT] = {"output_capacity", "Chat decision exceeds byte capacity"},
    [CHAT_HISTORY] = {"history", "Chat native history could not be serialized within bounds"}
};

const char *mu_chat_failure_code(mu_bytes_t diagnostic)
{
    size_t i;
    for (i = 1; i < sizeof(errors) / sizeof(errors[0]); ++i)
        if (diagnostic.size == strlen(errors[i].message) &&
            !memcmp(diagnostic.data, errors[i].message, diagnostic.size)) return errors[i].code;
    return "unknown";
}

typedef struct {
    const mu_chat_config_t *config;
    char history[2][MU_CHAT_JSON_CAP + 1u];
    mu_projection_t projection;
    size_t next_calls;
    char ids[MU_CHAT_ACTIONS][ID_CAP], next_ids[MU_CHAT_ACTIONS][ID_CAP];
    char wire[MU_CHAT_WIRE_CAP];
    unsigned char output[MU_CHAT_OUTPUT_CAP];
    mu_action_t actions[MU_CHAT_ACTIONS];
    size_t used;
} chat_t;

static int add(yyjson_mut_doc *d, yyjson_mut_val *obj, const char *key, yyjson_mut_val *v)
{
    yyjson_mut_val *k = yyjson_mut_str(d, key);
    return k != NULL && v != NULL && yyjson_mut_obj_add(obj, k, v);
}
static int text(yyjson_mut_doc *d, yyjson_mut_val *obj, const char *key, const char *v)
{ return add(d, obj, key, yyjson_mut_strcpy(d, v)); }
static yyjson_mut_val *span(yyjson_mut_doc *d, mu_bytes_t v)
{ return yyjson_mut_strncpy(d, v.size ? (const char *)v.data : "", v.size); }
static int equal(yyjson_val *obj, const char *key, const char *v)
{ return yyjson_equals_str(yyjson_obj_get(obj, key), v); }
static const char *string(yyjson_val *obj, const char *key)
{ return mu_json_string(yyjson_obj_get(obj, key)); }
static int identifier(const char *v)
{
    size_t i;
    if (v == NULL || !*v || strlen(v) >= ID_CAP) return 0;
    for (i = 0; v[i]; ++i) if ((unsigned char)v[i] < 33 || (unsigned char)v[i] > 126) return 0;
    return 1;
}
static int message(yyjson_mut_doc *d, yyjson_mut_val *messages, const char *role, yyjson_mut_val *content)
{
    yyjson_mut_val *m = yyjson_mut_obj(d);
    return m != NULL && text(d, m, "role", role) && add(d, m, "content", content) && yyjson_mut_arr_append(messages, m);
}
static int build_messages(chat_t *s, mu_json_writer_t *w, const mu_model_input_t *input,
                          size_t request_id, yyjson_mut_val **messages)
{
    mu_projection_delta_t delta;
    yyjson_mut_doc *d = w->doc;
    size_t i;
    if (!mu_projection_begin(w, &s->projection, input, request_id, s->history[s->projection.current],
                             MU_CHAT_JSON_CAP, &delta)) return 0;
    *messages = delta.messages;
    if (delta.fresh && !message(d, *messages, "system", yyjson_mut_strcpy(d, s->config->instructions))) return 0;
    if (delta.user)
        return message(d, *messages, "user", span(d, delta.user->data.user)) &&
            (!delta.evidence || message(d, *messages, "user", yyjson_mut_strcpy(d, delta.evidence)));
    for (i = 0; i < delta.observations.count; ++i) {
        const mu_record_t *r = &delta.observations.records[i];
        yyjson_mut_val *m = yyjson_mut_obj(d);
        const char *encoded = mu_projection_result_text(w, r);
        if (!m || !encoded || !text(d, m, "role", "tool") ||
            !text(d, m, "tool_call_id", s->ids[r->data.observation.action_id - 1]) ||
            !text(d, m, "content", encoded) || !yyjson_mut_arr_append(*messages, m)) return 0;
    }
    return !delta.steering.size || message(d, *messages, "user", span(d, delta.steering));
}
static const char *build_request(chat_t *s, mu_json_writer_t *w, yyjson_mut_val *messages,
                                 const mu_tool_spec_t *tools, size_t count, int *capacity)
{
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(d), *definitions = yyjson_mut_arr(d);
    size_t i;
    if (root == NULL || definitions == NULL || !text(d, root, "model", s->config->model) ||
        !yyjson_mut_obj_add_uint(d, root, "max_tokens", s->config->max_tokens) ||
        !yyjson_mut_obj_add_bool(d, root, "stream", false) || !add(d, root, "messages", messages)) return NULL;
    if (s->config->reasoning_effort != NULL && !text(d, root, "reasoning_effort", s->config->reasoning_effort)) return NULL;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0};
        yyjson_mut_val *tool = yyjson_mut_obj(d), *fn = yyjson_mut_obj(d), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_CHAT_JSON_CAP) &&
            mu_json_tree(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(d, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (tool == NULL || fn == NULL || parameters == NULL || !text(d, tool, "type", "function") ||
            !add(d, fn, "name", span(d, tools[i].name)) || !add(d, fn, "description", span(d, tools[i].description)) ||
            !add(d, fn, "parameters", parameters) || !add(d, tool, "function", fn) || !yyjson_mut_arr_append(definitions, tool)) return NULL;
    }
    /* Omit sampling, thinking and parallel-call switches: they are not uniform
     * across these services/models. Bounded returned batches are still serial.
     */
    if (count && (!add(d, root, "tools", definitions) || !text(d, root, "tool_choice", "auto"))) return NULL;
    return mu_vision_encode(w, &s->projection, root, MU_IMAGE_CHAT, MU_CHAT_JSON_CAP, capacity);
}
static int copy_output(chat_t *s, const char *v, mu_bytes_t *out)
{
    size_t size = strlen(v);
    if (size > sizeof(s->output) - s->used) return 0;
    *out = (mu_bytes_t){ s->output + s->used, size };
    memcpy(s->output + s->used, v, size); s->used += size; return 1;
}
static int unique_id(yyjson_mut_val *messages, const char *id)
{
    size_t i, n;
    yyjson_mut_val *m;
    yyjson_mut_arr_foreach(messages, i, n, m) {
        yyjson_mut_val *calls = yyjson_mut_obj_get(m, "tool_calls"), *call;
        size_t j, total;
        yyjson_mut_arr_foreach(calls, j, total, call)
            if (yyjson_mut_equals_str(yyjson_mut_obj_get(call, "id"), id)) return 0;
    }
    return 1;
}
static chat_error_t parse_output(chat_t *s, mu_json_writer_t *w, yyjson_mut_val *messages, yyjson_val *root, mu_model_output_t *out)
{
    yyjson_val *choices = yyjson_obj_get(root, "choices"), *choice, *m, *calls, *call, *key, *value;
    const char *visible, *refusal;
    size_t i, n, text_size;
    int nonblank = 0, refused;
    if (!mu_json_object(root) || yyjson_obj_get(root, "error") != NULL || !identifier(string(root, "id")) ||
        (yyjson_obj_get(root, "object") != NULL && !equal(root, "object", "chat.completion")) ||
        !yyjson_is_arr(choices) || yyjson_arr_size(choices) != 1) return CHAT_PROTOCOL;
    choice = yyjson_arr_get(choices, 0); m = yyjson_obj_get(choice, "message");
    if (!mu_json_object(choice) || !yyjson_is_uint(yyjson_obj_get(choice, "index")) ||
        yyjson_get_uint(yyjson_obj_get(choice, "index")) != 0 || !mu_json_object(m) || !equal(m, "role", "assistant")) return CHAT_PROTOCOL;
    if (equal(choice, "finish_reason", "length")) return CHAT_LENGTH;
    refused = equal(choice, "finish_reason", "content_filter") || equal(choice, "finish_reason", "sensitive");
    if (!refused && !equal(choice, "finish_reason", "stop") && !equal(choice, "finish_reason", "tool_calls")) return CHAT_PROTOCOL;
    /* Whitelist message payload fields, not unrelated envelope telemetry. This
     * rejects unknown execution/media payloads instead of silently dropping them.
     */
    yyjson_obj_foreach(m, i, n, key, value) {
        const char *name = mu_json_string(key);
        if (strcmp(name, "role") == 0 || strcmp(name, "tool_calls") == 0) continue;
        if (strcmp(name, "content") != 0 && strcmp(name, "reasoning_content") != 0 &&
            strcmp(name, "encrypted_content") != 0 && strcmp(name, "refusal") != 0) return CHAT_FIELD;
        if (!yyjson_is_null(value) && mu_json_string(value) == NULL) return CHAT_PROTOCOL;
    }
    s->used = 0; s->next_calls = 0;
    visible = string(m, "content"); refusal = string(m, "refusal");
    if (refusal != NULL && *refusal) refused = 1;
    if (visible != NULL) {
        mu_bytes_t ignored;
        const char *p;
        if (!copy_output(s, visible, &ignored)) return CHAT_OUTPUT;
        for (p = visible; *p; ++p) if ((unsigned char)*p > 32 && (unsigned char)*p != 127) nonblank = 1;
    }
    text_size = s->used; calls = yyjson_obj_get(m, "tool_calls");
    if (calls != NULL && !yyjson_is_null(calls) && !yyjson_is_arr(calls)) return CHAT_PROTOCOL;
    yyjson_arr_foreach(calls, i, n, call) {
        yyjson_val *fn = yyjson_obj_get(call, "function");
        const char *id = string(call, "id"), *name = string(fn, "name"), *args = string(fn, "arguments");
        mu_json_t arguments = {0};
        mu_action_t *action;
        int valid;
        size_t j;
        yyjson_val *index = yyjson_obj_get(call, "index");
        if (!mu_json_object(call) || yyjson_obj_size(call) != (index == NULL ? 3u : 4u) ||
            (index != NULL && (!yyjson_is_uint(index) || yyjson_get_uint(index) != i)) || !equal(call, "type", "function") ||
            !mu_json_object(fn) || yyjson_obj_size(fn) != 2 || !identifier(id) || !identifier(name)) return CHAT_PROTOCOL;
        if (s->next_calls == MU_CHAT_ACTIONS) return CHAT_ACTIONS;
        if (!unique_id(messages, id)) return CHAT_DUPLICATE;
        for (j = 0; j < s->next_calls; ++j) if (strcmp(id, s->next_ids[j]) == 0) return CHAT_DUPLICATE;
        if (args == NULL) return CHAT_ARGUMENTS;
        if (strlen(args) > MU_CHAT_OUTPUT_CAP) return CHAT_OUTPUT;
        valid = mu_json_read(&arguments, args, strlen(args), MU_CHAT_OUTPUT_CAP) &&
            yyjson_is_obj(yyjson_doc_get_root(arguments.doc)) && mu_json_tree(yyjson_doc_get_root(arguments.doc));
        mu_json_close(&arguments);
        if (!valid) return CHAT_ARGUMENTS;
        action = &s->actions[s->next_calls]; action->id = s->next_calls + 1;
        if (!copy_output(s, name, &action->name) || !copy_output(s, args, &action->arguments)) return CHAT_OUTPUT;
        strcpy(s->next_ids[s->next_calls++], id);
    }
    if (!refused && ((equal(choice, "finish_reason", "tool_calls") && s->next_calls == 0) ||
        (equal(choice, "finish_reason", "stop") && (s->next_calls != 0 || !nonblank)))) return CHAT_PROTOCOL;
    out->text = (mu_bytes_t){ s->output, text_size };
    out->decision = (mu_decision_t){ refused ? MU_DECISION_REFUSE : s->next_calls ? MU_DECISION_ACTIONS : MU_DECISION_COMPLETE, NULL, 0 };
    if (out->decision.kind == MU_DECISION_ACTIONS) { out->decision.actions = s->actions; out->decision.count = s->next_calls; }
    /* Preserve original reasoning and encrypted blocks exactly as values. No
     * public record carries them, and commit cannot fail while allocating copies.
     */
    return yyjson_mut_arr_append(messages, yyjson_val_mut_copy(w->doc, m)) ? CHAT_OK : CHAT_HISTORY;
}
static int open_model(void *configuration, void **state)
{
    mu_chat_config_t *c = configuration;
    chat_t *s;
    *state = NULL;
    if (c == NULL || c->model == NULL || !*c->model || strlen(c->model) >= ID_CAP || c->instructions == NULL ||
        strlen(c->instructions) > 16384 || c->max_tokens == 0 || c->post == NULL ||
        (c->reasoning_effort != NULL && !identifier(c->reasoning_effort))) return 1;
    s = calloc(1, sizeof(*s)); if (s == NULL) return 1;
    s->config = c; *state = s; return 0;
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    chat_t *s = state;
    yyjson_val *usage;
    mu_json_writer_t w = {0}; mu_json_t response = {0}; yyjson_mut_val *messages = NULL;
    const char *body;
    int capacity = 0;
    size_t size = 0; long status = 0; mu_http_result_t io;
    chat_error_t error = CHAT_CANCELLED;
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) goto done;
    error = CHAT_INPUT;
    if (!mu_vision_open(&w, &s->projection, input, MU_IMAGE_CHAT) || !build_messages(s, &w, input, request->id, &messages)) goto done;
    error = CHAT_REQUEST;
    /* The synchronous transport borrows the complete encoding from the
     * writer. Only that encoding establishes an exact byte limit failure. */
    body = build_request(s, &w, messages, tools, tool_count, &capacity);
    if (!body) { if (capacity) error = CHAT_REQUEST_CAPACITY; goto done; }
    io = s->config->post(s->config->transport, body, cancel, s->wire, sizeof(s->wire), &size, &status);
    switch (io) {
    case MU_HTTP_OK: break;
    case MU_HTTP_TIMEOUT: error = CHAT_TIMEOUT; goto done;
    case MU_HTTP_CANCELLED: error = CHAT_CANCELLED; goto done;
    case MU_HTTP_CAPACITY: error = CHAT_WIRE; goto done;
    case MU_HTTP_BUDGET: error = CHAT_BUDGET; goto done;
    default: error = CHAT_TRANSPORT; goto done;
    }
    if (status != 200) { error = CHAT_HTTP; goto done; }
    if (size > sizeof(s->wire)) { error = CHAT_WIRE; goto done; }
    error = CHAT_PROTOCOL;
    if (!mu_json_read(&response, s->wire, size, sizeof(s->wire))) goto done;
    error = parse_output(s, &w, messages, yyjson_doc_get_root(response.doc), out);
    if (error != CHAT_OK) goto done;
    error = CHAT_HISTORY;
    if (!mu_json_write(&w, messages, s->history[1u - s->projection.current], sizeof(s->history[0]))) goto done;
    error = CHAT_INPUT;
    if (!mu_projection_stage(&s->projection, input, out)) goto done;
    usage = yyjson_obj_get(yyjson_doc_get_root(response.doc), "usage");
    out->usage = mu_usage_checked(mu_usage_pair(usage, "prompt_tokens", "completion_tokens"), yyjson_obj_get(usage, "total_tokens"));
    error = CHAT_OK;
done:
    mu_json_close(&response);
    mu_json_writer_close(&w);
    if (error != CHAT_OK) {
        /* A late history failure must also withdraw every parsed action. */
        const char *message_value = errors[error].message;
        out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 };
        out->text = (mu_bytes_t){ (const unsigned char *)message_value, strlen(message_value) };
    }
    return 0;
}
static int commit(void *state)
{
    chat_t *s = state;
    if (mu_projection_commit(&s->projection)) memcpy(s->ids, s->next_ids, sizeof(s->ids));
    return 0;
}
static void discard(void *state) { mu_projection_discard(&((chat_t *)state)->projection); }
static int close_model(void *state)
{
    mu_projection_close(&((chat_t *)state)->projection);
    free(state); return 0;
}
mu_model_adapter_t mu_chat_model(mu_chat_config_t *configuration)
{
    mu_model_adapter_t a = { configuration, MU_CHAT_ACTIONS, MU_CHAT_OUTPUT_CAP, open_model, prepare, commit, discard, close_model };
    return a;
}
