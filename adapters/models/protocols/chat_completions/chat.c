#include "chat.h"
#include "shared/json.h"
#include "models/usage.h"
#include "shared/projection.h"
#include <stdlib.h>
#include <string.h>

#define WRITER_CAP (8u * 1024u * 1024u)
#define ID_CAP 128u

typedef struct {
    const mu_chat_config_t *config;
    char history[2][MU_CHAT_JSON_CAP + 1u];
    unsigned current;
    size_t index, next_index, model_id, next_model_id, calls, next_calls, run_id, next_run_id;
    size_t generation, next_generation;
    char ids[MU_CHAT_ACTIONS][ID_CAP], next_ids[MU_CHAT_ACTIONS][ID_CAP];
    char request[MU_CHAT_JSON_CAP + 1u], wire[MU_CHAT_WIRE_CAP];
    unsigned char output[MU_CHAT_OUTPUT_CAP];
    mu_action_t actions[MU_CHAT_ACTIONS];
    size_t used;
    int prepared;
} chat_t;
typedef struct { void *memory; yyjson_alc allocator; yyjson_mut_doc *doc; } writer_t;
static int writer_open(writer_t *w)
{
    w->memory = malloc(WRITER_CAP);
    if (w->memory == NULL || !yyjson_alc_pool_init(&w->allocator, w->memory, WRITER_CAP)) return 0;
    w->doc = yyjson_mut_doc_new(&w->allocator);
    return w->doc != NULL;
}
static void writer_close(writer_t *w)
{
    if (w->doc != NULL) yyjson_mut_doc_free(w->doc);
    free(w->memory);
}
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
static int serialize(writer_t *w, yyjson_mut_val *v, char *out)
{
    size_t size;
    char *encoded = yyjson_mut_val_write_opts(v, 0, &w->allocator, &size, NULL);
    if (encoded == NULL || size > MU_CHAT_JSON_CAP) return 0;
    memcpy(out, encoded, size + 1); return 1;
}
static int message(yyjson_mut_doc *d, yyjson_mut_val *messages, const char *role, yyjson_mut_val *content)
{
    yyjson_mut_val *m = yyjson_mut_obj(d);
    return m != NULL && text(d, m, "role", role) && add(d, m, "content", content) && yyjson_mut_arr_append(messages, m);
}
static int build_messages(chat_t *s, writer_t *w, const mu_model_input_t *input, yyjson_mut_val **messages)
{
    const mu_context_t *context = input->context;
    int rebuild = mu_projection_transition(input, s->generation);
    mu_json_t old = {0};
    yyjson_mut_doc *d = w->doc;
    size_t i, seen = 0;
    int ok = 0;
    if (rebuild < 0 || (!rebuild && s->index > context->count)) return 0;
    if (s->index == 0 || rebuild) {
        char *evidence = rebuild ? mu_projection_text(d, &w->allocator, input) : NULL;
        *messages = yyjson_mut_arr(d);
        return *messages != NULL && (rebuild || context->count == 1) &&
            message(d, *messages, "system", yyjson_mut_strcpy(d, s->config->instructions)) &&
            message(d, *messages, "user", span(d, context->records[0].data.user)) &&
            (!rebuild || (evidence && message(d, *messages, "user", yyjson_mut_strcpy(d, evidence))));
    }
    if (!mu_json_read(&old, s->history[s->current], strlen(s->history[s->current]), MU_CHAT_JSON_CAP)) goto done;
    *messages = yyjson_val_mut_copy(d, yyjson_doc_get_root(old.doc));
    if (*messages == NULL || !yyjson_mut_is_arr(*messages)) goto done;
    if (s->calls == 0) {
        ok = context->count - s->index == 1 && context->records[s->index].kind == MU_RECORD_USER &&
            context->records[s->index].run_id > s->run_id &&
            message(d, *messages, "user", span(d, context->records[s->index].data.user));
        goto done;
    }
    /* Only matching committed observations can extend native history. Tool
     * errors and permission denials remain facts, not fabricated success text.
     */
    for (i = s->index; i < context->count; ++i) {
        const mu_record_t *r = &context->records[i];
        yyjson_mut_val *m, *observation;
        const char *status;
        char *encoded;
        size_t id;
        if (r->kind != MU_RECORD_OBSERVATION || r->run_id != s->run_id) goto done;
        id = r->data.observation.action_id;
        if (r->data.observation.model_request_id != s->model_id || id == 0 || id > s->calls ||
            (seen & ((size_t)1 << (id - 1))) != 0) goto done;
        seen |= (size_t)1 << (id - 1);
        switch (r->data.observation.status) {
        case MU_ACTION_OK: status = "ok"; break;
        case MU_ACTION_ERROR: status = "error"; break;
        case MU_ACTION_DENIED: status = "denied"; break;
        default: goto done;
        }
        observation = yyjson_mut_obj(d); m = yyjson_mut_obj(d);
        if (observation == NULL || m == NULL || !text(d, observation, "status", status) ||
            !add(d, observation, "output", span(d, r->data.observation.output))) goto done;
        encoded = yyjson_mut_val_write_opts(observation, 0, &w->allocator, NULL, NULL);
        if (encoded == NULL || !text(d, m, "role", "tool") || !text(d, m, "tool_call_id", s->ids[id - 1]) ||
            !text(d, m, "content", encoded) || !yyjson_mut_arr_append(*messages, m)) goto done;
    }
    ok = seen == ((size_t)1 << s->calls) - 1;
done:
    mu_json_close(&old); return ok;
}
static int build_request(chat_t *s, writer_t *w, yyjson_mut_val *messages, const mu_tool_spec_t *tools, size_t count)
{
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(d), *definitions = yyjson_mut_arr(d);
    size_t i;
    if (root == NULL || definitions == NULL || !text(d, root, "model", s->config->model) ||
        !yyjson_mut_obj_add_uint(d, root, "max_tokens", s->config->max_tokens) ||
        !yyjson_mut_obj_add_bool(d, root, "stream", false) || !add(d, root, "messages", messages)) return 0;
    if (s->config->reasoning_effort != NULL && !text(d, root, "reasoning_effort", s->config->reasoning_effort)) return 0;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0};
        yyjson_mut_val *tool = yyjson_mut_obj(d), *fn = yyjson_mut_obj(d), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_CHAT_JSON_CAP) &&
            mu_json_tree(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(d, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (tool == NULL || fn == NULL || parameters == NULL || !text(d, tool, "type", "function") ||
            !add(d, fn, "name", span(d, tools[i].name)) || !add(d, fn, "description", span(d, tools[i].description)) ||
            !add(d, fn, "parameters", parameters) || !add(d, tool, "function", fn) || !yyjson_mut_arr_append(definitions, tool)) return 0;
    }
    /* Omit sampling, thinking and parallel-call switches: they are not uniform
     * across these services/models. Bounded returned batches are still serial.
     */
    if (count && (!add(d, root, "tools", definitions) || !text(d, root, "tool_choice", "auto"))) return 0;
    return serialize(w, root, s->request);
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
static int parse_output(chat_t *s, writer_t *w, yyjson_mut_val *messages, yyjson_val *root, mu_model_output_t *out)
{
    yyjson_val *choices = yyjson_obj_get(root, "choices"), *choice, *m, *calls, *call, *key, *value;
    const char *visible, *refusal;
    size_t i, n, text_size;
    int nonblank = 0, refused;
    if (!mu_json_object(root) || yyjson_obj_get(root, "error") != NULL || !identifier(string(root, "id")) ||
        (yyjson_obj_get(root, "object") != NULL && !equal(root, "object", "chat.completion")) ||
        !yyjson_is_arr(choices) || yyjson_arr_size(choices) != 1) return 0;
    choice = yyjson_arr_get(choices, 0); m = yyjson_obj_get(choice, "message");
    if (!mu_json_object(choice) || !yyjson_is_uint(yyjson_obj_get(choice, "index")) ||
        yyjson_get_uint(yyjson_obj_get(choice, "index")) != 0 || !mu_json_object(m) || !equal(m, "role", "assistant")) return 0;
    refused = equal(choice, "finish_reason", "content_filter") || equal(choice, "finish_reason", "sensitive");
    if (!refused && !equal(choice, "finish_reason", "stop") && !equal(choice, "finish_reason", "tool_calls")) return 0;
    /* Whitelist message payload fields, not unrelated envelope telemetry. This
     * rejects unknown execution/media payloads instead of silently dropping them.
     */
    yyjson_obj_foreach(m, i, n, key, value) {
        const char *name = mu_json_string(key);
        if (strcmp(name, "role") == 0 || strcmp(name, "tool_calls") == 0) continue;
        if (strcmp(name, "content") != 0 && strcmp(name, "reasoning_content") != 0 &&
            strcmp(name, "encrypted_content") != 0 && strcmp(name, "refusal") != 0) return 0;
        if (!yyjson_is_null(value) && mu_json_string(value) == NULL) return 0;
    }
    s->used = 0; s->next_calls = 0;
    visible = string(m, "content"); refusal = string(m, "refusal");
    if (refusal != NULL && *refusal) refused = 1;
    if (visible != NULL) {
        mu_bytes_t ignored;
        const char *p;
        if (!copy_output(s, visible, &ignored)) return 0;
        for (p = visible; *p; ++p) if ((unsigned char)*p > 32 && (unsigned char)*p != 127) nonblank = 1;
    }
    text_size = s->used; calls = yyjson_obj_get(m, "tool_calls");
    if (calls != NULL && !yyjson_is_null(calls) && !yyjson_is_arr(calls)) return 0;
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
            !mu_json_object(fn) || yyjson_obj_size(fn) != 2 || !identifier(id) || !identifier(name) || args == NULL ||
            s->next_calls == MU_CHAT_ACTIONS || !unique_id(messages, id)) return 0;
        for (j = 0; j < s->next_calls; ++j) if (strcmp(id, s->next_ids[j]) == 0) return 0;
        valid = mu_json_read(&arguments, args, strlen(args), MU_CHAT_OUTPUT_CAP) &&
            yyjson_is_obj(yyjson_doc_get_root(arguments.doc)) && mu_json_tree(yyjson_doc_get_root(arguments.doc));
        mu_json_close(&arguments);
        if (!valid) return 0;
        action = &s->actions[s->next_calls]; action->id = s->next_calls + 1;
        if (!copy_output(s, name, &action->name) || !copy_output(s, args, &action->arguments)) return 0;
        strcpy(s->next_ids[s->next_calls++], id);
    }
    if (!refused && ((equal(choice, "finish_reason", "tool_calls") && s->next_calls == 0) ||
        (equal(choice, "finish_reason", "stop") && (s->next_calls != 0 || !nonblank)))) return 0;
    out->text = (mu_bytes_t){ s->output, text_size };
    out->decision = (mu_decision_t){ refused ? MU_DECISION_REFUSE : s->next_calls ? MU_DECISION_ACTIONS : MU_DECISION_COMPLETE, NULL, 0 };
    if (out->decision.kind == MU_DECISION_ACTIONS) { out->decision.actions = s->actions; out->decision.count = s->next_calls; }
    /* Preserve original reasoning and encrypted blocks exactly as values. No
     * public record carries them, and commit cannot fail while allocating copies.
     */
    return yyjson_mut_arr_append(messages, yyjson_val_mut_copy(w->doc, m)) &&
        serialize(w, messages, s->history[1u - s->current]);
}
static int failure(chat_t *s, mu_model_output_t *out, const char *message_value)
{
    size_t n = strlen(message_value);
    s->prepared = 0; memcpy(s->output, message_value, n);
    out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 }; out->text = (mu_bytes_t){ s->output, n }; return 0;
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
    const mu_context_t *context = input->context;
    writer_t w = {0}; mu_json_t response = {0}; yyjson_mut_val *messages = NULL;
    size_t size = 0; long status = 0; mu_http_result_t io;
    const char *error = "Chat request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0}; out->request_id = request->id; s->prepared = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return failure(s, out, "Chat request cancelled before transmission");
    if (!writer_open(&w) || !build_messages(s, &w, input, &messages) || !build_request(s, &w, messages, tools, tool_count)) goto done;
    io = s->config->post(s->config->transport, s->request, cancel, s->wire, sizeof(s->wire), &size, &status);
    error = "Chat transport failed (no automatic retry)";
    if (io != MU_HTTP_OK) {
        if (io == MU_HTTP_TIMEOUT) error = "Chat request timed out";
        if (io == MU_HTTP_CANCELLED) error = "Chat request cancelled";
        if (io == MU_HTTP_CAPACITY) error = "Chat response exceeds byte capacity";
        if (io == MU_HTTP_BUDGET) error = "Chat model-request budget exhausted";
        goto done;
    }
    error = "Chat HTTP request rejected (body suppressed; no retry or model substitution)";
    if (status != 200) goto done;
    error = "Chat response incomplete, unsupported, ambiguous or beyond output/history capacity";
    if (size > sizeof(s->wire) || !mu_json_read(&response, s->wire, size, sizeof(s->wire)) ||
        !parse_output(s, &w, messages, yyjson_doc_get_root(response.doc), out) ||
        context->count > (size_t)-1 - 1 - out->decision.count) goto done;
    s->next_generation = input->generation;
    usage = yyjson_obj_get(yyjson_doc_get_root(response.doc), "usage");
    out->usage = mu_usage_checked(mu_usage_pair(usage, "prompt_tokens", "completion_tokens"), yyjson_obj_get(usage, "total_tokens"));
    s->next_index = context->count + 1 + out->decision.count; s->next_model_id = request->id;
    s->next_run_id = context->records[context->count - 1].run_id; s->prepared = 1; error = NULL;
done:
    mu_json_close(&response); writer_close(&w); return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    chat_t *s = state;
    if (s->prepared) {
        s->generation = s->next_generation;
        s->current = 1u - s->current; s->index = s->next_index; s->model_id = s->next_model_id; s->calls = s->next_calls;
        s->run_id = s->next_run_id;
        memcpy(s->ids, s->next_ids, sizeof(s->ids)); s->prepared = 0;
    }
    return 0;
}
static void discard(void *state) { ((chat_t *)state)->prepared = 0; }
static int close_model(void *state) { free(state); return 0; }
mu_model_adapter_t mu_chat_model(mu_chat_config_t *configuration)
{
    mu_model_adapter_t a = { configuration, MU_CHAT_ACTIONS, MU_CHAT_OUTPUT_CAP, open_model, prepare, commit, discard, close_model };
    return a;
}
