#include "chat.h"
#include "models/fields.h"
#include "models/usage.h"
#include "models/vision.h"
#include <stdlib.h>
#include <string.h>

/* Keep the wire protocol and all diagnostic vocabulary inside this adapter.
 * The Host copies only the public message, never a response or native ID. */
typedef enum {
    CHAT_OK, CHAT_INPUT, CHAT_REQUEST, CHAT_REQUEST_CAPACITY, CHAT_TRANSPORT, CHAT_TIMEOUT, CHAT_CANCELLED,
    CHAT_WIRE, CHAT_BUDGET, CHAT_INCOMPLETE, CHAT_UNSENT, CHAT_HTTP, CHAT_PROTOCOL, CHAT_LENGTH, CHAT_FIELD,
    CHAT_DUPLICATE, CHAT_ACTIONS, CHAT_ARGUMENTS, CHAT_OUTPUT, CHAT_HISTORY, CHAT_WINDOW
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
    [CHAT_INCOMPLETE] = {"incomplete", "Chat response transfer interrupted"},
    [CHAT_UNSENT] = {"unsent", "Chat request interrupted before transmission"},
    [CHAT_HTTP] = {"http", "Chat HTTP request rejected (body suppressed)"},
    [CHAT_PROTOCOL] = {"protocol", "Chat response has invalid or unsupported structure"},
    [CHAT_LENGTH] = {"length", "Chat generation stopped at the output length limit"},
    [CHAT_FIELD] = {"unsupported_field", "Chat message contains an unsupported field"},
    [CHAT_DUPLICATE] = {"duplicate_id", "Chat tool call ID was reused"},
    [CHAT_ACTIONS] = {"action_limit", "Chat tool batch exceeds the action limit"},
    [CHAT_ARGUMENTS] = {"arguments", "Chat tool arguments require a valid JSON object"},
    [CHAT_OUTPUT] = {"output_capacity", "Chat decision exceeds byte capacity"},
    [CHAT_HISTORY] = {"history", "Chat native history could not be serialized within bounds"},
    [CHAT_WINDOW] = {"context_window", "Chat request exceeds the estimated model input budget"}
};

const char *mu_chat_failure_code(mu_bytes_t diagnostic)
{
    size_t i;
    for (i = 1; i < sizeof(errors) / sizeof(errors[0]); ++i)
        if (diagnostic.size == strlen(errors[i].message) &&
            !memcmp(diagnostic.data, errors[i].message, diagnostic.size)) return errors[i].code;
    return "unknown";
}

#define FLASH_WINDOW 1000000u
#define NATIVE_HISTORY (MU_CHAT_NATIVE_REQUEST_CAP + MU_CHAT_WIRE_CAP)

/* Usage and its corresponding history advance together. No discarded or
 * uncommitted reply can calibrate a later estimate. */
typedef struct {
    size_t prefix_bytes, tokens, tools, underestimate;
} calibration_t;
typedef struct {
    char *text;
    calibration_t calibration;
} history_t;

typedef struct {
    const mu_chat_config_t *config;
    int native;
    history_t history[2];
    mu_projection_t projection;
    size_t next_calls;
    char ids[MU_CHAT_ACTIONS][MU_MODEL_ID_CAP], next_ids[MU_CHAT_ACTIONS][MU_MODEL_ID_CAP];
    char wire[MU_CHAT_WIRE_CAP];
    unsigned char output[MU_CHAT_OUTPUT_CAP];
    mu_action_t actions[MU_CHAT_ACTIONS];
} chat_t;

typedef struct {
    mu_json_writer_t writer;
    yyjson_alc *scratch;
    size_t remaining;
    yyjson_mut_val *messages;
    const char *body;
    mu_model_measurement_t measurement;
    calibration_t calibration;
    size_t estimate, transient_bytes;
} encoding_t;

/* yyjson can request six bytes of encoding space per string byte. Allow
 * two such buffers (request and updated history), document copies and
 * growth slack. Charge cumulative payload plus realloc growth until close,
 * with no credit for freed chunks that the dynamic allocator may retain. */
static void *scratch_malloc(void *context, size_t bytes)
{
    encoding_t *e = context;
    if (bytes > e->remaining) return NULL;
    e->remaining -= bytes;
    return e->scratch->malloc(e->scratch->ctx, bytes);
}
static void *scratch_realloc(void *context, void *ptr, size_t old, size_t bytes)
{
    encoding_t *e = context;
    size_t growth = bytes > old ? bytes - old : 0;
    if (growth > e->remaining) return NULL;
    e->remaining -= growth;
    return e->scratch->realloc(e->scratch->ctx, ptr, old, bytes);
}
static void scratch_free(void *context, void *ptr)
{
    encoding_t *e = context;
    e->scratch->free(e->scratch->ctx, ptr);
}
static int open_encoding(chat_t *s, const mu_model_input_t *input, encoding_t *e)
{
    if (!s->native) return mu_vision_open(&e->writer, &s->projection, input, MU_IMAGE_CHAT);
    if (!input || input->user_attachment.size || s->projection.prepared) return 0;
    e->scratch = yyjson_alc_dyn_new();
    if (!e->scratch) return 0;
    e->remaining = 16u * NATIVE_HISTORY;
    e->writer.allocator = (yyjson_alc){scratch_malloc, scratch_realloc, scratch_free, e};
    e->writer.doc = yyjson_mut_doc_new(&e->writer.allocator);
    return e->writer.doc != NULL;
}
static void close_encoding(encoding_t *e)
{
    mu_json_writer_close(&e->writer);
    if (e->scratch) yyjson_alc_dyn_free(e->scratch);
}

static int message(yyjson_mut_doc *d, yyjson_mut_val *messages, const char *role, yyjson_mut_val *content)
{
    yyjson_mut_val *m = yyjson_mut_obj(d);
    return m != NULL && text(d, m, "role", role) && add(d, m, "content", content) && yyjson_mut_arr_append(messages, m);
}
static int envelope(mu_bytes_t input)
{
    mu_json_t parsed = {0};
    yyjson_val *root;
    int valid = mu_json_read(&parsed, input.data, input.size, MU_CHAT_NATIVE_REQUEST_CAP) &&
        mu_json_object(root = yyjson_doc_get_root(parsed.doc)) && yyjson_obj_size(root) &&
        !yyjson_obj_get(root, "budget");
    mu_json_close(&parsed);
    return valid;
}
static int build_messages(chat_t *s, mu_json_writer_t *w, const mu_model_input_t *input,
                          size_t request_id, yyjson_mut_val **messages)
{
    mu_projection_delta_t delta;
    yyjson_mut_doc *d = w->doc;
    size_t i;
    if (!mu_projection_begin(w, &s->projection, input, request_id, s->history[s->projection.current].text,
                             s->native ? NATIVE_HISTORY : MU_CHAT_JSON_CAP, &delta)) return 0;
    *messages = delta.messages;
    /* Tool and rebuilt evidence envelopes are constructed locally. Validate
     * caller-supplied envelopes before adding a trusted sibling field. */
    if (s->native && s->config->budget_json &&
        ((delta.user && !envelope(delta.user->data.user)) ||
         (delta.steering.size && !envelope(delta.steering)))) return 0;
    if (delta.fresh && !message(d, *messages, "system", yyjson_mut_strcpy(d, s->config->instructions))) return 0;
    if (delta.user)
        return message(d, *messages, "user", json_span(d, delta.user->data.user)) &&
            (!delta.evidence || message(d, *messages, "user", yyjson_mut_strcpy(d, delta.evidence)));
    for (i = 0; i < delta.observations.count; ++i) {
        const mu_record_t *r = &delta.observations.records[i];
        yyjson_mut_val *m = yyjson_mut_obj(d);
        const char *encoded = mu_projection_result_text(w, r);
        if (!m || !encoded || !text(d, m, "role", "tool") ||
            !text(d, m, "tool_call_id", s->ids[r->data.observation.action_id - 1]) ||
            !text(d, m, "content", encoded) || !yyjson_mut_arr_append(*messages, m)) return 0;
    }
    return !delta.steering.size || message(d, *messages, "user", json_span(d, delta.steering));
}
/* The last envelope is JSON inside a string. Insert the validated field
 * verbatim so unrelated evidence bytes never change. Restore it before
 * staging the private history: no future decision replays an old grant. */
static const char *with_budget(encoding_t *e, yyjson_mut_val *root, const char *snapshot)
{
    static const char field[] = ",\"budget\":";
    mu_json_writer_t *w = &e->writer;
    yyjson_mut_val *content = yyjson_mut_obj_get(yyjson_mut_arr_get_last(e->messages), "content");
    yyjson_val *grant;
    const char *original = yyjson_mut_get_str(content), *body = NULL;
    size_t n = yyjson_mut_get_len(content), at = n, size = strlen(snapshot), extra, escaped, tokens;
    mu_json_t parsed = {0};
    char *copy;
    if (!original || !mu_json_read(&parsed, snapshot, size, MU_CHAT_JSON_CAP) ||
        !yyjson_is_obj(yyjson_doc_get_root(parsed.doc)) || !mu_json_tree(yyjson_doc_get_root(parsed.doc))) goto done;
    /* Only the caller's snapshot may lower this decision's reserve. Use
     * the same value for preflight and the outgoing provider request. */
    grant = yyjson_obj_get(yyjson_doc_get_root(parsed.doc), "max_tokens");
    if (grant) {
        uint64_t limit = yyjson_get_uint(grant);
        if (!yyjson_is_uint(grant) || !limit || limit > e->measurement.output_reserve ||
            !yyjson_mut_set_uint(yyjson_mut_obj_get(root, "max_tokens"), limit)) goto done;
        e->measurement.output_reserve = (size_t)limit;
    }
    while (at && original[at - 1] != '}') --at;
    extra = sizeof(field) - 1 + size;
    if (!at || n >= SIZE_MAX - extra) goto done;
    --at;
    copy = w->allocator.malloc(w->allocator.ctx, n + extra + 1);
    if (!copy) goto done;
    memcpy(copy, original, at);
    memcpy(copy + at, field, sizeof(field) - 1);
    memcpy(copy + at + sizeof(field) - 1, snapshot, size);
    memcpy(copy + at + extra, original + at, n - at);
    copy[n + extra] = 0;
    /* Exclude this field from the replayable byte prefix. Measure the
     * escaped fragment with the wire encoder, minus its enclosing quotes. */
    if (!yyjson_mut_val_write_opts(yyjson_mut_strn(w->doc, copy + at, extra), 0, &w->allocator, &escaped, NULL) ||
        escaped < 2 || !yyjson_mut_set_strn(content, copy, n + extra)) goto done;
    e->transient_bytes = escaped - 2;
    /* The top-level decimal may also change width on the next turn. */
    for (tokens = e->measurement.output_reserve; tokens; tokens /= 10) ++e->transient_bytes;
    body = yyjson_mut_val_write_opts(root, 0, &w->allocator, NULL, NULL);
    yyjson_mut_set_strn(content, original, n);
done:
    mu_json_close(&parsed);
    return body;
}
static const char *build_request(chat_t *s, encoding_t *e,
                                 const mu_tool_spec_t *tools, size_t count, int *capacity)
{
    mu_json_writer_t *w = &e->writer;
    yyjson_mut_doc *d = w->doc;
    yyjson_mut_val *root = yyjson_mut_obj(d), *definitions = yyjson_mut_arr(d);
    size_t i;
    e->measurement.output_reserve = s->config->max_tokens;
    if (root == NULL || definitions == NULL || !text(d, root, "model", s->config->model) ||
        !yyjson_mut_obj_add_uint(d, root, "max_tokens", e->measurement.output_reserve) ||
        !yyjson_mut_obj_add_bool(d, root, "stream", false) || !add(d, root, "messages", e->messages)) return NULL;
    if (s->config->reasoning_effort != NULL && !text(d, root, "reasoning_effort", s->config->reasoning_effort)) return NULL;
    for (i = 0; i < count; ++i) {
        mu_json_t schema = {0};
        yyjson_mut_val *tool = yyjson_mut_obj(d), *fn = yyjson_mut_obj(d), *parameters = NULL;
        if (mu_json_read(&schema, tools[i].parameters_schema.data, tools[i].parameters_schema.size, MU_CHAT_JSON_CAP) &&
            mu_json_tree(yyjson_doc_get_root(schema.doc)) && equal(yyjson_doc_get_root(schema.doc), "type", "object"))
            parameters = yyjson_val_mut_copy(d, yyjson_doc_get_root(schema.doc));
        mu_json_close(&schema);
        if (tool == NULL || fn == NULL || parameters == NULL || !text(d, tool, "type", "function") ||
            !add(d, fn, "name", json_span(d, tools[i].name)) || !add(d, fn, "description", json_span(d, tools[i].description)) ||
            !add(d, fn, "parameters", parameters) || !add(d, tool, "function", fn) || !yyjson_mut_arr_append(definitions, tool)) return NULL;
    }
    /* Omit sampling, thinking and parallel-call switches: they are not uniform
     * across these services/models. Bounded returned batches are still serial.
     */
    if (count && (!add(d, root, "tools", definitions) || !text(d, root, "tool_choice", "auto"))) return NULL;
    /* The native path is text-only. Retain the length even when over budget. */
    if (s->native && s->config->budget_json) return with_budget(e, root, s->config->budget_json);
    if (s->native) return yyjson_mut_val_write_opts(root, 0, &w->allocator, NULL, NULL);
    return mu_vision_encode(w, &s->projection, root, MU_IMAGE_CHAT, MU_CHAT_JSON_CAP, capacity);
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
    mu_model_buffer_t buffer = {s->output, sizeof(s->output), 0};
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
    s->next_calls = 0;
    visible = string(m, "content"); refusal = string(m, "refusal");
    if (refusal != NULL && *refusal) refused = 1;
    if (visible != NULL) {
        if (!copy_output(&buffer, visible, NULL)) return CHAT_OUTPUT;
        nonblank = has_visible_text(visible);
    }
    text_size = buffer.used; calls = yyjson_obj_get(m, "tool_calls");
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
        if (!copy_action_fields(&buffer, action, name, args)) return CHAT_OUTPUT;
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
    if (c == NULL || c->model == NULL || !*c->model || strlen(c->model) >= MU_MODEL_ID_CAP || c->instructions == NULL ||
        strlen(c->instructions) > 16384 || c->max_tokens == 0 || c->post == NULL ||
        (c->reasoning_effort != NULL && !identifier(c->reasoning_effort))) return 1;
    s = calloc(1, sizeof(*s)); if (s == NULL) return 1;
    s->config = c; *state = s; return 0;
}
/* Once a usage report exists, only the new suffix needs a local estimate.
 * The immutable tool registry guarantees the same prefix for an unchanged
 * visible count. A replacement generation cannot use old billing counters. */
static chat_error_t budget(const chat_t *s, const mu_model_input_t *input, size_t tools, encoding_t *e)
{
    const calibration_t *h = &s->history[s->projection.current].calibration;
    const mu_projection_cursor_t *cursor = s->projection.cursor + s->projection.current;
    mu_model_measurement_t *m = &e->measurement;
    size_t bytes, previous = 0, estimate, margin;
    m->window = FLASH_WINDOW;
    m->request_bytes = strlen(e->body);
    if (m->request_bytes > MU_CHAT_NATIVE_REQUEST_CAP) {
        m->fit = MU_MODEL_EXCEEDS;
        return CHAT_REQUEST_CAPACITY;
    }
    bytes = m->request_bytes;
    if (cursor->generation == input->generation && h->tokens && tools == h->tools &&
        h->prefix_bytes <= bytes && cursor->run_id == input->context->records[input->context->count - 1].run_id) {
        previous = h->tokens;
        bytes -= h->prefix_bytes;
        e->calibration = *h;
    }
    /* Estimate only unmetered text. A 3-byte divisor plus one eighth
     * covered the measured cold prompts (see docs/native-chat.md).
     * Also cover the largest observed shortfall in this generation. */
    estimate = (bytes + 2) / 3;
    margin = (estimate + 7) / 8;
    if (margin < e->calibration.underestimate) margin = e->calibration.underestimate;
    e->estimate = previous + estimate;
    m->input_tokens = e->estimate + margin;
    if (m->input_tokens > m->window - m->output_reserve) {
        m->fit = MU_MODEL_WINDOW;
        return CHAT_WINDOW;
    }
    m->fit = MU_MODEL_FITS;
    return CHAT_OK;
}
static chat_error_t encode(chat_t *s, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                           size_t count, size_t id, encoding_t *e)
{
    int capacity = 0;
    if (!open_encoding(s, input, e) || !build_messages(s, &e->writer, input, id, &e->messages)) return CHAT_INPUT;
    e->body = build_request(s, e, tools, count, &capacity);
    if (!e->body) return capacity ? CHAT_REQUEST_CAPACITY : CHAT_REQUEST;
    return s->native ? budget(s, input, count, e) : CHAT_OK;
}
static mu_model_measurement_t measure(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
                                      size_t count, const mu_request_t *request)
{
    encoding_t e = {0};
    chat_t *s = state;
    chat_error_t error;
    /* Images belong to multi-turn sessions. Preflight must not stage one. */
    if (!input || input->user_attachment.size || s->projection.images) return e.measurement;
    error = encode(s, input, tools, count, request->id, &e);
    if (!s->native) {
        if (error == CHAT_OK) {
            e.measurement.fit = MU_MODEL_FITS;
            e.measurement.request_bytes = strlen(e.body);
        } else if (error == CHAT_REQUEST_CAPACITY) e.measurement.fit = MU_MODEL_EXCEEDS;
    }
    close_encoding(&e);
    return e.measurement;
}

/* Preallocate for the entire encoded request and one complete wire reply.
 * The native history is just the message array plus the assistant object,
 * both subsets of these encodings. Check the exact size again when staging. */
static int reserve_history(history_t *next, size_t bytes)
{
    free(next->text);
    *next = (history_t){0};
    next->text = malloc(bytes + 1);
    return next->text != NULL;
}
static void save_usage(history_t *next, encoding_t *e, size_t tools, mu_token_usage_t usage)
{
    size_t size;
    calibration_t *c = &next->calibration;
    yyjson_mut_val *assistant = yyjson_mut_arr_get_last(e->messages);
    /* Missing or unusable accounting never invalidates an otherwise valid
     * reply. The previous compatible prefix still anchors the next estimate. */
    *c = e->calibration;
    if (!usage.known || !usage.input || usage.input > FLASH_WINDOW || usage.output > FLASH_WINDOW - usage.input)
        return;
    /* Record exactly which bytes the last usage covers, including the
     * comma before the new assistant. The tool batch has not run yet. */
    if (!yyjson_mut_val_write_opts(assistant, 0, &e->writer.allocator, &size, NULL) || size > MU_CHAT_WIRE_CAP)
        return;
    /* The usage baseline conservatively includes one previous snapshot,
     * but every new snapshot is estimated in full. */
    c->prefix_bytes = e->measurement.request_bytes - e->transient_bytes + size + 1;
    c->tokens = usage.input + usage.output;
    c->tools = tools;
    if (usage.input > e->estimate && usage.input - e->estimate > c->underestimate)
        c->underestimate = usage.input - e->estimate;
}
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    chat_t *s = state;
    yyjson_val *usage;
    history_t *next = s->history + (1u - s->projection.current);
    encoding_t e = {0};
    mu_json_t response = {0};
    size_t reserve;
    size_t size = 0; long status = 0; mu_http_result_t io;
    chat_error_t error = CHAT_CANCELLED;
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) goto done;
    error = encode(s, input, tools, tool_count, request->id, &e);
    if (error != CHAT_OK) goto done;
    reserve = s->native ? e.measurement.request_bytes + MU_CHAT_WIRE_CAP : MU_CHAT_JSON_CAP;
    error = CHAT_HISTORY;
    if (!reserve_history(next, reserve)) goto done;
    if (s->native && cancel->requested && cancel->requested(cancel->context)) { error = CHAT_CANCELLED; goto done; }
    io = s->config->post(s->config->transport, e.body, cancel, s->wire, sizeof(s->wire), &size, &status);
    switch (io) {
    case MU_HTTP_OK: break;
    case MU_HTTP_TIMEOUT: error = CHAT_TIMEOUT; goto done;
    case MU_HTTP_CANCELLED: error = CHAT_CANCELLED; goto done;
    case MU_HTTP_CAPACITY: error = CHAT_WIRE; goto done;
    case MU_HTTP_BUDGET: error = CHAT_BUDGET; goto done;
    case MU_HTTP_INCOMPLETE: error = CHAT_INCOMPLETE; goto done;
    case MU_HTTP_UNSENT: error = CHAT_UNSENT; goto done;
    default: error = CHAT_TRANSPORT; goto done;
    }
    if (size > sizeof(s->wire)) { error = CHAT_WIRE; goto done; }
    if (status < 200 || status > 599) { error = CHAT_TRANSPORT; goto done; }
    if (status != 200) { error = CHAT_HTTP; goto done; }
    error = CHAT_PROTOCOL;
    if (!mu_json_read(&response, s->wire, size, sizeof(s->wire))) goto done;
    error = parse_output(s, &e.writer, e.messages, yyjson_doc_get_root(response.doc), out);
    if (error != CHAT_OK) goto done;
    error = CHAT_HISTORY;
    if (!mu_json_write(&e.writer, e.messages, next->text, reserve + 1)) goto done;
    usage = yyjson_obj_get(yyjson_doc_get_root(response.doc), "usage");
    out->usage = mu_usage_checked(mu_usage_pair(usage, "prompt_tokens", "completion_tokens"), yyjson_obj_get(usage, "total_tokens"));
    if (s->native) save_usage(next, &e, tool_count, out->usage);
    error = CHAT_INPUT;
    if (!mu_projection_stage(&s->projection, input, out)) goto done;
    error = CHAT_OK;
done:
    mu_json_close(&response);
    close_encoding(&e);
    if (error != CHAT_OK) {
        /* A late history failure must also withdraw every parsed action. */
        const char *message_value = errors[error].message;
        out->usage = (mu_token_usage_t){0};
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
    chat_t *s = state;
    mu_projection_close(&s->projection);
    free(s->history[0].text);
    free(s->history[1].text);
    free(state); return 0;
}
mu_model_adapter_t mu_chat_model(mu_chat_config_t *configuration)
{
    mu_model_adapter_t a = { configuration, MU_CHAT_ACTIONS, MU_CHAT_OUTPUT_CAP, open_model, prepare, commit, discard, close_model };
    return a;
}
static int open_native(void *configuration, void **state)
{
    const mu_chat_config_t *config = configuration;
    *state = NULL;
    if (!config || !config->model || strcmp(config->model, "deepseek-flash") ||
        config->max_tokens >= FLASH_WINDOW || open_model(configuration, state)) return 1;
    ((chat_t *)*state)->native = 1;
    return 0;
}
mu_model_adapter_t mu_chat_native(mu_chat_config_t *configuration)
{
    mu_model_adapter_t a = mu_chat_model(configuration);
    a.open = open_native;
    return a;
}

mu_model_measure_fn mu_chat_measurement(const mu_model_adapter_t *model)
{
    return model && (model->open == open_model || model->open == open_native) &&
        model->prepare == prepare ? measure : NULL;
}
