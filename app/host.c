#include "mu_host.h"
#include "mu_memory.h"

#include <string.h>

/* Committed counts are the publication boundary. Preparation writes only unused
 * slots/bytes. The kernel accepts first, the model commits its private preparation,
 * and only then are the host counts advanced. A failure leaves diagnostic views
 * into caller storage, not a history that can accidentally be resumed.
 */
typedef struct {
    const mu_host_storage_t *storage;
    size_t records;
    size_t bytes;
    size_t staged_records;
    size_t staged_bytes;
    size_t run_id;
} history_t;

/* Only the model boundary can escape the driver. Requests and ownership survive
 * there, but no callback preparation or tool-input borrow remains outstanding.
 * Public byte storage is accessed by memcpy, never by an aligned struct cast.
 */
typedef struct {
    const mu_host_config_t *config;
    const mu_model_adapter_t *model;
    const mu_tool_adapter_t *tools;
    history_t history;
    mu_host_session_t *session;
    mu_host_result_t result;
    mu_request_t request;
    void *model_state;
    void *tool_state;
    int pending_model;
    mu_host_context_t active_context;
    mu_host_context_t candidate_context;
    int has_candidate;
    int busy;
    int stopped;
} host_state_t;

static int span_valid(mu_bytes_t span)
{
    return span.size == 0 || span.data != NULL;
}

static int add_span(size_t *size, mu_bytes_t span)
{
    if (!span_valid(span) || span.size > (size_t)-1 - *size) return 0;
    *size += span.size;
    return 1;
}

static int reserve(const history_t *history, size_t records, size_t bytes)
{
    return records <= history->storage->record_capacity - history->records &&
           bytes <= history->storage->byte_capacity - history->bytes;
}

static mu_bytes_t copy_span(history_t *history, mu_bytes_t span)
{
    mu_bytes_t copy = { NULL, 0 };
    if (span.size != 0) {
        unsigned char *target = history->storage->bytes + history->bytes + history->staged_bytes;
        memcpy(target, span.data, span.size);
        copy.data = target;
        copy.size = span.size;
        history->staged_bytes += span.size;
    }
    return copy;
}

static mu_record_t *new_record(history_t *history, mu_record_kind_t kind, size_t id)
{
    mu_record_t *record = &history->storage->records[history->records + history->staged_records++];
    *record = (mu_record_t){0};
    record->kind = kind;
    record->request_id = id;
    record->run_id = history->run_id;
    return record;
}

static mu_context_t pending(const history_t *history)
{
    mu_context_t view = { NULL, 0 };
    if (history->staged_records != 0) {
        view.records = history->storage->records + history->records;
        view.count = history->staged_records;
    }
    return view;
}

static void fail(mu_host_result_t *result, mu_host_error_t error, mu_result_t kernel_error)
{
    result->kind = MU_HOST_FAILURE;
    if (result->error == MU_HOST_NO_ERROR) {
        result->error = error;
        result->kernel_error = kernel_error;
    }
}

static int stage_model(history_t *history, const mu_model_adapter_t *adapter,
                       const mu_model_output_t *output)
{
    size_t i, bytes = 0;
    size_t count = output->decision.kind == MU_DECISION_ACTIONS ? output->decision.count : 0;
    mu_record_t *record;
    if (count > adapter->max_actions || (count != 0 && output->decision.actions == NULL) ||
        !add_span(&bytes, output->text)) return 0;
    for (i = 0; i < count; ++i) {
        if (!add_span(&bytes, output->decision.actions[i].name) ||
            !add_span(&bytes, output->decision.actions[i].arguments)) return 0;
    }
    if (bytes > adapter->max_bytes || !reserve(history, count + 1, bytes)) return 0;
    record = new_record(history, MU_RECORD_DECISION, output->request_id);
    record->data.decision.kind = output->decision.kind;
    record->data.decision.text = copy_span(history, output->text);
    record->data.decision.usage = output->usage;
    for (i = 0; i < count; ++i) {
        record = new_record(history, MU_RECORD_ACTION, output->request_id);
        record->data.action.id = output->decision.actions[i].id;
        record->data.action.name = copy_span(history, output->decision.actions[i].name);
        record->data.action.arguments = copy_span(history, output->decision.actions[i].arguments);
    }
    return 1;
}

static void stage_observation(history_t *history, const mu_request_t *request,
                               const mu_tool_output_t *output)
{
    mu_record_t *record = new_record(history, MU_RECORD_OBSERVATION, output->request_id);
    record->data.observation.model_request_id = request->data.action.model_request_id;
    record->data.observation.action_id = request->data.action.action.id;
    record->data.observation.status = output->status;
    record->data.observation.output = copy_span(history, output->output);
}

static int cancelled(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}

static mu_result_t cancel_kernel(const mu_host_storage_t *storage)
{
    mu_event_t event = {0};
    mu_result_t rc;
    event.kind = MU_CANCEL;
    rc = mu_feed(storage->kernel, storage->kernel_size, &event);
    /* A finish may already be pending. Its reason wins; a late cancellation is
     * an expected rejection, not a host failure and not a reason to overwrite it.
     */
    return rc == MU_INVALID_STATE ? MU_OK : rc;
}

static int registered(const mu_tool_adapter_t *tools, mu_bytes_t name)
{
    size_t i;
    for (i = 0; i < tools->tool_count; ++i)
        if (name.size == tools->tools[i].name.size &&
            memcmp(name.data, tools->tools[i].name.data, name.size) == 0) return 1;
    return 0;
}

static mu_result_t validate_inputs(const mu_host_config_t *config,
                                  const mu_model_adapter_t *model,
                                  const mu_tool_adapter_t *tools,
                                  const mu_host_storage_t *storage,
                                  mu_bytes_t task)
{
    size_t i;
    if (config == NULL || model == NULL || tools == NULL || storage == NULL)
        return MU_INVALID_ARGUMENT;
    if ((config->authorize != NULL && config->authorize_request != NULL) ||
        !span_valid(task) || storage->kernel == NULL ||
        (storage->record_capacity != 0 && storage->records == NULL) ||
        (storage->byte_capacity != 0 && storage->bytes == NULL) ||
        (config->journal && !config->journal->write) ||
        model->open == NULL || model->prepare == NULL || model->commit == NULL ||
        model->discard == NULL || model->close == NULL || tools->open == NULL ||
        tools->validate == NULL || tools->execute == NULL || tools->close == NULL ||
        (tools->tool_count != 0 && tools->tools == NULL)) return MU_INVALID_ARGUMENT;
    if (storage->record_capacity > (size_t)-1 / sizeof(mu_record_t) ||
        tools->tool_count > (size_t)-1 / sizeof(mu_tool_spec_t) ||
        model->max_actions == (size_t)-1 ||
        model->max_actions > (size_t)-1 / sizeof(mu_action_t)) return MU_SIZE_OVERFLOW;
    for (i = 0; i < tools->tool_count; ++i) {
        const mu_tool_spec_t *spec = &tools->tools[i];
        if (spec->name.size == 0 || !span_valid(spec->name) ||
            !span_valid(spec->description) || !span_valid(spec->parameters_schema))
            return MU_INVALID_ARGUMENT;
    }
    return MU_OK;
}

static void configure_run(host_state_t *host, const mu_host_config_t *config,
                          const mu_model_adapter_t *model, const mu_tool_adapter_t *tools,
                          const mu_host_storage_t *storage)
{
    *host = (host_state_t){0};
    host->config = config;
    host->model = model;
    host->tools = tools;
    host->history.storage = storage;
    host->result.kind = MU_HOST_FAILURE;
    host->result.stage = MU_HOST_STAGE_KERNEL;
    host->active_context.first_record = 1;
}

/* ATTEMPT can outlive a crash before the callback even starts. OBSERVED
 * preserves associated results without claiming acceptance. A failed durable
 * publication cannot roll back local acceptance or permit another dispatch. */
static int journal(const host_state_t *host, mu_host_result_t *out, mu_journal_phase_t phase,
                   const mu_request_t *request, size_t first, mu_context_t delta)
{
    const mu_host_journal_t *j = host->config->journal;
    mu_journal_entry_t entry;
    if (!j) return 1;
    entry = (mu_journal_entry_t){phase, j->stream, out->archived_records + first,
                                 out->context_generation, NULL, delta, 0, 0, {NULL, 0}};
    if (phase == MU_JOURNAL_PUBLISHED && delta.records[0].kind == MU_RECORD_DECISION)
        entry.summary = host->active_context.summary;
    if (phase == MU_JOURNAL_ATTEMPT) {
        int model = request->kind == MU_MODEL_REQUEST;
        entry.request = request;
        entry.max_records = model ? host->model->max_actions + 1 : 1;
        entry.max_bytes = model ? host->model->max_bytes : host->tools->max_output_bytes;
    }
    if (j->write(j->context, &entry) == 0) return 1;
    fail(out, MU_HOST_JOURNAL, MU_OK);
    return 0;
}

static int publish_delta(const host_state_t *host, history_t *h, mu_host_result_t *out)
{
    size_t first = h->records;
    mu_context_t delta = pending(h);
    const mu_host_config_t *config = host->config;
    h->records += h->staged_records;
    h->bytes += h->staged_bytes;
    h->staged_records = 0;
    h->staged_bytes = 0;
    out->pending = pending(h);
    /* Neither sink can undo acceptance. Attempt both before archival can move
     * the delta; retain the first failure and never schedule more work on it. */
    (void)journal(host, out, MU_JOURNAL_PUBLISHED, NULL, first, delta);
    if (config->observe && config->observe(config->observer_context, &delta) != 0 &&
        out->error == MU_HOST_NO_ERROR) {
        out->stage = MU_HOST_STAGE_OBSERVER;
        fail(out, MU_HOST_OBSERVER, MU_OK);
    }
    return out->error == MU_HOST_NO_ERROR;
}

/* Payloads were appended in record/field order. Moving left in the same order
 * cannot overwrite an unread span. The USER remains fixed at offset zero. */
static void move_span(history_t *h, mu_bytes_t *span)
{
    if (span->size) {
        unsigned char *p = h->storage->bytes + h->bytes;
        memmove(p, span->data, span->size);
        span->data = p;
        h->bytes += span->size;
    }
}

static void archive_prefix(history_t *h, mu_host_result_t *out, mu_host_context_t *active)
{
    mu_record_t *r = h->storage->records;
    size_t i, removed = active->first_record - 1;
    if (!removed) return;
    h->bytes = r[0].data.user.size;
    for (i = 1 + removed; i < h->records; ++i) {
        mu_record_t *dst = &r[i - removed];
        *dst = r[i];
        if (dst->kind == MU_RECORD_DECISION) move_span(h, &dst->data.decision.text);
        else if (dst->kind == MU_RECORD_ACTION) {
            move_span(h, &dst->data.action.name);
            move_span(h, &dst->data.action.arguments);
        } else move_span(h, &dst->data.observation.output);
    }
    out->archived_records += removed;
    h->records -= removed;
    active->first_record = 1;
}

static void initialize_run(host_state_t *host, mu_bytes_t task)
{
    history_t *history = &host->history;
    mu_host_result_t *out = &host->result;
    const mu_host_storage_t *storage = history->storage;
    mu_event_t event = {0};
    mu_result_t rc = mu_init(storage->kernel, storage->kernel_size, &host->config->kernel);
    if (rc != MU_OK) { fail(out, MU_HOST_INITIALIZATION, rc); return; }
    out->stage = MU_HOST_STAGE_TASK;
    if (!reserve(history, 1, task.size)) { fail(out, MU_HOST_CAPACITY, MU_OK); return; }
    new_record(history, MU_RECORD_USER, 0)->data.user = copy_span(history, task);
    out->pending = pending(history);
    event.kind = MU_USER_INPUT;
    rc = mu_feed(storage->kernel, storage->kernel_size, &event);
    if (rc != MU_OK) { fail(out, MU_HOST_KERNEL_REJECTED, rc); return; }
    if (!publish_delta(host, history, out)) return;
    out->stage = MU_HOST_STAGE_MODEL;
    if (!host->model_state &&
        (host->model->open(host->model->configuration, &host->model_state) != 0 || !host->model_state)) {
        fail(out, MU_HOST_INITIALIZATION, MU_OK); return;
    }
    out->stage = MU_HOST_STAGE_TOOL;
    if (host->tools->open(host->tools->configuration, &host->tool_state) != 0 || host->tool_state == NULL)
        fail(out, MU_HOST_INITIALIZATION, MU_OK);
}

static void finish_run(host_state_t *host, int model_prepared)
{
    mu_host_result_t *out = &host->result;
    /* Cleanup never drives the kernel. Transfer failed owners once, retaining
     * the primary error even when later close calls also fail.
     */
    if (out->error == MU_HOST_NO_ERROR) out->stage = MU_HOST_STAGE_CLEANUP;
    if (model_prepared) host->model->discard(host->model_state);
    if (host->tool_state != NULL && host->tools->close(host->tool_state) != 0) {
        out->unclosed_tool = host->tool_state;
        fail(out, MU_HOST_CLEANUP, MU_OK);
    }
    if (host->session) {
        /* Retain the native state even on failure, then only allow cleanup.
         * Reopening a model would lose private calls and reasoning history. */
        mu_host_session_t *session = host->session;
        session->private_state = host->model_state;
        session->private_records = host->history.records;
        session->private_bytes = host->history.bytes;
        session->private_ready = out->error == MU_HOST_NO_ERROR && out->has_finish && out->finish == MU_COMPLETED;
    } else if (host->model_state != NULL && host->model->close(host->model_state) != 0) {
        out->unclosed_model = host->model_state;
        fail(out, MU_HOST_CLEANUP, MU_OK);
    }
    host->tool_state = NULL;
    host->model_state = NULL;
    out->context.records = host->history.storage->records;
    out->context.count = host->history.records;
    host->stopped = 1;
    host->pending_model = 0;
}

static void drive_run(host_state_t *host, mu_host_event_t *progress)
{
    const mu_host_config_t *config = host->config;
    const mu_model_adapter_t *model = host->model;
    const mu_tool_adapter_t *tools = host->tools;
    const mu_host_storage_t *storage = host->history.storage;
    history_t history = host->history;
    mu_host_result_t out = host->result;
    mu_context_t context;
    mu_request_t request = host->request;
    mu_event_t event = {0};
    mu_result_t rc;
    void *model_state = host->model_state;
    void *tool_state = host->tool_state;
    int resume_model = host->pending_model;
    int model_prepared = 0;
    int callback_rc;
    const unsigned char invalid[] = "invalid tool or arguments";
    const unsigned char denied[] = "permission denied";
    size_t tool_reservation;

    host->pending_model = 0;
    if (out.error != MU_HOST_NO_ERROR) goto cleanup;
    /* Rejection observations also need space when a tool declares no output. */
    tool_reservation = tools->max_output_bytes;
    if (tool_reservation < sizeof(invalid) - 1) tool_reservation = sizeof(invalid) - 1;
    if (tool_reservation < sizeof(denied) - 1) tool_reservation = sizeof(denied) - 1;

    for (;;) {
        out.stage = MU_HOST_STAGE_KERNEL;
        if (cancelled(&config->cancel)) {
            rc = cancel_kernel(storage);
            if (rc != MU_OK) {
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            resume_model = 0;
        }
        if (!resume_model) {
            rc = mu_next(storage->kernel, storage->kernel_size, &request);
            if (rc != MU_OK) {
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            if (request.kind == MU_FINISH) {
                out.has_finish = 1;
                out.finish = request.data.finish;
                out.kind = MU_HOST_KERNEL_FINISH;
                break;
            }
            out.request_id = request.id;
            out.tool_executed = 0;
            if (request.kind == MU_MODEL_REQUEST) {
                /* The kernel already owns this request's wait and step count.
                 * Resume it directly, never retrieve it again. Nothing yields
                 * inside an action batch or the acceptance/publication segment.
                 */
                host->request = request;
                host->pending_model = 1;
                host->history = history;
                host->result = out;
                progress->kind = MU_HOST_MODEL_BOUNDARY;
                progress->data.model.request_id = request.id;
                progress->data.model.context = (mu_context_t){ storage->records, history.records };
                progress->data.model.archived_records = out.archived_records;
                progress->data.model.generation = out.context_generation;
                progress->data.model.first_record = host->active_context.first_record;
                return;
            }
        }
        resume_model = 0;
        event = (mu_event_t){0};
        if (request.kind == MU_MODEL_REQUEST) {
            mu_model_output_t output = {0};
            mu_model_input_t input = {0};
            const mu_host_context_t *selection = host->has_candidate ? &host->candidate_context : &host->active_context;
            out.stage = MU_HOST_STAGE_MODEL;
            if (!reserve(&history, model->max_actions + 1, model->max_bytes) ||
                model->max_actions + 1 > (size_t)-1 - out.archived_records - history.records) {
                fail(&out, MU_HOST_CAPACITY, MU_OK);
                break;
            }
            context.records = storage->records;
            context.count = history.records;
            if (selection->records != NULL) {
                size_t count = 1 + history.records - selection->first_record;
                if (count > selection->record_capacity) {
                    fail(&out, MU_HOST_CAPACITY, MU_OK); break;
                }
                selection->records[0] = storage->records[0];
                if (count > 1) memcpy(selection->records + 1, storage->records + selection->first_record,
                                      (count - 1) * sizeof(*selection->records));
                context = (mu_context_t){ selection->records, count };
            }
            input.context = &context;
            input.generation = out.context_generation + (host->has_candidate ? 1u : 0u);
            input.source_revision = out.archived_records + history.records;
            input.first_record = out.archived_records + selection->first_record;
            input.summary = selection->summary;
            if (!journal(host, &out, MU_JOURNAL_ATTEMPT, &request, history.records, pending(&history))) break;
            if (config->journal && cancelled(&config->cancel)) continue;
            /* A failed prepare may still own partial private resources. Arm
             * discard before entering the callback, not only after its success.
             */
            model_prepared = 1;
            callback_rc = model->prepare(model_state, &input, tools->tools,
                                         tools->tool_count, &request, &config->cancel, &output);
            if (cancelled(&config->cancel)) {
                model->discard(model_state);
                model_prepared = 0;
                rc = cancel_kernel(storage);
                if (rc == MU_OK) continue;
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            if (callback_rc != 0 || !stage_model(&history, model, &output)) {
                fail(&out, MU_HOST_ADAPTER, MU_OK);
                break;
            }
            out.pending = pending(&history);
            if (output.request_id == request.id &&
                !journal(host, &out, MU_JOURNAL_OBSERVED, &request, history.records, out.pending)) break;
            if (config->journal && cancelled(&config->cancel)) {
                model->discard(model_state);
                model_prepared = 0;
                continue;
            }
            event.kind = MU_MODEL_RESULT;
            event.request_id = output.request_id;
            event.data.decision = output.decision;
            /* Once accepted, publish both projections before observing another
             * cancellation. A violated commit guarantee abandons the run; the
             * advanced kernel cannot be rolled back or driven as a recovery step.
             */
            rc = mu_feed(storage->kernel, storage->kernel_size, &event);
            if (rc != MU_OK) {
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            if (model->commit(model_state) != 0) {
                fail(&out, MU_HOST_COMMIT, MU_OK);
                break;
            }
            model_prepared = 0;
            if (host->has_candidate && output.decision.kind != MU_DECISION_FAILURE) {
                host->active_context = host->candidate_context;
                ++out.context_generation;
            }
            host->has_candidate = 0;
            if (!publish_delta(host, &history, &out)) break;
            if (config->journal && config->journal->read)
                archive_prefix(&history, &out, &host->active_context);
        } else {
            mu_tool_output_t output = {0};
            const mu_action_t *action = &request.data.action.action;
            out.stage = MU_HOST_STAGE_TOOL;
            if (!reserve(&history, 1, tool_reservation) ||
                history.records == (size_t)-1 - out.archived_records) {
                fail(&out, MU_HOST_CAPACITY, MU_OK);
                break;
            }
            output.request_id = request.id;
            output.status = MU_ACTION_ERROR;
            callback_rc = 0;
            if (!registered(tools, action->name) || tools->validate(tool_state, action) != 0) {
                output.output.data = invalid;
                output.output.size = sizeof(invalid) - 1;
            } else {
                mu_host_authorization_t approval = MU_HOST_AUTH_DENY;
                if (config->authorize_request != NULL)
                    approval = config->authorize_request(config->authorization_context, &request);
                else if (config->authorize != NULL && config->authorize(config->authorization_context, action))
                    approval = MU_HOST_AUTH_ALLOW;
                /* A broken approval channel is a host fault, even if it also
                 * requested cancellation to interrupt external work. */
                if (approval != MU_HOST_AUTH_ALLOW && approval != MU_HOST_AUTH_DENY) {
                    out.stage = MU_HOST_STAGE_AUTHORIZATION;
                    fail(&out, MU_HOST_AUTHORIZATION, MU_OK);
                    break;
                }
                if (cancelled(&config->cancel)) {
                    rc = cancel_kernel(storage);
                    if (rc == MU_OK) continue;
                    fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                    break;
                }
                if (approval == MU_HOST_AUTH_DENY) {
                    output.status = MU_ACTION_DENIED;
                    output.output.data = denied;
                    output.output.size = sizeof(denied) - 1;
                } else {
                    if (!journal(host, &out, MU_JOURNAL_ATTEMPT, &request, history.records, pending(&history))) break;
                    if (config->journal && cancelled(&config->cancel)) continue;
                    out.tool_executed = 1;
                    output.request_id = 0;
                    callback_rc = tools->execute(tool_state, &request, &config->cancel, &output);
                }
            }
            if (callback_rc != 0 || !span_valid(output.output) ||
                output.output.size > (out.tool_executed ? tools->max_output_bytes : tool_reservation) ||
                (out.tool_executed && output.status != MU_ACTION_OK && output.status != MU_ACTION_ERROR)) {
                out.observation_missing = out.tool_executed;
                fail(&out, MU_HOST_ADAPTER, MU_OK);
                break;
            }
            /* Preserve bounded execution evidence before handling cancellation.
             * A late observation remains diagnostic, never committed history.
             */
            stage_observation(&history, &request, &output);
            out.pending = pending(&history);
            if (output.request_id == request.id && out.tool_executed &&
                !journal(host, &out, MU_JOURNAL_OBSERVED, &request, history.records, out.pending)) break;
            if (cancelled(&config->cancel)) {
                rc = cancel_kernel(storage);
                if (rc == MU_OK) continue;
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            event.kind = MU_ACTION_RESULT;
            event.request_id = output.request_id;
            event.data.action_status = output.status;
            rc = mu_feed(storage->kernel, storage->kernel_size, &event);
            if (rc != MU_OK) {
                fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                break;
            }
            if (!publish_delta(host, &history, &out)) break;
        }
    }

cleanup:
    host->history = history;
    host->result = out;
    finish_run(host, model_prepared);
    progress->kind = MU_HOST_STOPPED;
    progress->data.result = host->result;
}

size_t mu_host_state_size(void)
{
    return sizeof(host_state_t);
}

mu_result_t mu_host_start(void *state, size_t state_size,
                          const mu_host_config_t *config,
                          const mu_model_adapter_t *model,
                          const mu_tool_adapter_t *tools,
                          const mu_host_storage_t *storage, mu_bytes_t task)
{
    host_state_t host;
    mu_result_t rc;
    if (state == NULL) return MU_INVALID_ARGUMENT;
    if (state_size < sizeof(host)) return MU_STORAGE_TOO_SMALL;
    rc = validate_inputs(config, model, tools, storage, task);
    if (rc != MU_OK) return rc;
    configure_run(&host, config, model, tools, storage);
    /* Publish the busy marker before open callbacks. Callback reentry must not
     * observe an apparently idle state and execute or release its resources.
     */
    host.busy = 1;
    memcpy(state, &host, sizeof(host));
    initialize_run(&host, task);
    host.busy = 0;
    memcpy(state, &host, sizeof(host));
    return MU_OK;
}

static mu_result_t enter_state(void *state, size_t state_size, host_state_t *host)
{
    if (state == NULL) return MU_INVALID_ARGUMENT;
    if (state_size < sizeof(*host)) return MU_STORAGE_TOO_SMALL;
    memcpy(host, state, sizeof(*host));
    if (host->busy || host->stopped) return MU_INVALID_STATE;
    host->busy = 1;
    memcpy(state, host, sizeof(*host));
    return MU_OK;
}

mu_result_t mu_host_advance(void *state, size_t state_size, mu_host_event_t *event)
{
    host_state_t host;
    mu_host_event_t progress = {0};
    mu_result_t rc;
    if (event == NULL) return MU_INVALID_ARGUMENT;
    rc = enter_state(state, state_size, &host);
    if (rc != MU_OK) return rc;
    drive_run(&host, &progress);
    host.busy = 0;
    memcpy(state, &host, sizeof(host));
    if (progress.kind == MU_HOST_MODEL_BOUNDARY) progress.data.model.instance = state;
    *event = progress;
    return MU_OK;
}

mu_result_t mu_host_set_context(void *state, size_t state_size, const mu_host_context_t *context)
{
    host_state_t host;
    mu_context_t source;
    mu_result_t rc;
    size_t groups;
    if (!state || !context) return MU_INVALID_ARGUMENT;
    if (state_size < sizeof(host)) return MU_STORAGE_TOO_SMALL;
    memcpy(&host, state, sizeof(host));
    if (host.busy || host.stopped || !host.pending_model || host.has_candidate ||
        context->source.instance != state || context->source.request_id != host.request.id ||
        context->source.generation != host.result.context_generation ||
        context->source.archived_records != host.result.archived_records ||
        context->source.first_record != host.active_context.first_record ||
        context->source.context.records != host.history.storage->records ||
        context->source.context.count != host.history.records) return MU_INVALID_STATE;
    source = (mu_context_t){ host.history.storage->records, host.history.records };
    rc = mu_memory_check(&source, context->first_record, &groups);
    if (rc != MU_OK) return rc;
    if (!span_valid(context->summary) || !context->records) return MU_INVALID_ARGUMENT;
    if (host.result.context_generation == (size_t)-1 ||
        context->record_capacity > (size_t)-1 / sizeof(*context->records)) return MU_SIZE_OVERFLOW;
    if (context->record_capacity < 1 + host.history.records - context->first_record) return MU_STORAGE_TOO_SMALL;
    host.candidate_context = *context;
    host.has_candidate = 1;
    memcpy(state, &host, sizeof(host));
    return MU_OK;
}

mu_result_t mu_host_abort(void *state, size_t state_size, mu_host_result_t *result)
{
    host_state_t host;
    mu_result_t rc;
    if (result == NULL) return MU_INVALID_ARGUMENT;
    rc = enter_state(state, state_size, &host);
    if (rc != MU_OK) return rc;
    if (host.result.error == MU_HOST_NO_ERROR) {
        host.result.stage = MU_HOST_STAGE_CALLER;
        fail(&host.result, MU_HOST_ABORTED, MU_OK);
    }
    finish_run(&host, 0);
    host.busy = 0;
    memcpy(state, &host, sizeof(host));
    *result = host.result;
    return MU_OK;
}

static mu_result_t run(const mu_host_config_t *config, const mu_model_adapter_t *model,
                       const mu_tool_adapter_t *tools, const mu_host_storage_t *storage,
                       mu_bytes_t task, mu_host_result_t *result, mu_host_session_t *session)
{
    host_state_t host;
    mu_host_event_t progress = {0};
    mu_result_t rc;
    if (result == NULL) return MU_INVALID_ARGUMENT;
    rc = validate_inputs(config, model, tools, storage, task);
    if (rc != MU_OK) return rc;
    if (session && config->journal) return MU_INVALID_ARGUMENT;
    configure_run(&host, config, model, tools, storage);
    if (session) {
        host.session = session;
        host.history.records = session->private_records;
        host.history.bytes = session->private_bytes;
        host.history.run_id = ++session->private_run;
        host.model_state = session->private_state;
        session->private_ready = 0;
    }
    initialize_run(&host, task);
    /* The convenience API automatically accepts identity boundaries. Model and
     * tool execution, cancellation and cleanup stay in the same shared engine.
     */
    do {
        drive_run(&host, &progress);
    } while (progress.kind == MU_HOST_MODEL_BOUNDARY);
    *result = progress.data.result;
    return MU_OK;
}

mu_result_t mu_host_run(const mu_host_config_t *config, const mu_model_adapter_t *model,
    const mu_tool_adapter_t *tools, const mu_host_storage_t *storage, mu_bytes_t task, mu_host_result_t *result)
{
    return run(config, model, tools, storage, task, result, NULL);
}
mu_result_t mu_host_session_init(mu_host_session_t *s, const mu_model_adapter_t *model,
    const mu_host_storage_t *storage)
{
    if (s == NULL || model == NULL || storage == NULL) return MU_INVALID_ARGUMENT;
    if (s->private_initialized) return MU_INVALID_STATE;
    *s = (mu_host_session_t){0};
    s->private_model = *model; s->private_storage = *storage;
    s->private_initialized = s->private_ready = 1;
    return MU_OK;
}
mu_result_t mu_host_session_run(mu_host_session_t *s, const mu_host_config_t *config,
    const mu_tool_adapter_t *tools, mu_bytes_t task, mu_host_result_t *result)
{
    if (s == NULL) return MU_INVALID_ARGUMENT;
    if (!mu_host_session_ready(s)) return MU_INVALID_STATE;
    return run(config, &s->private_model, tools, &s->private_storage, task, result, s);
}
int mu_host_session_ready(const mu_host_session_t *s)
{
    return s != NULL && s->private_initialized && s->private_ready && s->private_run != (size_t)-1;
}
mu_context_t mu_host_session_context(const mu_host_session_t *s)
{
    mu_context_t view = {NULL, 0};
    if (s != NULL && s->private_initialized) {
        view.records = s->private_storage.records; view.count = s->private_records;
    }
    return view;
}
int mu_host_session_close(mu_host_session_t *s)
{
    if (s == NULL || !s->private_initialized) return 0;
    s->private_ready = 0;
    if (s->private_state != NULL && s->private_model.close(s->private_state) != 0) return 1;
    *s = (mu_host_session_t){0};
    return 0;
}
