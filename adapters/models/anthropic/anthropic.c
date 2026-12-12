#include "anthropic.h"
#include "shared/json.h"
#include "models/usage.h"
#include "shared/projection.h"
#include <stdlib.h>
#include <string.h>

#define WRITER_CAP (8u * 1024u * 1024u)
#define ID_CAP 128u

typedef struct {
    const mu_anthropic_config_t *config;
    char history[2][MU_ANTHROPIC_JSON_CAP + 1u];
    unsigned current;
    size_t index, next_index, model_id, next_model_id, calls, next_calls, run_id, next_run_id;
    size_t generation, next_generation;
    char ids[MU_ANTHROPIC_ACTIONS][ID_CAP], next_ids[MU_ANTHROPIC_ACTIONS][ID_CAP];
    char request[MU_ANTHROPIC_JSON_CAP + 1u], wire[MU_ANTHROPIC_WIRE_CAP];
    unsigned char output[MU_ANTHROPIC_OUTPUT_CAP];
    mu_action_t actions[MU_ANTHROPIC_ACTIONS];
    size_t used;
    int prepared;
} anthropic_t;
typedef struct {
    void *memory;
    yyjson_alc allocator;
    yyjson_mut_doc *doc;
} writer_t;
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
static int add(yyjson_mut_doc *doc, yyjson_mut_val *obj, const char *key, yyjson_mut_val *value)
{
    yyjson_mut_val *name = yyjson_mut_str(doc, key);
    return name != NULL && value != NULL && yyjson_mut_obj_add(obj, name, value);
}
static int text(yyjson_mut_doc *doc, yyjson_mut_val *obj, const char *key, const char *value)
{
    return add(doc, obj, key, yyjson_mut_strcpy(doc, value));
}
static int equal(yyjson_val *obj, const char *key, const char *value)
{
    return yyjson_equals_str(yyjson_obj_get(obj, key), value);
}
static const char *string(yyjson_val *obj, const char *key)
{
    return mu_json_string(yyjson_obj_get(obj, key));
}
static int identifier(const char *value)
{
    size_t i;
    if (value == NULL || !*value || strlen(value) >= ID_CAP) return 0;
    for (i = 0; value[i]; ++i) if ((unsigned char)value[i] < 33 || (unsigned char)value[i] > 126) return 0;
    return 1;
}
static int serialize(writer_t *w, yyjson_mut_val *value, char *out)
{
    size_t size;
    char *encoded = yyjson_mut_val_write_opts(value, 0, &w->allocator, &size, NULL);
    if (encoded == NULL || size > MU_ANTHROPIC_JSON_CAP) return 0;
    memcpy(out, encoded, size + 1);
    return 1;
}
static int message(yyjson_mut_doc *doc, yyjson_mut_val *messages, const char *role, yyjson_mut_val *content)
{
    yyjson_mut_val *item = yyjson_mut_obj(doc);
    return item != NULL && text(doc, item, "role", role) && add(doc, item, "content", content) &&
        yyjson_mut_arr_append(messages, item);
}
static yyjson_mut_val *span(yyjson_mut_doc *doc, mu_bytes_t value)
{
    return yyjson_mut_strncpy(doc, value.size ? (const char *)value.data : "", value.size);
}
static int build_messages(anthropic_t *s, writer_t *w, const mu_model_input_t *input, yyjson_mut_val **messages)
{
    const mu_context_t *context = input->context;
    int rebuild = mu_projection_transition(input, s->generation);
    mu_json_t old = {0};
    yyjson_mut_doc *doc = w->doc;
    yyjson_mut_val *results;
    size_t i, seen = 0;
    int ok = 0;
    if (rebuild < 0 || (!rebuild && s->index > context->count)) return 0;
    if (s->index == 0 || rebuild) {
        char *evidence = rebuild ? mu_projection_text(doc, &w->allocator, input) : NULL;
        *messages = yyjson_mut_arr(doc);
        return *messages != NULL && (rebuild || context->count == 1) &&
            message(doc, *messages, "user", span(doc, context->records[0].data.user)) &&
            (!rebuild || (evidence && message(doc, *messages, "user", yyjson_mut_strcpy(doc, evidence))));
    }
    if (!mu_json_read(&old, s->history[s->current], strlen(s->history[s->current]), MU_ANTHROPIC_JSON_CAP)) goto done;
    *messages = yyjson_val_mut_copy(doc, yyjson_doc_get_root(old.doc));
    results = yyjson_mut_arr(doc);
    if (*messages == NULL || !yyjson_mut_is_arr(*messages) || results == NULL) goto done;
    if (s->calls == 0) {
        ok = context->count - s->index == 1 && context->records[s->index].kind == MU_RECORD_USER &&
            context->records[s->index].run_id > s->run_id &&
            message(doc, *messages, "user", span(doc, context->records[s->index].data.user));
        goto done;
    }
    /* One following user message carries all results. Public correlation IDs
     * are checked before projecting them back to private tool_use_id strings.
     */
    for (i = s->index; i < context->count; ++i) {
        const mu_record_t *record = &context->records[i];
        yyjson_mut_val *item, *observation;
        const char *status;
        char *encoded;
        size_t id;
        if (record->kind != MU_RECORD_OBSERVATION || record->run_id != s->run_id) goto done;
        id = record->data.observation.action_id;
        if (record->data.observation.model_request_id != s->model_id || id == 0 || id > s->calls ||
            (seen & ((size_t)1 << (id - 1))) != 0) goto done;
        seen |= (size_t)1 << (id - 1);
        switch (record->data.observation.status) {
        case MU_ACTION_OK: status = "ok"; break;
        case MU_ACTION_ERROR: status = "error"; break;
        case MU_ACTION_DENIED: status = "denied"; break;
        default: goto done;
        }
        observation = yyjson_mut_obj(doc);
        item = yyjson_mut_obj(doc);
        if (observation == NULL || item == NULL || !text(doc, observation, "status", status) ||
            !add(doc, observation, "output", span(doc, record->data.observation.output))) goto done;
        encoded = yyjson_mut_val_write_opts(observation, 0, &w->allocator, NULL, NULL);
        if (encoded == NULL || !text(doc, item, "type", "tool_result") ||
            !text(doc, item, "tool_use_id", s->ids[id - 1]) || !text(doc, item, "content", encoded) ||
            !yyjson_mut_obj_add_bool(doc, item, "is_error", record->data.observation.status != MU_ACTION_OK) ||
            !yyjson_mut_arr_append(results, item)) goto done;
    }
    ok = seen == ((size_t)1 << s->calls) - 1 && message(doc, *messages, "user", results);
done:
    mu_json_close(&old);
    return ok;
}
static int build_request(anthropic_t *s, writer_t *w, yyjson_mut_val *messages,
                         const mu_tool_spec_t *tools, size_t count)
{
    yyjson_mut_doc *doc = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(doc), *definitions = yyjson_mut_arr(doc), *choice = yyjson_mut_obj(doc);
    size_t i;
    if (root == NULL || definitions == NULL || choice == NULL ||
        !text(doc, root, "model", s->config->model) || !text(doc, root, "system", s->config->instructions) ||
        !yyjson_mut_obj_add_uint(doc, root, "max_tokens", s->config->max_tokens) ||
        !yyjson_mut_obj_add_bool(doc, root, "stream", false) || !add(doc, root, "messages", messages)) return 0;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0};
        yyjson_mut_val *tool = yyjson_mut_obj(doc), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_ANTHROPIC_JSON_CAP) &&
            mu_json_object(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(doc, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (tool == NULL || parameters == NULL || !add(doc, tool, "name", span(doc, tools[i].name)) ||
            !add(doc, tool, "description", span(doc, tools[i].description)) ||
            !add(doc, tool, "input_schema", parameters) || !yyjson_mut_arr_append(definitions, tool)) return 0;
    }
    if (count != 0 && (!text(doc, choice, "type", "auto") ||
        !yyjson_mut_obj_add_bool(doc, choice, "disable_parallel_tool_use", true) ||
        !add(doc, root, "tool_choice", choice) || !add(doc, root, "tools", definitions))) return 0;
    return serialize(w, root, s->request);
}
static int copy_output(anthropic_t *s, const char *value, mu_bytes_t *out)
{
    size_t size = strlen(value);
    if (size > sizeof(s->output) - s->used) return 0;
    *out = (mu_bytes_t){ s->output + s->used, size };
    memcpy(s->output + s->used, value, size);
    s->used += size;
    return 1;
}
static int unique_id(yyjson_mut_val *messages, const char *id)
{
    size_t i, count;
    yyjson_mut_val *message_value;
    yyjson_mut_arr_foreach(messages, i, count, message_value) {
        yyjson_mut_val *content = yyjson_mut_obj_get(message_value, "content"), *block;
        size_t j, total;
        if (!yyjson_mut_equals_str(yyjson_mut_obj_get(message_value, "role"), "assistant")) continue;
        yyjson_mut_arr_foreach(content, j, total, block)
            if (yyjson_mut_equals_str(yyjson_mut_obj_get(block, "type"), "tool_use") &&
                yyjson_mut_equals_str(yyjson_mut_obj_get(block, "id"), id)) return 0;
    }
    return 1;
}
static mu_token_usage_t message_usage(yyjson_val *object)
{
    /* Messages reports cache writes and hits separately from input_tokens. */
    mu_token_usage_t usage = mu_usage_pair(object, "input_tokens", "output_tokens");
    yyjson_val *created = yyjson_obj_get(object, "cache_creation_input_tokens");
    yyjson_val *read = yyjson_obj_get(object, "cache_read_input_tokens");
    if ((created && !yyjson_is_null(created) && !mu_usage_add(&usage.input, created)) ||
        (read && !yyjson_is_null(read) && !mu_usage_add(&usage.input, read))) return (mu_token_usage_t){0};
    return mu_usage_checked(usage, NULL);
}
static int parse_output(anthropic_t *s, writer_t *w, yyjson_mut_val *messages, yyjson_val *root, mu_model_output_t *out)
{
    yyjson_val *content = yyjson_obj_get(root, "content"), *block;
    yyjson_mut_val *native;
    size_t i, count, text_size;
    int nonblank = 0, refused = equal(root, "stop_reason", "refusal");
    if (!mu_json_object(root) || !equal(root, "type", "message") || !equal(root, "role", "assistant") ||
        !identifier(string(root, "id")) || !yyjson_is_arr(content) ||
        (!refused && !equal(root, "stop_reason", "end_turn") && !equal(root, "stop_reason", "tool_use")) ||
        (yyjson_obj_get(root, "stop_sequence") != NULL && !yyjson_is_null(yyjson_obj_get(root, "stop_sequence")))) return 0;
    s->used = 0; s->next_calls = 0;
    /* Collect visible text first. Thinking is retained only in native history,
     * never exposed as public answer text, tool arguments or diagnostics.
     */
    yyjson_arr_foreach(content, i, count, block) {
        if (!mu_json_object(block)) return 0;
        if (equal(block, "type", "text")) {
            const char *value = string(block, "text"), *p;
            mu_bytes_t ignored;
            if (value == NULL || !copy_output(s, value, &ignored)) return 0;
            for (p = value; *p; ++p) if ((unsigned char)*p > 32 && (unsigned char)*p != 127) nonblank = 1;
        }
    }
    text_size = s->used;
    yyjson_arr_foreach(content, i, count, block) {
        if (equal(block, "type", "tool_use")) {
            const char *id = string(block, "id"), *name = string(block, "name");
            yyjson_val *input = yyjson_obj_get(block, "input");
            char *arguments;
            size_t j;
            mu_action_t *action;
            if (!identifier(id) || !identifier(name) || !mu_json_object(input) ||
                s->next_calls == MU_ANTHROPIC_ACTIONS || !unique_id(messages, id)) return 0;
            for (j = 0; j < s->next_calls; ++j) if (strcmp(id, s->next_ids[j]) == 0) return 0;
            arguments = yyjson_val_write_opts(input, 0, &w->allocator, NULL, NULL);
            action = &s->actions[s->next_calls]; action->id = s->next_calls + 1;
            if (arguments == NULL || !copy_output(s, name, &action->name) || !copy_output(s, arguments, &action->arguments)) return 0;
            strcpy(s->next_ids[s->next_calls++], id);
        } else if (equal(block, "type", "thinking")) {
            const char *signature = string(block, "signature");
            if (string(block, "thinking") == NULL || signature == NULL || !*signature) return 0;
        } else if (equal(block, "type", "redacted_thinking")) {
            const char *data = string(block, "data");
            if (data == NULL || !*data) return 0;
        } else if (!equal(block, "type", "text")) return 0;
    }
    /* Refusal wins over proposed tools. Other stop reasons must agree with the
     * complete content, so neither truncated calls nor commentary imply success.
     */
    if (!refused && ((equal(root, "stop_reason", "tool_use") && s->next_calls == 0) ||
        (equal(root, "stop_reason", "end_turn") && (s->next_calls != 0 || !nonblank)))) return 0;
    out->text = (mu_bytes_t){ s->output, text_size };
    out->decision = (mu_decision_t){ refused ? MU_DECISION_REFUSE :
        s->next_calls ? MU_DECISION_ACTIONS : MU_DECISION_COMPLETE, NULL, 0 };
    if (out->decision.kind == MU_DECISION_ACTIONS) {
        out->decision.actions = s->actions; out->decision.count = s->next_calls;
    }
    /* Copy entire validated blocks in order, including opaque signatures. This
     * is a protocol projection of committed facts, not a second execution log.
     */
    native = yyjson_val_mut_copy(w->doc, content);
    return native != NULL && message(w->doc, messages, "assistant", native) &&
        serialize(w, messages, s->history[1u - s->current]);
}
static int failure(anthropic_t *s, mu_model_output_t *out, const char *message_value)
{
    size_t size = strlen(message_value);
    s->prepared = 0;
    memcpy(s->output, message_value, size);
    out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 };
    out->text = (mu_bytes_t){ s->output, size };
    return 0;
}
static int open_model(void *configuration, void **state)
{
    mu_anthropic_config_t *config = configuration;
    anthropic_t *s;
    *state = NULL;
    if (config == NULL || config->model == NULL || !*config->model || strlen(config->model) >= ID_CAP ||
        config->instructions == NULL || strlen(config->instructions) > 16384 || config->max_tokens == 0 || config->post == NULL) return 1;
    s = calloc(1, sizeof(*s));
    if (s == NULL) return 1;
    s->config = config; *state = s;
    return 0;
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                   size_t tool_count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    anthropic_t *s = state;
    const mu_context_t *context = input->context;
    writer_t w = {0};
    mu_json_t response = {0};
    yyjson_mut_val *messages = NULL;
    size_t size = 0;
    long status = 0;
    mu_http_result_t io;
    const char *error = "Anthropic request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0}; out->request_id = request->id; s->prepared = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return failure(s, out, "Anthropic request cancelled before transmission");
    if (!writer_open(&w) || !build_messages(s, &w, input, &messages) ||
        !build_request(s, &w, messages, tools, tool_count)) goto done;
    io = s->config->post(s->config->transport, s->request, cancel, s->wire, sizeof(s->wire), &size, &status);
    error = "Anthropic transport failed (no automatic retry)";
    if (io != MU_HTTP_OK) {
        if (io == MU_HTTP_TIMEOUT) error = "Anthropic request timed out";
        if (io == MU_HTTP_CANCELLED) error = "Anthropic request cancelled";
        if (io == MU_HTTP_CAPACITY) error = "Anthropic response exceeds byte capacity";
        if (io == MU_HTTP_BUDGET) error = "Anthropic model-request budget exhausted";
        goto done;
    }
    error = "Anthropic HTTP request rejected (body suppressed; no retry or model substitution)";
    if (status != 200) goto done;
    error = "Anthropic response incomplete, unsupported, ambiguous or beyond output/history capacity";
    if (size > sizeof(s->wire) || !mu_json_read(&response, s->wire, size, sizeof(s->wire)) ||
        !parse_output(s, &w, messages, yyjson_doc_get_root(response.doc), out) ||
        context->count > (size_t)-1 - 1 - out->decision.count) goto done;
    s->next_generation = input->generation;
    out->usage = message_usage(yyjson_obj_get(yyjson_doc_get_root(response.doc), "usage"));
    s->next_index = context->count + 1 + out->decision.count;
    s->next_model_id = request->id;
    s->next_run_id = context->records[context->count - 1].run_id; s->prepared = 1;
    error = NULL;
done:
    mu_json_close(&response); writer_close(&w);
    return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    anthropic_t *s = state;
    if (s->prepared) {
        s->generation = s->next_generation;
        s->current = 1u - s->current; s->index = s->next_index;
        s->model_id = s->next_model_id; s->calls = s->next_calls; s->run_id = s->next_run_id;
        memcpy(s->ids, s->next_ids, sizeof(s->ids)); s->prepared = 0;
    }
    return 0;
}
static void discard(void *state) { ((anthropic_t *)state)->prepared = 0; }
static int close_model(void *state) { free(state); return 0; }
mu_model_adapter_t mu_anthropic_model(mu_anthropic_config_t *configuration)
{
    mu_model_adapter_t adapter = { configuration, MU_ANTHROPIC_ACTIONS, MU_ANTHROPIC_OUTPUT_CAP,
        open_model, prepare, commit, discard, close_model };
    return adapter;
}
