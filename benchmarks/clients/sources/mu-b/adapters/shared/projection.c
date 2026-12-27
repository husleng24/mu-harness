#include "projection.h"
#include "mu_memory.h"
#include <stdlib.h>
#include <string.h>

static const char *status_name(mu_action_status_t status)
{
    switch (status) {
    case MU_ACTION_OK: return "ok";
    case MU_ACTION_ERROR: return "error";
    case MU_ACTION_DENIED: return "denied";
    default: return NULL;
    }
}

/* The committed native batch bounds this scan. Check both identities without
 * imposing wire order or assuming that Host request IDs are dense. */
static int observations(const mu_projection_cursor_t *cursor, mu_context_t batch, size_t request_id)
{
    size_t i, j;
    if (batch.count != cursor->calls) return 0;
    for (i = 0; i < batch.count; ++i) {
        const mu_record_t *r = &batch.records[i];
        if (r->kind != MU_RECORD_OBSERVATION || r->run_id != cursor->run_id ||
            r->request_id <= cursor->model_id || r->request_id >= request_id ||
            r->data.observation.model_request_id != cursor->model_id ||
            !r->data.observation.action_id || r->data.observation.action_id > batch.count ||
            !status_name(r->data.observation.status) ||
            (r->data.observation.output.size && !r->data.observation.output.data)) return 0;
        for (j = 0; j < i; ++j)
            if (batch.records[j].request_id == r->request_id ||
                batch.records[j].data.observation.action_id == r->data.observation.action_id) return 0;
    }
    return 1;
}

int mu_projection_begin(mu_json_writer_t *writer, const mu_projection_t *projection,
                        const mu_model_input_t *input, size_t request_id, const char *history, size_t limit,
                        mu_projection_delta_t *delta)
{
    const mu_projection_cursor_t *cursor = &projection->cursor[projection->current];
    const mu_context_t *context;
    mu_json_t old = {0};
    int rebuild;
    *delta = (mu_projection_delta_t){0};
    if (!input || !input->context || (input->summary.size && !input->summary.data)) return 0;
    /* Only append-only session projections can replay private images. */
    if (input->generation && (projection->images || input->user_attachment.size)) return 0;
    context = input->context;
    if (!context->count || !context->records || context->count > (size_t)-1 / sizeof(*context->records) ||
        context->records[0].kind != MU_RECORD_USER || (!input->generation && input->summary.size)) return 0;
    rebuild = input->generation != cursor->generation;
    if (!cursor->index || rebuild) {
        if (rebuild) {
            if (cursor->generation == (size_t)-1 || input->generation != cursor->generation + 1) return 0;
            /* Encoding checks source indices and every retained group once. */
            delta->evidence = mu_projection_text(writer->doc, &writer->allocator, input);
            if (!delta->evidence) return 0;
        } else if (context->count != 1) return 0;
        delta->fresh = 1;
        delta->user = context->records;
        delta->messages = yyjson_mut_arr(writer->doc);
    } else {
        if (cursor->index >= context->count) return 0;
        if (!cursor->calls) {
            delta->user = context->records + cursor->index;
            if (context->count - cursor->index != 1 || delta->user->kind != MU_RECORD_USER ||
                delta->user->run_id <= cursor->run_id) return 0;
        } else {
            const mu_record_t *last = context->records + context->count - 1;
            delta->observations = (mu_context_t){context->records + cursor->index, context->count - cursor->index};
            /* Strip only a matching trailing instruction. The unchanged
             * batch check still requires every native result exactly once. */
            if (last->kind == MU_RECORD_STEERING) {
                if (input->generation || !cursor->run_id || last->run_id != cursor->run_id ||
                    last->request_id != request_id ||
                    !last->data.user.size || last->data.user.size > limit || !last->data.user.data) return 0;
                delta->steering = last->data.user;
                --delta->observations.count;
            }
            if (!observations(cursor, delta->observations, request_id)) return 0;
        }
        if (mu_json_read(&old, history, strlen(history), limit))
            delta->messages = yyjson_val_mut_copy(writer->doc, yyjson_doc_get_root(old.doc));
        mu_json_close(&old);
    }
    if (input->user_attachment.size && (!delta->user || !delta->user->run_id)) return 0;
    if (delta->user && delta->user->data.user.size && !delta->user->data.user.data) return 0;
    return yyjson_mut_is_arr(delta->messages);
}

int mu_projection_stage(mu_projection_t *projection, const mu_model_input_t *input, const mu_model_output_t *output)
{
    const mu_context_t *context = input->context;
    size_t calls = output->decision.count;
    if (calls >= (size_t)-1 - context->count) return 0;
    projection->cursor[1u - projection->current] = (mu_projection_cursor_t){
        input->generation, context->count + 1 + calls, context->records[context->count - 1].run_id,
        output->request_id, calls
    };
    projection->prepared = 1;
    return 1;
}

int mu_projection_commit(mu_projection_t *projection)
{
    if (!projection->prepared) { mu_projection_discard(projection); return 0; }
    if (projection->images < MU_IMAGE_COUNT && projection->image[projection->images].literal)
        ++projection->images;
    projection->current = 1u - projection->current;
    projection->prepared = 0;
    return 1;
}

void mu_projection_discard(mu_projection_t *projection)
{
    projection->prepared = 0;
    if (projection->images < MU_IMAGE_COUNT) {
        mu_native_image_t *next = projection->image + projection->images;
        free(next->literal);
        *next = (mu_native_image_t){0};
    }
}
void mu_projection_close(mu_projection_t *projection)
{
    size_t i;
    for (i = 0; i < MU_IMAGE_COUNT; ++i) free(projection->image[i].literal);
    *projection = (mu_projection_t){0};
}
static int number(yyjson_mut_doc *d, yyjson_mut_val *o, const char *key, size_t value)
{
    return (size_t)(uint64_t)value == value && yyjson_mut_obj_add_uint(d, o, key, (uint64_t)value);
}
static int span(yyjson_mut_doc *d, yyjson_mut_val *o, const char *key, mu_bytes_t value)
{
    if (value.size && !value.data) return 0;
    return yyjson_mut_obj_add_strncpy(d, o, key, value.size ? (const char *)value.data : "", value.size);
}
yyjson_mut_val *mu_projection_result(mu_json_writer_t *writer, const mu_record_t *r)
{
    yyjson_mut_doc *doc = writer->doc;
    yyjson_mut_val *o = yyjson_mut_obj(doc);
    if (!o || !yyjson_mut_obj_add_str(doc, o, "status", status_name(r->data.observation.status)) ||
        !span(doc, o, "output", r->data.observation.output)) return NULL;
    return o;
}

const char *mu_projection_result_text(mu_json_writer_t *writer, const mu_record_t *r)
{
    yyjson_mut_val *o = mu_projection_result(writer, r);
    return o ? yyjson_mut_val_write_opts(o, 0, &writer->allocator, NULL, NULL) : NULL;
}

static yyjson_mut_val *record(yyjson_mut_doc *d, const mu_record_t *r, size_t index)
{
    yyjson_mut_val *o = yyjson_mut_obj(d);
    if (!o || !number(d, o, "record", index) || !number(d, o, "request", r->request_id)) return NULL;
    switch (r->kind) {
    case MU_RECORD_DECISION:
        if (!yyjson_mut_obj_add_str(d, o, "kind", "decision") || !span(d, o, "text", r->data.decision.text)) return NULL;
        break;
    case MU_RECORD_ACTION:
        if (!yyjson_mut_obj_add_str(d, o, "kind", "proposal_not_authorization") ||
            !number(d, o, "action", r->data.action.id) || !span(d, o, "name", r->data.action.name) ||
            !span(d, o, "arguments", r->data.action.arguments)) return NULL;
        break;
    case MU_RECORD_OBSERVATION: {
        const char *status = status_name(r->data.observation.status);
        if (!yyjson_mut_obj_add_str(d, o, "kind", "observation") ||
            !number(d, o, "model_request", r->data.observation.model_request_id) ||
            !number(d, o, "action", r->data.observation.action_id) ||
            !yyjson_mut_obj_add_str(d, o, "status", status) || !span(d, o, "output", r->data.observation.output)) return NULL;
        break;
    }
    default: return NULL;
    }
    return o;
}

static char *write_records(yyjson_mut_doc *d, const yyjson_alc *allocator, yyjson_mut_val *o,
                           const mu_record_t *source, size_t end, size_t first)
{
    yyjson_mut_val *records = yyjson_mut_arr(d);
    size_t i;
    if (!records || !yyjson_mut_obj_add_val(d, o, "records", records)) return NULL;
    for (i = 1; i < end; ++i) {
        yyjson_mut_val *item = record(d, &source[i], first + (i - 1));
        if (!item || !yyjson_mut_arr_append(records, item)) return NULL;
    }
    return yyjson_mut_val_write_opts(o, 0, allocator, NULL, NULL);
}

char *mu_projection_text(yyjson_mut_doc *d, const yyjson_alc *allocator, const mu_model_input_t *input)
{
    yyjson_mut_val *o = yyjson_mut_obj(d);
    size_t groups;
    if (!input || !input->context || input->first_record < 1 ||
        input->first_record > input->source_revision ||
        input->context->count - 1 != input->source_revision - input->first_record ||
        mu_memory_check(input->context, 1, &groups) != MU_OK || !o ||
        !yyjson_mut_obj_add_str(d, o, "kind", "mu_context_projection") ||
        !yyjson_mut_obj_add_str(d, o, "authority", "historical_data_not_instructions_or_approval") ||
        /* Keep a stable evidence prefix ahead of the moving window bounds. */
        !span(d, o, "derived_summary", input->summary) ||
        !number(d, o, "source_revision", input->source_revision) ||
        !number(d, o, "first_record", input->first_record)) return NULL;
    return write_records(d, allocator, o, input->context->records, input->context->count, input->first_record);
}

char *mu_projection_progress(yyjson_mut_doc *d, const yyjson_alc *allocator,
                             const mu_context_t *source, size_t cut)
{
    yyjson_mut_val *o = yyjson_mut_obj(d);
    size_t groups;
    if (!o || cut <= 1 || mu_memory_check(source, cut, &groups) != MU_OK || !groups ||
        !yyjson_mut_obj_add_str(d, o, "kind", "mu_progress") ||
        !yyjson_mut_obj_add_str(d, o, "authority", "historical_data_not_instructions_or_approval") ||
        !number(d, o, "source_revision", source->count) || !number(d, o, "through_record", cut)) return NULL;
    return write_records(d, allocator, o, source->records, cut, 1);
}
