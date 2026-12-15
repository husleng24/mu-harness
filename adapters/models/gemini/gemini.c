#include "gemini.h"
#include "shared/json.h"
#include "models/usage.h"
#include "models/vision.h"
#include <stdlib.h>
#include <string.h>

#define ID_CAP 128u

typedef struct {
    const mu_gemini_config_t *config;
    char history[2][MU_GEMINI_JSON_CAP + 1u];
    mu_projection_t projection;
    size_t next_calls;
    char ids[MU_GEMINI_ACTIONS][ID_CAP], next_ids[MU_GEMINI_ACTIONS][ID_CAP];
    char names[MU_GEMINI_ACTIONS][ID_CAP], next_names[MU_GEMINI_ACTIONS][ID_CAP];
    char wire[MU_GEMINI_WIRE_CAP];
    unsigned char output[MU_GEMINI_OUTPUT_CAP];
    mu_action_t actions[MU_GEMINI_ACTIONS];
    size_t used;
} gemini_t;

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
static yyjson_mut_val *text_parts(yyjson_mut_doc *d, yyjson_mut_val *value)
{
    yyjson_mut_val *parts = yyjson_mut_arr(d), *part = yyjson_mut_obj(d);
    return parts != NULL && part != NULL && add(d, part, "text", value) && yyjson_mut_arr_append(parts, part) ? parts : NULL;
}
static int content(yyjson_mut_doc *d, yyjson_mut_val *messages, const char *role, yyjson_mut_val *parts)
{
    yyjson_mut_val *m = yyjson_mut_obj(d);
    return m != NULL && text(d, m, "role", role) && add(d, m, "parts", parts) && yyjson_mut_arr_append(messages, m);
}
static int build_messages(gemini_t *s, mu_json_writer_t *w, const mu_model_input_t *input,
                          size_t request_id, yyjson_mut_val **messages)
{
    mu_projection_delta_t delta;
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *parts;
    const mu_record_t *observations[MU_GEMINI_ACTIONS] = {0};
    size_t i;
    if (!mu_projection_begin(w, &s->projection, input, request_id, s->history[s->projection.current],
                             MU_GEMINI_JSON_CAP, &delta)) return 0;
    *messages = delta.messages;
    if (delta.user)
        return content(d, *messages, "user", text_parts(d, span(d, delta.user->data.user))) &&
            (!delta.evidence || content(d, *messages, "user", text_parts(d, yyjson_mut_strcpy(d, delta.evidence))));
    /* The shared check proves a permutation of 1..calls. Restore native order
     * because older Gemini responses have no IDs and rely on position. */
    parts = yyjson_mut_arr(d);
    if (!parts || delta.observations.count > MU_GEMINI_ACTIONS) return 0;
    for (i = 0; i < delta.observations.count; ++i) {
        const mu_record_t *r = &delta.observations.records[i];
        observations[r->data.observation.action_id - 1] = r;
    }
    for (i = 0; i < delta.observations.count; ++i) {
        const mu_record_t *r = observations[i];
        yyjson_mut_val *part = yyjson_mut_obj(d), *fn = yyjson_mut_obj(d);
        yyjson_mut_val *result = mu_projection_result(w, r);
        if (!part || !fn || !result ||
            (r->data.observation.status != MU_ACTION_OK &&
             !text(d, result, "error", r->data.observation.status == MU_ACTION_ERROR ? "error" : "denied")) ||
            !text(d, fn, "name", s->names[i]) || (*s->ids[i] && !text(d, fn, "id", s->ids[i])) ||
            !add(d, fn, "response", result) || !add(d, part, "functionResponse", fn) || !yyjson_mut_arr_append(parts, part)) return 0;
    }
    if (delta.steering.size) {
        yyjson_mut_val *part = yyjson_mut_obj(d);
        if (!part || !add(d, part, "text", span(d, delta.steering)) || !yyjson_mut_arr_append(parts, part)) return 0;
    }
    return content(d, *messages, "user", parts);
}
static const char *build_request(gemini_t *s, mu_json_writer_t *w, yyjson_mut_val *messages, const mu_tool_spec_t *tools, size_t count)
{
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(d), *system = yyjson_mut_obj(d), *generation = yyjson_mut_obj(d);
    yyjson_mut_val *definitions = yyjson_mut_arr(d), *container = yyjson_mut_obj(d), *array = yyjson_mut_arr(d);
    size_t i;
    if (root == NULL || system == NULL || generation == NULL || definitions == NULL || container == NULL || array == NULL ||
        !add(d, system, "parts", text_parts(d, yyjson_mut_strcpy(d, s->config->instructions))) ||
        !add(d, root, "systemInstruction", system) || !add(d, root, "contents", messages) ||
        !yyjson_mut_obj_add_uint(d, generation, "maxOutputTokens", s->config->max_tokens) ||
        !yyjson_mut_obj_add_uint(d, generation, "candidateCount", 1) || !add(d, root, "generationConfig", generation)) return NULL;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0}; yyjson_mut_val *fn = yyjson_mut_obj(d), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_GEMINI_JSON_CAP) &&
            mu_json_tree(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(d, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (fn == NULL || parameters == NULL || !add(d, fn, "name", span(d, tools[i].name)) ||
            !add(d, fn, "description", span(d, tools[i].description)) || !add(d, fn, "parametersJsonSchema", parameters) ||
            !yyjson_mut_arr_append(definitions, fn)) return NULL;
    }
    if (count && (!add(d, container, "functionDeclarations", definitions) || !yyjson_mut_arr_append(array, container) ||
        !add(d, root, "tools", array))) return NULL;
    return mu_vision_encode(w, &s->projection, root, MU_IMAGE_GEMINI, MU_GEMINI_JSON_CAP, NULL);
}
static int copy_output(gemini_t *s, const char *v, mu_bytes_t *out)
{
    size_t size = strlen(v);
    if (size > sizeof(s->output) - s->used) return 0;
    *out = (mu_bytes_t){ s->output + s->used, size };
    memcpy(s->output + s->used, v, size); s->used += size; return 1;
}
static int unique_id(yyjson_mut_val *messages, const char *id)
{
    yyjson_mut_val *m; size_t i, n;
    yyjson_mut_arr_foreach(messages, i, n, m) {
        yyjson_mut_val *parts = yyjson_mut_obj_get(m, "parts"), *part; size_t j, total;
        yyjson_mut_arr_foreach(parts, j, total, part) {
            yyjson_mut_val *fn = yyjson_mut_obj_get(part, "functionCall");
            if (yyjson_mut_equals_str(yyjson_mut_obj_get(fn, "id"), id)) return 0;
        }
    }
    return 1;
}
static int safety_reason(const char *reason)
{
    return reason != NULL && (strcmp(reason, "SAFETY") == 0 || strcmp(reason, "BLOCKLIST") == 0 ||
        strcmp(reason, "PROHIBITED_CONTENT") == 0 || strcmp(reason, "SPII") == 0 || strcmp(reason, "RECITATION") == 0);
}
static int refused(mu_model_output_t *out)
{
    /* Do not expose content that the service has explicitly blocked. */
    out->decision = (mu_decision_t){ MU_DECISION_REFUSE, NULL, 0 };
    return 1;
}
static mu_token_usage_t generation_usage(yyjson_val *object)
{
    /* Cached input is already part of promptTokenCount, tool prompts are not. */
    mu_token_usage_t usage = mu_usage_pair(object, "promptTokenCount", "candidatesTokenCount");
    yyjson_val *tools = yyjson_obj_get(object, "toolUsePromptTokenCount");
    yyjson_val *thoughts = yyjson_obj_get(object, "thoughtsTokenCount");
    if ((tools && !mu_usage_add(&usage.input, tools)) || (thoughts && !mu_usage_add(&usage.output, thoughts)))
        return (mu_token_usage_t){0};
    return mu_usage_checked(usage, yyjson_obj_get(object, "totalTokenCount"));
}
static int parse_output(gemini_t *s, mu_json_writer_t *w, yyjson_mut_val *messages, yyjson_val *root, mu_model_output_t *out)
{
    yyjson_val *candidates = yyjson_obj_get(root, "candidates"), *candidate, *native, *parts, *part;
    yyjson_val *feedback = yyjson_obj_get(root, "promptFeedback");
    size_t i, n, text_size;
    int nonblank = 0;
    if (!mu_json_object(root) || yyjson_obj_get(root, "error") != NULL) return 0;
    if (feedback != NULL) {
        const char *reason;
        if (!mu_json_object(feedback)) return 0;
        reason = string(feedback, "blockReason");
        if (yyjson_obj_get(feedback, "blockReason") != NULL) {
            if (!safety_reason(reason) || (candidates != NULL && (!yyjson_is_arr(candidates) || yyjson_arr_size(candidates) != 0))) return 0;
            return refused(out);
        }
    }
    if (!yyjson_is_arr(candidates) || yyjson_arr_size(candidates) != 1) return 0;
    candidate = yyjson_arr_get(candidates, 0);
    if (!mu_json_object(candidate) || (yyjson_obj_get(candidate, "index") != NULL &&
        (!yyjson_is_uint(yyjson_obj_get(candidate, "index")) || yyjson_get_uint(yyjson_obj_get(candidate, "index")) != 0))) return 0;
    if (safety_reason(string(candidate, "finishReason"))) return refused(out);
    if (!equal(candidate, "finishReason", "STOP")) return 0;
    native = yyjson_obj_get(candidate, "content"); parts = yyjson_obj_get(native, "parts");
    if (!mu_json_object(native) || yyjson_obj_size(native) != 2 || !equal(native, "role", "model") || !yyjson_is_arr(parts)) return 0;
    s->used = 0; s->next_calls = 0;
    yyjson_arr_foreach(parts, i, n, part) {
        yyjson_val *key, *v, *thought, *signature, *value, *fn; size_t j, total;
        if (!mu_json_object(part)) return 0;
        yyjson_obj_foreach(part, j, total, key, v) {
            const char *name = mu_json_string(key); (void)v;
            if (strcmp(name, "text") != 0 && strcmp(name, "functionCall") != 0 &&
                strcmp(name, "thought") != 0 && strcmp(name, "thoughtSignature") != 0) return 0;
        }
        thought = yyjson_obj_get(part, "thought"); signature = yyjson_obj_get(part, "thoughtSignature");
        value = yyjson_obj_get(part, "text"); fn = yyjson_obj_get(part, "functionCall");
        if ((thought != NULL && !yyjson_is_bool(thought)) || (signature != NULL &&
            (mu_json_string(signature) == NULL || !*mu_json_string(signature))) ||
            (value != NULL && fn != NULL) || (value == NULL && fn == NULL && signature == NULL) ||
            (fn != NULL && yyjson_is_true(thought))) return 0;
        if (value != NULL) {
            const char *text_value = mu_json_string(value), *p; mu_bytes_t ignored;
            if (text_value == NULL) return 0;
            if (!yyjson_is_true(thought)) {
                if (!copy_output(s, text_value, &ignored)) return 0;
                for (p = text_value; *p; ++p) if ((unsigned char)*p > 32 && (unsigned char)*p != 127) nonblank = 1;
            }
        }
    }
    text_size = s->used;
    yyjson_arr_foreach(parts, i, n, part) {
        yyjson_val *fn = yyjson_obj_get(part, "functionCall"), *args;
        const char *id, *name; char *encoded; size_t j; mu_action_t *action;
        if (fn == NULL) continue;
        id = string(fn, "id"); name = string(fn, "name"); args = yyjson_obj_get(fn, "args");
        if (!mu_json_object(fn) || yyjson_obj_size(fn) != 1u + (yyjson_obj_get(fn, "id") != NULL ? 1u : 0u) + (args != NULL ? 1u : 0u) ||
            !identifier(name) || (yyjson_obj_get(fn, "id") != NULL && !identifier(id)) ||
            (args != NULL && (!yyjson_is_obj(args) || !mu_json_tree(args))) || s->next_calls == MU_GEMINI_ACTIONS) return 0;
        if (id != NULL) {
            if (!unique_id(messages, id)) return 0;
            for (j = 0; j < s->next_calls; ++j) if (strcmp(id, s->next_ids[j]) == 0) return 0;
        }
        encoded = args == NULL ? "{}" : yyjson_val_write_opts(args, 0, &w->allocator, NULL, NULL);
        action = &s->actions[s->next_calls]; action->id = s->next_calls + 1;
        if (encoded == NULL || !copy_output(s, name, &action->name) || !copy_output(s, encoded, &action->arguments)) return 0;
        strcpy(s->next_ids[s->next_calls], id == NULL ? "" : id); strcpy(s->next_names[s->next_calls++], name);
    }
    if (s->next_calls == 0 && !nonblank) return 0;
    out->text = (mu_bytes_t){ s->output, text_size };
    out->decision = (mu_decision_t){ s->next_calls ? MU_DECISION_ACTIONS : MU_DECISION_COMPLETE, NULL, 0 };
    if (s->next_calls) { out->decision.actions = s->actions; out->decision.count = s->next_calls; }
    /* Parts are copied as an ordered whole, preserving opaque signatures on
     * text and calls. Reconstructing only visible text would break later turns.
     */
    return yyjson_mut_arr_append(messages, yyjson_val_mut_copy(w->doc, native));
}
static int failure(gemini_t *s, mu_model_output_t *out, const char *message_value)
{
    size_t n = strlen(message_value);
    memcpy(s->output, message_value, n);
    out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 }; out->text = (mu_bytes_t){ s->output, n }; return 0;
}
static int open_model(void *configuration, void **state)
{
    mu_gemini_config_t *c = configuration; gemini_t *s;
    *state = NULL;
    if (c == NULL || c->instructions == NULL || strlen(c->instructions) > 16384 || c->max_tokens == 0 || c->post == NULL) return 1;
    s = calloc(1, sizeof(*s)); if (s == NULL) return 1;
    s->config = c; *state = s; return 0;
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    gemini_t *s = state;
    const char *body;
    mu_json_writer_t w = {0}; mu_json_t response = {0}; yyjson_mut_val *messages = NULL;
    size_t size = 0; long status = 0; mu_http_result_t io;
    const char *error = "Gemini request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return failure(s, out, "Gemini request cancelled before transmission");
    if (!mu_vision_open(&w, &s->projection, input, MU_IMAGE_GEMINI) || !build_messages(s, &w, input, request->id, &messages) ||
        !(body = build_request(s, &w, messages, tools, tool_count))) goto done;
    io = s->config->post(s->config->transport, body, cancel, s->wire, sizeof(s->wire), &size, &status);
    error = "Gemini transport failed (no automatic retry)";
    if (io != MU_HTTP_OK) {
        if (io == MU_HTTP_TIMEOUT) error = "Gemini request timed out";
        if (io == MU_HTTP_CANCELLED) error = "Gemini request cancelled";
        if (io == MU_HTTP_CAPACITY) error = "Gemini response exceeds byte capacity";
        if (io == MU_HTTP_BUDGET) error = "Gemini model-request budget exhausted";
        goto done;
    }
    error = "Gemini HTTP request rejected (body suppressed; no retry or model substitution)";
    if (status != 200) goto done;
    error = "Gemini response incomplete, unsupported, ambiguous or beyond output/history capacity";
    if (size > sizeof(s->wire) || !mu_json_read(&response, s->wire, size, sizeof(s->wire)) ||
        !parse_output(s, &w, messages, yyjson_doc_get_root(response.doc), out) ||
        !mu_json_write(&w, messages, s->history[1u - s->projection.current], sizeof(s->history[0])) ||
        !mu_projection_stage(&s->projection, input, out)) goto done;
    out->usage = generation_usage(yyjson_obj_get(yyjson_doc_get_root(response.doc), "usageMetadata"));
    error = NULL;
done:
    mu_json_close(&response); mu_json_writer_close(&w); return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    gemini_t *s = state;
    if (mu_projection_commit(&s->projection)) {
        memcpy(s->ids, s->next_ids, sizeof(s->ids));
        memcpy(s->names, s->next_names, sizeof(s->names));
    }
    return 0;
}
static void discard(void *state) { mu_projection_discard(&((gemini_t *)state)->projection); }
static int close_model(void *state)
{
    mu_projection_close(&((gemini_t *)state)->projection);
    free(state); return 0;
}
mu_model_adapter_t mu_gemini_model(mu_gemini_config_t *configuration)
{
    mu_model_adapter_t a = { configuration, MU_GEMINI_ACTIONS, MU_GEMINI_OUTPUT_CAP, open_model, prepare, commit, discard, close_model };
    return a;
}
