#include "mu_host.h"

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

static int publish(history_t *history, const mu_host_config_t *config, mu_host_result_t *result)
{
    mu_context_t added = pending(history);
    history->records += history->staged_records;
    history->bytes += history->staged_bytes;
    history->staged_records = 0;
    history->staged_bytes = 0;
    result->pending = pending(history);
    /* Observation is outside the acceptance/commit section. Failure here cannot
     * undo published facts, including tool effects, or justify replaying work.
     * Keep it distinct from cancellation and let the usual cleanup path run.
     */
    if (config->observe != NULL && config->observe(config->observer_context, &added) != 0) {
        result->stage = MU_HOST_STAGE_OBSERVER;
        fail(result, MU_HOST_OBSERVER, MU_OK);
        return 0;
    }
    return 1;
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
                                  mu_bytes_t task, mu_host_result_t *result)
{
    size_t i;
    if (config == NULL || model == NULL || tools == NULL || storage == NULL || result == NULL)
        return MU_INVALID_ARGUMENT;
    if ((config->authorize != NULL && config->authorize_request != NULL) ||
        !span_valid(task) || storage->kernel == NULL ||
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

static mu_result_t run(const mu_host_config_t *config,
                        const mu_model_adapter_t *model,
                        const mu_tool_adapter_t *tools,
                        const mu_host_storage_t *storage,
                        mu_bytes_t task, mu_host_result_t *result, mu_host_session_t *session)
{
    history_t history = {0};
    mu_host_result_t out = {0};
    mu_context_t context;
    mu_request_t request;
    mu_event_t event = {0};
    mu_result_t rc;
    void *model_state = NULL;
    void *tool_state = NULL;
    int model_prepared = 0;
    int callback_rc;
    const unsigned char invalid[] = "invalid tool or arguments";
    const unsigned char denied[] = "permission denied";
    size_t tool_reservation;

    rc = validate_inputs(config, model, tools, storage, task, result);
    if (rc != MU_OK) return rc;
    history.storage = storage;
    if (session != NULL) {
        if (!mu_host_session_ready(session)) return MU_INVALID_STATE;
        history.records = session->private_records; history.bytes = session->private_bytes;
        history.run_id = ++session->private_run;
        model_state = session->private_state;
        session->private_ready = 0;
    }
    out.kind = MU_HOST_FAILURE;
    out.stage = MU_HOST_STAGE_KERNEL;
    rc = mu_init(storage->kernel, storage->kernel_size, &config->kernel);
    if (rc != MU_OK) {
        fail(&out, MU_HOST_INITIALIZATION, rc);
        goto cleanup;
    }
    out.stage = MU_HOST_STAGE_TASK;
    if (!reserve(&history, 1, task.size)) {
        fail(&out, MU_HOST_CAPACITY, MU_OK);
        goto cleanup;
    }
    new_record(&history, MU_RECORD_USER, 0)->data.user = copy_span(&history, task);
    out.pending = pending(&history);
    event.kind = MU_USER_INPUT;
    rc = mu_feed(storage->kernel, storage->kernel_size, &event);
    if (rc != MU_OK) {
        fail(&out, MU_HOST_KERNEL_REJECTED, rc);
        goto cleanup;
    }
    if (!publish(&history, config, &out)) goto cleanup;
    out.stage = MU_HOST_STAGE_MODEL;
    if (model_state == NULL && (model->open(model->configuration, &model_state) != 0 || model_state == NULL)) {
        fail(&out, MU_HOST_INITIALIZATION, MU_OK);
        goto cleanup;
    }
    out.stage = MU_HOST_STAGE_TOOL;
    if (tools->open(tools->configuration, &tool_state) != 0 || tool_state == NULL) {
        fail(&out, MU_HOST_INITIALIZATION, MU_OK);
        goto cleanup;
    }
    /* Built-in rejection text also needs reserved space, even for tools declaring
     * zero output. This bound derives from the actual diagnostic literals.
     */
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
        }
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
        event = (mu_event_t){0};
        if (request.kind == MU_MODEL_REQUEST) {
            mu_model_output_t output = {0};
            out.stage = MU_HOST_STAGE_MODEL;
            if (!reserve(&history, model->max_actions + 1, model->max_bytes)) {
                fail(&out, MU_HOST_CAPACITY, MU_OK);
                break;
            }
            context.records = storage->records;
            context.count = history.records;
            /* A failed prepare may still own partial private resources. Arm
             * discard before entering the callback, not only after its success.
             */
            model_prepared = 1;
            callback_rc = model->prepare(model_state, &context, tools->tools,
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
            if (!publish(&history, config, &out)) break;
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
            if (!publish(&history, config, &out)) break;
        }
    }

cleanup:
    /* Do not drive the kernel here. Keep the primary failure, and expose any
     * later cleanup failure through retained handles instead of hiding either.
     */
    if (out.error == MU_HOST_NO_ERROR) out.stage = MU_HOST_STAGE_CLEANUP;
    if (model_prepared) model->discard(model_state);
    if (tool_state != NULL && tools->close(tool_state) != 0) {
        out.unclosed_tool = tool_state;
        fail(&out, MU_HOST_CLEANUP, MU_OK);
    }
    if (session != NULL) {
        /* The same model consumes the cumulative public prefix. Never reopen it
         * to disguise lost private history; abnormal Runs freeze continuation. */
        session->private_state = model_state;
        session->private_records = history.records; session->private_bytes = history.bytes;
        session->private_ready = out.error == MU_HOST_NO_ERROR && out.has_finish && out.finish == MU_COMPLETED;
    } else if (model_state != NULL && model->close(model_state) != 0) {
        out.unclosed_model = model_state;
        fail(&out, MU_HOST_CLEANUP, MU_OK);
    }
    out.context.records = storage->records;
    out.context.count = history.records;
    *result = out;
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
