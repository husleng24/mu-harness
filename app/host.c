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

static void publish(history_t *history)
{
    history->records += history->staged_records;
    history->bytes += history->staged_bytes;
    history->staged_records = 0;
    history->staged_bytes = 0;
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

static void fail(mu_host_result_t *result, mu_host_error_t error, mu_result_t kernel_error)
{
    result->kind = MU_HOST_FAILURE;
    if (result->error == MU_HOST_NO_ERROR) {
        result->error = error;
        result->kernel_error = kernel_error;
    }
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
    if (!span_valid(task) || storage->kernel == NULL ||
        (storage->record_capacity != 0 && storage->records == NULL) ||
        (storage->byte_capacity != 0 && storage->bytes == NULL) ||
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
    publish(history);
    out->pending = pending(history);
    out->stage = MU_HOST_STAGE_MODEL;
    if (host->model->open(host->model->configuration, &host->model_state) != 0 || host->model_state == NULL) {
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
    if (host->model_state != NULL && host->model->close(host->model_state) != 0) {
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
            if (!reserve(&history, model->max_actions + 1, model->max_bytes)) {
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
            input.source_revision = history.records;
            input.first_record = selection->first_record;
            input.summary = selection->summary;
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
            publish(&history);
            out.pending = pending(&history);
        } else {
            mu_tool_output_t output = {0};
            const mu_action_t *action = &request.data.action.action;
            out.stage = MU_HOST_STAGE_TOOL;
            if (!reserve(&history, 1, tool_reservation)) {
                fail(&out, MU_HOST_CAPACITY, MU_OK);
                break;
            }
            output.request_id = request.id;
            output.status = MU_ACTION_ERROR;
            callback_rc = 0;
            if (!registered(tools, action->name) || tools->validate(tool_state, action) != 0) {
                output.output.data = invalid;
                output.output.size = sizeof(invalid) - 1;
            } else if (config->authorize == NULL ||
                       !config->authorize(config->authorization_context, action)) {
                output.status = MU_ACTION_DENIED;
                output.output.data = denied;
                output.output.size = sizeof(denied) - 1;
            } else {
                if (cancelled(&config->cancel)) {
                    rc = cancel_kernel(storage);
                    if (rc == MU_OK) continue;
                    fail(&out, MU_HOST_KERNEL_REJECTED, rc);
                    break;
                }
                out.tool_executed = 1;
                output.request_id = 0;
                callback_rc = tools->execute(tool_state, &request, &config->cancel, &output);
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
            publish(&history);
            out.pending = pending(&history);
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

mu_result_t mu_host_run(const mu_host_config_t *config,
                        const mu_model_adapter_t *model,
                        const mu_tool_adapter_t *tools,
                        const mu_host_storage_t *storage,
                        mu_bytes_t task, mu_host_result_t *result)
{
    host_state_t host;
    mu_host_event_t progress = {0};
    mu_result_t rc;
    if (result == NULL) return MU_INVALID_ARGUMENT;
    rc = validate_inputs(config, model, tools, storage, task);
    if (rc != MU_OK) return rc;
    configure_run(&host, config, model, tools, storage);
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
