#include "mu.h"

#include <string.h>

/* The arena contains representations, never live typed objects. Every load first
 * proves the corresponding byte range, then copies into an ordinary local object.
 * A rejected feed changes only locals. A fitting action batch is fully preflighted
 * before any copy, so committing it cannot expose a partially accepted batch.
 */
typedef enum {
    PHASE_IDLE, PHASE_MODEL_READY, PHASE_MODEL_WAIT,
    PHASE_ACTION_READY, PHASE_ACTION_WAIT, PHASE_FINISH, PHASE_ENDED
} phase_t;

typedef struct {
    mu_config_t config;
    phase_t phase;
    mu_finish_reason_t finish;
    size_t issued;
    size_t current_id;
    size_t model_id;
    size_t count;
    size_t index;
    size_t bytes_used;
} header_t;

typedef struct {
    size_t id;
    size_t name_offset;
    size_t name_size;
    size_t arguments_offset;
    size_t arguments_size;
} stored_action_t;

static int add_size(size_t a, size_t b, size_t *sum)
{
    if (b > (size_t)-1 - a) return 0;
    *sum = a + b;
    return 1;
}

static int span_valid(mu_bytes_t span)
{
    return span.size == 0 || span.data != NULL;
}

mu_result_t mu_storage_size(const mu_config_t *config, size_t *required_size)
{
    size_t size;
    if (config == NULL || required_size == NULL) return MU_INVALID_ARGUMENT;
    if (config->max_actions > ((size_t)-1 - sizeof(header_t)) / sizeof(stored_action_t))
        return MU_SIZE_OVERFLOW;
    size = sizeof(header_t) + config->max_actions * sizeof(stored_action_t);
    if (!add_size(size, config->action_bytes, &size)) return MU_SIZE_OVERFLOW;
    *required_size = size;
    return MU_OK;
}

static mu_result_t load_header(const void *storage, size_t size, header_t *header)
{
    size_t required;
    mu_result_t rc;
    if (storage == NULL) return MU_INVALID_ARGUMENT;
    /* The configuration lives inside the arena: prove the fixed header range
     * before reading it, then derive/prove the remaining layout from that copy.
     */
    if (size < sizeof(*header)) return MU_STORAGE_TOO_SMALL;
    memcpy(header, storage, sizeof(*header));
    rc = mu_storage_size(&header->config, &required);
    if (rc != MU_OK) return rc;
    if (size < required) return MU_STORAGE_TOO_SMALL;
    if (header->count > header->config.max_actions ||
        header->index > header->count ||
        header->bytes_used > header->config.action_bytes ||
        header->issued > header->config.max_steps)
        return MU_INVALID_ARGUMENT;
    return MU_OK;
}

mu_result_t mu_init(void *storage, size_t storage_size, const mu_config_t *config)
{
    header_t header;
    size_t required;
    mu_result_t rc;
    if (storage == NULL) return MU_INVALID_ARGUMENT;
    rc = mu_storage_size(config, &required);
    if (rc != MU_OK) return rc;
    if (storage_size < required) return MU_STORAGE_TOO_SMALL;
    memset(&header, 0, sizeof(header));
    header.config = *config;
    header.phase = PHASE_IDLE;
    memcpy(storage, &header, sizeof(header));
    return MU_OK;
}

static void finish(header_t *header, mu_finish_reason_t reason)
{
    header->phase = PHASE_FINISH;
    header->finish = reason;
}

/* Only this scheduling point interprets the step budget. IDs are charged when a
 * pending request is retrieved, so cancelling an unclaimed request spends no step.
 * The next increment cannot overflow: issued < max_steps <= SIZE_MAX here.
 */
static void schedule(header_t *header, phase_t phase)
{
    if (header->issued == header->config.max_steps)
        finish(header, MU_BUDGET_EXHAUSTED);
    else
        header->phase = phase;
}

static mu_result_t accept_actions(unsigned char *storage, header_t *header,
                                  const mu_decision_t *decision)
{
    size_t i, j, used = 0;
    size_t payload = sizeof(*header) + header->config.max_actions * sizeof(stored_action_t);
    stored_action_t saved;
    if (decision->count == 0) return MU_INVALID_ARGUMENT;
    if (decision->count > header->config.max_actions) {
        finish(header, MU_CAPACITY_EXHAUSTED);
        return MU_OK;
    }
    if (decision->actions == NULL) return MU_INVALID_ARGUMENT;
    for (i = 0; i < decision->count; ++i) {
        const mu_action_t *action = &decision->actions[i];
        if (action->id == 0 || action->name.size == 0 ||
            !span_valid(action->name) || !span_valid(action->arguments))
            return MU_INVALID_ARGUMENT;
        for (j = 0; j < i; ++j)
            if (decision->actions[j].id == action->id) return MU_INVALID_ARGUMENT;
        if (!add_size(used, action->name.size, &used) ||
            !add_size(used, action->arguments.size, &used)) return MU_SIZE_OVERFLOW;
    }
    if (used > header->config.action_bytes) {
        finish(header, MU_CAPACITY_EXHAUSTED);
        return MU_OK;
    }
    schedule(header, PHASE_ACTION_READY);
    if (header->phase == PHASE_FINISH) return MU_OK;
    /* All rejections precede this first arena write. The remaining copies cannot
     * fail for valid input buffers; mu_feed publishes the controlling header last.
     */
    used = 0;
    for (i = 0; i < decision->count; ++i) {
        const mu_action_t *action = &decision->actions[i];
        memset(&saved, 0, sizeof(saved));
        saved.id = action->id;
        saved.name_offset = used;
        saved.name_size = action->name.size;
        memcpy(storage + payload + used, action->name.data, action->name.size);
        used += action->name.size;
        saved.arguments_offset = used;
        saved.arguments_size = action->arguments.size;
        if (action->arguments.size != 0)
            memcpy(storage + payload + used, action->arguments.data, action->arguments.size);
        used += action->arguments.size;
        memcpy(storage + sizeof(*header) + i * sizeof(saved), &saved, sizeof(saved));
    }
    header->model_id = header->current_id;
    header->count = decision->count;
    header->index = 0;
    header->bytes_used = used;
    return MU_OK;
}

mu_result_t mu_feed(void *storage, size_t storage_size, const mu_event_t *event)
{
    header_t header;
    mu_result_t rc;
    if (event == NULL) return MU_INVALID_ARGUMENT;
    rc = load_header(storage, storage_size, &header);
    if (rc != MU_OK) return rc;
    /* Decide-before-delivery is enforced before dispatch: even CANCEL must not
     * replace an outcome just because Host has not retrieved its notification.
     */
    if (header.phase == PHASE_FINISH || header.phase == PHASE_ENDED)
        return MU_INVALID_STATE;
    switch (event->kind) {
    case MU_USER_INPUT:
        if (header.phase != PHASE_IDLE) return MU_INVALID_STATE;
        if (event->request_id != 0) return MU_INVALID_ARGUMENT;
        schedule(&header, PHASE_MODEL_READY);
        break;
    case MU_CANCEL:
        if (header.phase == PHASE_IDLE) return MU_INVALID_STATE;
        if (event->request_id != 0) return MU_INVALID_ARGUMENT;
        finish(&header, MU_CANCELLED);
        break;
    case MU_MODEL_RESULT:
        if (header.phase != PHASE_MODEL_WAIT) return MU_INVALID_STATE;
        if (event->request_id != header.current_id) return MU_REQUEST_MISMATCH;
        if (event->data.decision.kind == MU_DECISION_ACTIONS) {
            rc = accept_actions(storage, &header, &event->data.decision);
            if (rc != MU_OK) return rc;
        } else {
            if (event->data.decision.count != 0 || event->data.decision.actions != NULL)
                return MU_INVALID_ARGUMENT;
            switch (event->data.decision.kind) {
            case MU_DECISION_COMPLETE: finish(&header, MU_COMPLETED); break;
            case MU_DECISION_REFUSE: finish(&header, MU_REFUSED); break;
            case MU_DECISION_FAILURE: finish(&header, MU_MODEL_FAILURE); break;
            default: return MU_INVALID_ARGUMENT;
            }
        }
        break;
    case MU_ACTION_RESULT:
        if (header.phase != PHASE_ACTION_WAIT) return MU_INVALID_STATE;
        if (event->request_id != header.current_id) return MU_REQUEST_MISMATCH;
        if (event->data.action_status != MU_ACTION_OK &&
            event->data.action_status != MU_ACTION_ERROR &&
            event->data.action_status != MU_ACTION_DENIED) return MU_INVALID_ARGUMENT;
        ++header.index;
        schedule(&header, header.index < header.count ? PHASE_ACTION_READY : PHASE_MODEL_READY);
        break;
    default:
        return MU_INVALID_ARGUMENT;
    }
    memcpy(storage, &header, sizeof(header));
    return MU_OK;
}

static int in_range(size_t offset, size_t size, size_t limit)
{
    return offset <= limit && size <= limit - offset;
}

static mu_result_t read_action(const unsigned char *storage, const header_t *header,
                               mu_action_t *action)
{
    stored_action_t saved;
    size_t payload = sizeof(*header) + header->config.max_actions * sizeof(saved);
    if (header->index >= header->count) return MU_INVALID_STATE;
    memcpy(&saved, storage + sizeof(*header) + header->index * sizeof(saved), sizeof(saved));
    if (!in_range(saved.name_offset, saved.name_size, header->bytes_used) ||
        !in_range(saved.arguments_offset, saved.arguments_size, header->bytes_used))
        return MU_INVALID_ARGUMENT;
    action->id = saved.id;
    action->name.data = storage + payload + saved.name_offset;
    action->name.size = saved.name_size;
    action->arguments.data = storage + payload + saved.arguments_offset;
    action->arguments.size = saved.arguments_size;
    return MU_OK;
}

mu_result_t mu_next(void *storage, size_t storage_size, mu_request_t *request)
{
    header_t header;
    mu_request_t next = {0};
    mu_result_t rc;
    if (request == NULL) return MU_INVALID_ARGUMENT;
    rc = load_header(storage, storage_size, &header);
    if (rc != MU_OK) return rc;
    switch (header.phase) {
    case PHASE_IDLE:
    case PHASE_MODEL_WAIT:
    case PHASE_ACTION_WAIT:
        return MU_NO_REQUEST;
    case PHASE_MODEL_READY:
        next.kind = MU_MODEL_REQUEST;
        header.phase = PHASE_MODEL_WAIT;
        break;
    case PHASE_ACTION_READY:
        next.kind = MU_ACTION_REQUEST;
        next.data.action.model_request_id = header.model_id;
        rc = read_action(storage, &header, &next.data.action.action);
        if (rc != MU_OK) return rc;
        header.phase = PHASE_ACTION_WAIT;
        break;
    case PHASE_FINISH:
        next.kind = MU_FINISH;
        next.data.finish = header.finish;
        header.phase = PHASE_ENDED;
        break;
    default:
        return MU_INVALID_STATE;
    }
    if (next.kind != MU_FINISH) {
        ++header.issued;
        header.current_id = header.issued;
        next.id = header.current_id;
    }
    memcpy(storage, &header, sizeof(header));
    *request = next;
    return MU_OK;
}

mu_result_t mu_get_status(const void *storage, size_t storage_size, mu_status_t *status)
{
    header_t header;
    mu_status_t value;
    mu_result_t rc;
    if (status == NULL) return MU_INVALID_ARGUMENT;
    rc = load_header(storage, storage_size, &header);
    if (rc != MU_OK) return rc;
    switch (header.phase) {
    case PHASE_IDLE:
    case PHASE_MODEL_WAIT:
    case PHASE_ACTION_WAIT:
        value = MU_WAITING;
        break;
    case PHASE_MODEL_READY:
    case PHASE_ACTION_READY:
    case PHASE_FINISH:
        value = MU_READY;
        break;
    case PHASE_ENDED:
        value = (header.finish == MU_COMPLETED || header.finish == MU_REFUSED ||
                 header.finish == MU_CANCELLED) ? MU_DONE : MU_ERROR;
        break;
    default:
        return MU_INVALID_STATE;
    }
    *status = value;
    return MU_OK;
}
