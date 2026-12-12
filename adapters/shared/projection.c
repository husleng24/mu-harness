#include "projection.h"
#include "mu_memory.h"

int mu_projection_transition(const mu_model_input_t *input, size_t generation)
{
    const mu_context_t *context;
    size_t groups;
    if (!input || !input->context || (input->summary.size && !input->summary.data)) return -1;
    context = input->context;
    if (!context->count || !context->records || context->count > (size_t)-1 / sizeof(*context->records) ||
        context->records[0].kind != MU_RECORD_USER) return -1;
    if (input->generation == generation) return generation || !input->summary.size ? 0 : -1;
    if (generation == (size_t)-1 || input->generation != generation + 1 || input->first_record < 1 ||
        input->first_record > input->source_revision ||
        context->count - 1 != input->source_revision - input->first_record ||
        mu_memory_check(context, 1, &groups) != MU_OK) return -1;
    return 1;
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
        const char *status = r->data.observation.status == MU_ACTION_OK ? "ok" :
            r->data.observation.status == MU_ACTION_ERROR ? "error" : "denied";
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
        !number(d, o, "source_revision", input->source_revision) ||
        !number(d, o, "first_record", input->first_record) ||
        !span(d, o, "derived_summary", input->summary)) return NULL;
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
