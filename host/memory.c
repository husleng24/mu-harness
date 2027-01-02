#include "mu_memory.h"

static int span_valid(mu_bytes_t s) { return !s.size || s.data != NULL; }

/* Sources come from the serial Host, not from model-authored transcripts. Check
 * the entire source before using a cut; a matching numeric index alone is not
 * proof that an interaction is closed or that its results belong to its calls.
 */
static size_t group_end(const mu_context_t *source, size_t start, size_t *last_id)
{
    const mu_record_t *r = source->records;
    size_t end = start + 1, i, j, count, largest = 0;
    if (r[start].run_id != r[0].run_id || r[start].kind != MU_RECORD_DECISION ||
        r[start].data.decision.kind != MU_DECISION_ACTIONS ||
        r[start].request_id <= *last_id || !span_valid(r[start].data.decision.text)) return 0;
    *last_id = r[start].request_id;
    while (end < source->count && r[end].kind == MU_RECORD_ACTION) {
        if (r[end].run_id != r[0].run_id || r[end].request_id != *last_id || !r[end].data.action.id ||
            !r[end].data.action.name.size || !span_valid(r[end].data.action.name) ||
            !span_valid(r[end].data.action.arguments)) return 0;
        /* Increasing IDs cannot collide with an earlier action. Unordered
         * IDs remain valid and still require an exact membership check. */
        if (r[end].data.action.id > largest) largest = r[end].data.action.id;
        else {
            for (j = start + 1; j < end; ++j)
                if (r[j].data.action.id == r[end].data.action.id) return 0;
        }
        ++end;
    }
    count = end - start - 1;
    if (!count || count > source->count - end) return 0;
    for (i = 0; i < count; ++i) {
        const mu_record_t *o = &r[end + i];
        if (o->run_id != r[0].run_id || o->kind != MU_RECORD_OBSERVATION || o->request_id <= *last_id ||
            o->data.observation.model_request_id != r[start].request_id ||
            o->data.observation.action_id != r[start + 1 + i].data.action.id ||
            (o->data.observation.status != MU_ACTION_OK && o->data.observation.status != MU_ACTION_ERROR &&
             o->data.observation.status != MU_ACTION_DENIED) || !span_valid(o->data.observation.output)) return 0;
        *last_id = o->request_id;
    }
    return end + count;
}

mu_result_t mu_memory_check(const mu_context_t *source, size_t first_record, size_t *groups)
{
    size_t i = 1, last_id = 0, count = 0;
    int found;
    if (!source || !groups || !source->count || !source->records || first_record < 1 || first_record > source->count)
        return MU_INVALID_ARGUMENT;
    if (source->count > (size_t)-1 / sizeof(*source->records)) return MU_SIZE_OVERFLOW;
    if (source->records[0].kind != MU_RECORD_USER || source->records[0].request_id ||
        !span_valid(source->records[0].data.user)) return MU_INVALID_ARGUMENT;
    found = first_record == source->count;
    while (i < source->count) {
        size_t next;
        if (i == first_record) found = 1;
        next = group_end(source, i, &last_id);
        if (!next) return MU_INVALID_ARGUMENT;
        if (i >= first_record) ++count;
        i = next;
    }
    if (!found) return MU_INVALID_ARGUMENT;
    *groups = count;
    return MU_OK;
}

int mu_memory_options_valid(const mu_memory_options_t *options)
{
    if (!options) return 0;
    switch (options->mode) {
    case MU_MEMORY_KEEP: return 1;
    case MU_MEMORY_NATIVE: return !options->keep_groups && !options->trigger_groups;
    case MU_MEMORY_CAPACITY:
    case MU_MEMORY_DECISION: return options->keep_groups && !options->trigger_groups;
    case MU_MEMORY_CHECKPOINT:
    case MU_MEMORY_ADAPTIVE: return options->keep_groups && options->trigger_groups > options->keep_groups;
    case MU_MEMORY_WINDOW:
    case MU_MEMORY_SUMMARY: return options->trigger_groups > options->keep_groups;
    default: return 0;
    }
}

static mu_result_t plan(void *configuration, const mu_context_t *source, size_t first_record,
                        mu_model_capacity_t capacity, mu_memory_plan_t *out)
{
    const mu_memory_options_t *options = configuration;
    mu_memory_plan_t next = { MU_MEMORY_KEEP, first_record };
    size_t current;
    int rebuild;
    mu_result_t rc;
    if (!out || !mu_memory_options_valid(options)) return MU_INVALID_ARGUMENT;
    rc = mu_memory_check(source, first_record, &current);
    if (rc != MU_OK) return rc;
    if (options->mode == MU_MEMORY_NATIVE) {
        if (capacity != MU_MODEL_FITS && capacity != MU_MODEL_EXCEEDS && capacity != MU_MODEL_WINDOW)
            return MU_INVALID_ARGUMENT;
        *out = (mu_memory_plan_t){MU_MEMORY_NATIVE, first_record};
        return MU_OK;
    }
    if (options->mode == MU_MEMORY_CAPACITY) {
        if (capacity != MU_MODEL_FITS && capacity != MU_MODEL_EXCEEDS) return MU_INVALID_ARGUMENT;
        /* With no forward cut, leave rejection to the actual request encoder. */
        rebuild = capacity == MU_MODEL_EXCEEDS && current > options->keep_groups;
    } else {
        size_t trigger = options->mode == MU_MEMORY_DECISION ? options->keep_groups : options->trigger_groups;
        rebuild = options->mode != MU_MEMORY_KEEP && current > trigger;
    }
    if (rebuild) {
        /* The entire source is already validated. Each group has exactly one
         * leading decision, and keep_groups < current, so this walk cannot
         * cross first_record. Keeping zero groups selects the empty suffix. */
        size_t cut = source->count, keep = options->keep_groups;
        while (keep) {
            --cut;
            if (source->records[cut].kind == MU_RECORD_DECISION) --keep;
        }
        next.mode = options->mode == MU_MEMORY_CAPACITY ? MU_MEMORY_CHECKPOINT : options->mode;
        next.first_record = cut;
    }
    *out = next;
    return MU_OK;
}

mu_memory_policy_t mu_memory_policy(mu_memory_options_t *options)
{
    mu_memory_policy_t policy = { options, plan, NULL };
    return policy;
}
