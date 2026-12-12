#include "gemini.h"
#include "shared/json.h"
#include "models/usage.h"
#include "shared/projection.h"
#include <stdlib.h>
#include <string.h>

#define WRITER_CAP (8u * 1024u * 1024u)
#define ID_CAP 128u

typedef struct {
    const mu_gemini_config_t *config;
    char history[2][MU_GEMINI_JSON_CAP + 1u];
    unsigned current;
    size_t index, next_index, model_id, next_model_id, calls, next_calls, run_id, next_run_id;
    size_t generation, next_generation;
    char ids[MU_GEMINI_ACTIONS][ID_CAP], next_ids[MU_GEMINI_ACTIONS][ID_CAP];
    char names[MU_GEMINI_ACTIONS][ID_CAP], next_names[MU_GEMINI_ACTIONS][ID_CAP];
    char request[MU_GEMINI_JSON_CAP + 1u], wire[MU_GEMINI_WIRE_CAP];
    unsigned char output[MU_GEMINI_OUTPUT_CAP];
    mu_action_t actions[MU_GEMINI_ACTIONS];
    size_t used;
    int prepared;
} gemini_t;
typedef struct { void *memory; yyjson_alc allocator; yyjson_mut_doc *doc; } writer_t;
static int writer_open(writer_t *w)
{
    w->memory = malloc(WRITER_CAP);
    if (w->memory == NULL || !yyjson_alc_pool_init(&w->allocator, w->memory, WRITER_CAP)) return 0;
    w->doc = yyjson_mut_doc_new(&w->allocator); return w->doc != NULL;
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
    if (encoded == NULL || size > MU_GEMINI_JSON_CAP) return 0;
    memcpy(out, encoded, size + 1); return 1;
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
static int build_messages(gemini_t *s, writer_t *w, const mu_model_input_t *input, yyjson_mut_val **messages)
{
    const mu_context_t *context = input->context;
    int rebuild = mu_projection_transition(input, s->generation);
    mu_json_t old = {0}; yyjson_mut_doc *d = w->doc; yyjson_mut_val *parts;
    const mu_record_t *observations[MU_GEMINI_ACTIONS] = {0};
    size_t i;
    int ok = 0;
    if (rebuild < 0 || (!rebuild && s->index > context->count)) return 0;
    if (s->index == 0 || rebuild) {
        char *evidence = rebuild ? mu_projection_text(d, &w->allocator, input) : NULL;
        *messages = yyjson_mut_arr(d);
        return *messages != NULL && (rebuild || context->count == 1) &&
            content(d, *messages, "user", text_parts(d, span(d, context->records[0].data.user))) &&
            (!rebuild || (evidence && content(d, *messages, "user", text_parts(d, yyjson_mut_strcpy(d, evidence)))));
    }
    if (!mu_json_read(&old, s->history[s->current], strlen(s->history[s->current]), MU_GEMINI_JSON_CAP)) goto done;
    *messages = yyjson_val_mut_copy(d, yyjson_doc_get_root(old.doc)); parts = yyjson_mut_arr(d);
    if (*messages == NULL || !yyjson_mut_is_arr(*messages) || parts == NULL) goto done;
    if (s->calls == 0) {
        ok = context->count - s->index == 1 && context->records[s->index].kind == MU_RECORD_USER &&
            context->records[s->index].run_id > s->run_id &&
            content(d, *messages, "user", text_parts(d, span(d, context->records[s->index].data.user)));
        goto done;
    }
    /* Restore native result order even if a caller supplies observations out of
     * order. In older Gemini responses, position is essential because IDs are absent.
     */
    for (i = s->index; i < context->count; ++i) {
        const mu_record_t *r = &context->records[i];
        size_t id;
        if (r->kind != MU_RECORD_OBSERVATION || r->run_id != s->run_id) goto done;
        id = r->data.observation.action_id;
        if (r->data.observation.model_request_id != s->model_id || id == 0 || id > s->calls || observations[id - 1] != NULL) goto done;
        observations[id - 1] = r;
    }
    for (i = 0; i < s->calls; ++i) {
        const mu_record_t *r = observations[i];
        yyjson_mut_val *part = yyjson_mut_obj(d), *fn = yyjson_mut_obj(d), *result = yyjson_mut_obj(d);
        const char *status;
        if (r == NULL) goto done;
        switch (r->data.observation.status) {
        case MU_ACTION_OK: status = "ok"; break;
        case MU_ACTION_ERROR: status = "error"; break;
        case MU_ACTION_DENIED: status = "denied"; break;
        default: goto done;
        }
        if (part == NULL || fn == NULL || result == NULL || !text(d, result, "status", status) ||
            !add(d, result, "output", span(d, r->data.observation.output)) ||
            (r->data.observation.status != MU_ACTION_OK && !text(d, result, "error", status)) ||
            !text(d, fn, "name", s->names[i]) || (*s->ids[i] && !text(d, fn, "id", s->ids[i])) ||
            !add(d, fn, "response", result) || !add(d, part, "functionResponse", fn) || !yyjson_mut_arr_append(parts, part)) goto done;
    }
    ok = content(d, *messages, "user", parts);
done:
    mu_json_close(&old); return ok;
}
static int build_request(gemini_t *s, writer_t *w, yyjson_mut_val *messages, const mu_tool_spec_t *tools, size_t count)
{
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(d), *system = yyjson_mut_obj(d), *generation = yyjson_mut_obj(d);
    yyjson_mut_val *definitions = yyjson_mut_arr(d), *container = yyjson_mut_obj(d), *array = yyjson_mut_arr(d);
    size_t i;
    if (root == NULL || system == NULL || generation == NULL || definitions == NULL || container == NULL || array == NULL ||
        !add(d, system, "parts", text_parts(d, yyjson_mut_strcpy(d, s->config->instructions))) ||
        !add(d, root, "systemInstruction", system) || !add(d, root, "contents", messages) ||
        !yyjson_mut_obj_add_uint(d, generation, "maxOutputTokens", s->config->max_tokens) ||
        !yyjson_mut_obj_add_uint(d, generation, "candidateCount", 1) || !add(d, root, "generationConfig", generation)) return 0;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0}; yyjson_mut_val *fn = yyjson_mut_obj(d), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_GEMINI_JSON_CAP) &&
            mu_json_tree(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(d, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (fn == NULL || parameters == NULL || !add(d, fn, "name", span(d, tools[i].name)) ||
            !add(d, fn, "description", span(d, tools[i].description)) || !add(d, fn, "parametersJsonSchema", parameters) ||
            !yyjson_mut_arr_append(definitions, fn)) return 0;
    }
    if (count && (!add(d, container, "functionDeclarations", definitions) || !yyjson_mut_arr_append(array, container) ||
        !add(d, root, "tools", array))) return 0;
    return serialize(w, root, s->request);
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
static int refused(gemini_t *s, writer_t *w, yyjson_mut_val *messages, mu_model_output_t *out)
{
    s->next_calls = 0;
    out->decision = (mu_decision_t){ MU_DECISION_REFUSE, NULL, 0 };
    /* Do not expose content that the service has explicitly blocked. */
    return serialize(w, messages, s->history[1u - s->current]);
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
static int parse_output(gemini_t *s, writer_t *w, yyjson_mut_val *messages, yyjson_val *root, mu_model_output_t *out)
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
            return refused(s, w, messages, out);
        }
    }
    if (!yyjson_is_arr(candidates) || yyjson_arr_size(candidates) != 1) return 0;
    candidate = yyjson_arr_get(candidates, 0);
    if (!mu_json_object(candidate) || (yyjson_obj_get(candidate, "index") != NULL &&
        (!yyjson_is_uint(yyjson_obj_get(candidate, "index")) || yyjson_get_uint(yyjson_obj_get(candidate, "index")) != 0))) return 0;
    if (safety_reason(string(candidate, "finishReason"))) return refused(s, w, messages, out);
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
    return yyjson_mut_arr_append(messages, yyjson_val_mut_copy(w->doc, native)) && serialize(w, messages, s->history[1u - s->current]);
}
static int failure(gemini_t *s, mu_model_output_t *out, const char *message_value)
{
    size_t n = strlen(message_value);
    s->prepared = 0; memcpy(s->output, message_value, n);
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
    const mu_context_t *context = input->context;
    gemini_t *s = state; writer_t w = {0}; mu_json_t response = {0}; yyjson_mut_val *messages = NULL;
    size_t size = 0; long status = 0; mu_http_result_t io;
    const char *error = "Gemini request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0}; out->request_id = request->id; s->prepared = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return failure(s, out, "Gemini request cancelled before transmission");
    if (!writer_open(&w) || !build_messages(s, &w, input, &messages) || !build_request(s, &w, messages, tools, tool_count)) goto done;
    io = s->config->post(s->config->transport, s->request, cancel, s->wire, sizeof(s->wire), &size, &status);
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
        !parse_output(s, &w, messages, yyjson_doc_get_root(response.doc), out) || context->count > (size_t)-1 - 1 - out->decision.count) goto done;
    s->next_generation = input->generation;
    out->usage = generation_usage(yyjson_obj_get(yyjson_doc_get_root(response.doc), "usageMetadata"));
    s->next_index = context->count + 1 + out->decision.count; s->next_model_id = request->id;
    s->next_run_id = context->records[context->count - 1].run_id; s->prepared = 1; error = NULL;
done:
    mu_json_close(&response); writer_close(&w); return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    gemini_t *s = state;
    if (s->prepared) {
        s->generation = s->next_generation;
        s->current = 1u - s->current; s->index = s->next_index; s->model_id = s->next_model_id; s->calls = s->next_calls;
        s->run_id = s->next_run_id;
        memcpy(s->ids, s->next_ids, sizeof(s->ids)); memcpy(s->names, s->next_names, sizeof(s->names)); s->prepared = 0;
    }
    return 0;
}
static void discard(void *state) { ((gemini_t *)state)->prepared = 0; }
static int close_model(void *state) { free(state); return 0; }
mu_model_adapter_t mu_gemini_model(mu_gemini_config_t *configuration)
{
    mu_model_adapter_t a = { configuration, MU_GEMINI_ACTIONS, MU_GEMINI_OUTPUT_CAP, open_model, prepare, commit, discard, close_model };
    return a;
}
