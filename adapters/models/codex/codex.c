#include "codex.h"
#include "shared/json.h"
#include "models/usage.h"
#include "shared/projection.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Fixed pools bound private protocol growth. No parser/serializer allocation is
 * deferred to commit; it only publishes already prepared buffers and mappings.
 */
#define WRITER_CAP (8u * 1024u * 1024u)
#define ID_CAP 128u

typedef struct {
    const mu_codex_config_t *config;
    char history[2][MU_CODEX_JSON_CAP + 1u];
    unsigned current;
    size_t index, next_index, model_id, next_model_id, calls, next_calls, run_id, next_run_id;
    size_t generation, next_generation;
    char call_ids[MU_CODEX_ACTIONS][ID_CAP], next_ids[MU_CODEX_ACTIONS][ID_CAP];
    char wire[MU_CODEX_WIRE_CAP], request[MU_CODEX_JSON_CAP + 1u];
    unsigned char output[MU_CODEX_OUTPUT_CAP];
    size_t used;
    mu_action_t actions[MU_CODEX_ACTIONS];
    int prepared;
} codex_t;

typedef struct {
    void *memory;
    yyjson_alc allocator;
    yyjson_mut_doc *doc;
} writer_t;

static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
static const char *string(yyjson_val *obj, const char *key)
{
    return mu_json_string(yyjson_obj_get(obj, key));
}
static int equal(yyjson_val *obj, const char *key, const char *value)
{
    return yyjson_equals_str(yyjson_obj_get(obj, key), value);
}
static int nonblank(const char *value)
{
    for (; *value; ++value) if ((unsigned char)*value > 32 && (unsigned char)*value != 127) return 1;
    return 0;
}
static int identifier(const char *id)
{
    size_t i;
    if (id == NULL || *id == 0 || strlen(id) >= ID_CAP) return 0;
    for (i = 0; id[i]; ++i) if ((unsigned char)id[i] < 33 || (unsigned char)id[i] > 126) return 0;
    return 1;
}
static int writer_open(writer_t *w)
{
    *w = (writer_t){0};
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
static int add(yyjson_mut_doc *doc, yyjson_mut_val *object, const char *key, yyjson_mut_val *value)
{
    yyjson_mut_val *name = yyjson_mut_str(doc, key);
    return name != NULL && value != NULL && yyjson_mut_obj_add(object, name, value);
}
static int text(yyjson_mut_doc *doc, yyjson_mut_val *object, const char *key, const char *value)
{
    return add(doc, object, key, yyjson_mut_strcpy(doc, value));
}
static int serialize(writer_t *w, yyjson_mut_val *root, char *out)
{
    size_t size;
    char *encoded;
    yyjson_mut_doc_set_root(w->doc, root);
    encoded = yyjson_mut_write_opts(w->doc, 0, &w->allocator, &size, NULL);
    if (encoded == NULL || size > MU_CODEX_JSON_CAP) return 0;
    memcpy(out, encoded, size + 1);
    return 1;
}
static int failure(codex_t *s, mu_model_output_t *out, const char *message)
{
    size_t size = strlen(message);
    s->prepared = 0;
    memcpy(s->output, message, size);
    out->decision = (mu_decision_t){ MU_DECISION_FAILURE, NULL, 0 };
    out->text = (mu_bytes_t){ s->output, size };
    return 0;
}
static int message(yyjson_mut_doc *doc, yyjson_mut_val *input, const char *role, mu_bytes_t span)
{
    yyjson_mut_val *item = yyjson_mut_obj(doc);
    return item != NULL && text(doc, item, "role", role) &&
        add(doc, item, "content", yyjson_mut_strncpy(doc, span.size ? (const char *)span.data : "", span.size)) &&
        yyjson_mut_arr_append(input, item);
}
static int build_input(codex_t *s, writer_t *w, yyjson_mut_val **input, const mu_model_input_t *model_input)
{
    const mu_context_t *context = model_input->context;
    int rebuild = mu_projection_transition(model_input, s->generation);
    mu_json_t old = {0};
    size_t i, seen = 0;
    int ok = 0;
    yyjson_mut_doc *doc = w->doc;
    if (rebuild < 0 || (!rebuild && s->index > context->count)) return 0;
    if (s->index == 0 || rebuild) {
        mu_bytes_t policy = { (const unsigned char *)s->config->instructions, strlen(s->config->instructions) };
        *input = yyjson_mut_arr(doc);
        if (*input == NULL || (!rebuild && context->count != 1) ||
            !message(doc, *input, "developer", policy) ||
            !message(doc, *input, "user", context->records[0].data.user)) return 0;
        if (rebuild) {
            char *evidence = mu_projection_text(doc, &w->allocator, model_input);
            mu_bytes_t bytes;
            if (!evidence) return 0;
            bytes = (mu_bytes_t){ (const unsigned char *)evidence, strlen(evidence) };
            if (!message(doc, *input, "user", bytes)) return 0;
        }
        return 1;
    }
    if (!mu_json_read(&old, s->history[s->current], strlen(s->history[s->current]), MU_CODEX_JSON_CAP)) goto done;
    *input = yyjson_val_mut_copy(doc, yyjson_doc_get_root(old.doc));
    if (*input == NULL || !yyjson_mut_is_arr(*input)) goto done;
    if (s->calls == 0) {
        /* A completed turn can accept one new USER without rebuilding native
         * history from public text or replaying any previous tool call. */
        ok = context->count - s->index == 1 && context->records[s->index].kind == MU_RECORD_USER &&
            context->records[s->index].run_id > s->run_id &&
            message(doc, *input, "user", context->records[s->index].data.user);
        goto done;
    }
    for (i = s->index; i < context->count; ++i) {
        const mu_record_t *record = &context->records[i];
        size_t id;
        yyjson_mut_val *item, *result;
        char *encoded;
        size_t size;
        const char *status;
        if (record->kind != MU_RECORD_OBSERVATION || record->run_id != s->run_id) goto done;
        id = record->data.observation.action_id;
        if (record->data.observation.model_request_id != s->model_id ||
            id == 0 || id > s->calls || (seen & ((size_t)1 << (id - 1))) != 0) goto done;
        seen |= (size_t)1 << (id - 1);
        switch (record->data.observation.status) {
        case MU_ACTION_OK: status = "ok"; break;
        case MU_ACTION_ERROR: status = "error"; break;
        case MU_ACTION_DENIED: status = "denied"; break;
        default: goto done;
        }
        result = yyjson_mut_obj(doc);
        if (result == NULL || !text(doc, result, "status", status) ||
            !add(doc, result, "output", yyjson_mut_strncpy(doc,
                record->data.observation.output.size ? (const char *)record->data.observation.output.data : "",
                record->data.observation.output.size))) goto done;
        encoded = yyjson_mut_val_write_opts(result, 0, &w->allocator, &size, NULL);
        item = yyjson_mut_obj(doc);
        if (encoded == NULL || item == NULL || !text(doc, item, "type", "function_call_output") ||
            !text(doc, item, "call_id", s->call_ids[id - 1]) ||
            !text(doc, item, "output", encoded) || !yyjson_mut_arr_append(*input, item)) goto done;
    }
    ok = seen == ((size_t)1 << s->calls) - 1;
done:
    mu_json_close(&old);
    return ok;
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
static int build_request(codex_t *s, writer_t *w, yyjson_mut_val *input,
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
        !yyjson_mut_arr_add_str(doc, include, "reasoning.encrypted_content") || !add(doc, root, "include", include)) return 0;
    if (s->config->reasoning_effort) {
        yyjson_mut_val *reasoning = yyjson_mut_obj(doc);
        if (!reasoning || !text(doc, reasoning, "effort", s->config->reasoning_effort) ||
            !add(doc, root, "reasoning", reasoning)) return 0;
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
            !add(doc, tool, "description", yyjson_mut_strncpy(doc,
                tools[i].description.size ? (const char *)tools[i].description.data : "", tools[i].description.size)) ||
            !add(doc, tool, "parameters", parameters) || !yyjson_mut_obj_add_bool(doc, tool, "strict", true) ||
            !yyjson_mut_arr_append(definitions, tool)) return 0;
    }
    return add(doc, root, "tools", definitions) && serialize(w, root, s->request);
}

/* Only a complete terminal response can produce actions. Deltas are validated
 * as JSON events but never executed, even if they contain complete-looking calls.
 */
static int sse(codex_t *s, size_t size, mu_json_t *terminal)
{
    size_t pos = 0, used = 0;
    int ended = 0;
    char response_id[ID_CAP] = "";
    if (memchr(s->wire, 0, size) != NULL) return 0;
    if (size >= 3 && memcmp(s->wire, "\xef\xbb\xbf", 3) == 0) pos = 3;
    while (pos < size) {
        size_t start = pos, length;
        while (pos < size && s->wire[pos] != '\r' && s->wire[pos] != '\n') ++pos;
        if (pos == size) return 0;
        length = pos - start;
        if (s->wire[pos++] == '\r' && pos < size && s->wire[pos] == '\n') ++pos;
        if (length == 0) {
            mu_json_t event = {0};
            yyjson_val *root, *response;
            const char *type, *id;
            int complete;
            if (used == 0) continue;
            s->request[--used] = 0;
            if (strcmp(s->request, "[DONE]") == 0) {
                if (terminal->doc == NULL || ended) return 0;
                ended = 1; used = 0; continue;
            }
            if (terminal->doc != NULL || ended || !mu_json_read(&event, s->request, used, MU_CODEX_JSON_CAP)) {
                mu_json_close(&event); return 0;
            }
            root = yyjson_doc_get_root(event.doc);
            type = string(root, "type");
            if (!mu_json_object(root) || type == NULL || strcmp(type, "error") == 0 ||
                strcmp(type, "response.failed") == 0 || strcmp(type, "response.incomplete") == 0) {
                mu_json_close(&event); return 0;
            }
            complete = strcmp(type, "response.completed") == 0 || strcmp(type, "response.done") == 0;
            if (complete || strcmp(type, "response.created") == 0 || strcmp(type, "response.in_progress") == 0) {
                response = yyjson_obj_get(root, "response");
                id = string(response, "id");
                if (!mu_json_object(response) || !identifier(id) ||
                    (*response_id != 0 && strcmp(response_id, id) != 0)) { mu_json_close(&event); return 0; }
                strcpy(response_id, id);
            }
            if (complete) *terminal = event;
            else mu_json_close(&event);
            used = 0;
        } else if (length >= 5 && memcmp(s->wire + start, "data:", 5) == 0) {
            start += 5; length -= 5;
            if (length && s->wire[start] == ' ') { ++start; --length; }
            if (length >= MU_CODEX_JSON_CAP - used) return 0;
            memcpy(s->request + used, s->wire + start, length);
            used += length; s->request[used++] = '\n';
        } else if (s->wire[start] != ':' &&
                   !(length >= 6 && memcmp(s->wire + start, "event:", 6) == 0) &&
                   !(length >= 3 && memcmp(s->wire + start, "id:", 3) == 0) &&
                   !(length >= 6 && memcmp(s->wire + start, "retry:", 6) == 0)) return 0;
    }
    return used == 0 && terminal->doc != NULL;
}
static int copy_output(codex_t *s, const char *text_value, mu_bytes_t *span)
{
    size_t size = strlen(text_value);
    if (size > sizeof(s->output) - s->used) return 0;
    span->data = s->output + s->used;
    span->size = size;
    memcpy(s->output + s->used, text_value, size);
    s->used += size;
    return 1;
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
static int native_item(writer_t *w, yyjson_mut_val *input, yyjson_val *item)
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
static int parse_output(codex_t *s, writer_t *w, yyjson_mut_val *input, yyjson_val *response, mu_model_output_t *out)
{
    yyjson_val *items = yyjson_obj_get(response, "output"), *item;
    size_t i, count, text_size = 0;
    int final = 0, refused = 0;
    if (!mu_json_object(response) || !equal(response, "status", "completed") || !yyjson_is_arr(items) ||
        (yyjson_obj_get(response, "error") != NULL && !yyjson_is_null(yyjson_obj_get(response, "error"))) ||
        (yyjson_obj_get(response, "incomplete_details") != NULL && !yyjson_is_null(yyjson_obj_get(response, "incomplete_details")))) return 0;
    s->used = 0; s->next_calls = 0;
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
                mu_bytes_t span;
                if (!mu_json_object(part)) return 0;
                if (equal(part, "type", "output_text")) value = string(part, "text");
                else if (equal(part, "type", "refusal")) { value = string(part, "refusal"); refused = 1; }
                else return 0;
                if (value == NULL || !copy_output(s, value, &span)) return 0;
                if (nonblank(value) && message_final) final = 1;
            }
        }
    }
    text_size = s->used;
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
            if (!copy_output(s, name, &action->name) || !copy_output(s, arguments, &action->arguments)) return 0;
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
    return serialize(w, input, s->history[1u - s->current]);
}
static int open_model(void *configuration, void **state)
{
    mu_codex_config_t *config = configuration;
    codex_t *s;
    *state = NULL;
    if (config == NULL || config->model == NULL || !*config->model || strlen(config->model) >= ID_CAP ||
        config->instructions == NULL || strlen(config->instructions) > 16384 || config->post == NULL) return 1;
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
    const mu_context_t *context = model_input->context;
    writer_t w = {0};
    mu_json_t terminal = {0};
    yyjson_val *response, *usage;
    yyjson_mut_val *input = NULL;
    size_t size = 0;
    long status = 0;
    mu_http_result_t io;
    const char *error = "Codex request/history exceeds bounds or contains invalid context/schema";
    *out = (mu_model_output_t){0};
    out->request_id = request->id;
    s->prepared = 0;
    if (stopped(cancel)) return failure(s, out, "Codex request cancelled before transmission");
    if (!writer_open(&w) || !build_input(s, &w, &input, model_input) || !build_request(s, &w, input, tools, tool_count)) goto done;
    io = s->config->post(s->config->transport, s->request, cancel, s->wire, sizeof(s->wire), &size, &status);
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
    if (size > sizeof(s->wire) || !sse(s, size, &terminal)) goto done;
    error = "Codex output incomplete, unsupported, ambiguous or beyond output/history capacity";
    response = yyjson_obj_get(yyjson_doc_get_root(terminal.doc), "response");
    if (!parse_output(s, &w, input, response, out)) goto done;
    if (context->count > (size_t)-1 - 1 - out->decision.count) goto done;
    s->next_generation = model_input->generation;
    usage = yyjson_obj_get(response, "usage");
    out->usage = mu_usage_checked(mu_usage_pair(usage, "input_tokens", "output_tokens"), yyjson_obj_get(usage, "total_tokens"));
    s->next_index = context->count + 1 + out->decision.count;
    s->next_model_id = request->id;
    s->next_run_id = context->records[context->count - 1].run_id;
    s->prepared = 1;
    error = NULL;
done:
    mu_json_close(&terminal);
    writer_close(&w);
    return error == NULL ? 0 : failure(s, out, error);
}
static int commit(void *state)
{
    codex_t *s = state;
    if (s->prepared) {
        s->generation = s->next_generation;
        s->current = 1u - s->current;
        s->index = s->next_index;
        s->model_id = s->next_model_id;
        s->run_id = s->next_run_id;
        s->calls = s->next_calls;
        memcpy(s->call_ids, s->next_ids, sizeof(s->call_ids));
        s->prepared = 0;
    }
    return 0;
}
static void discard(void *state) { ((codex_t *)state)->prepared = 0; }
static int close_model(void *state) { free(state); return 0; }
mu_model_adapter_t mu_codex_model(mu_codex_config_t *configuration)
{
    mu_model_adapter_t adapter = { configuration, MU_CODEX_ACTIONS, MU_CODEX_OUTPUT_CAP,
        open_model, prepare, commit, discard, close_model };
    return adapter;
}
