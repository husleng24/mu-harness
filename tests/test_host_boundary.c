#include "mu_host.h"
#include "fake_adapters.h"
#include "check.h"

#include <stdlib.h>
#include <string.h>

typedef struct {
    unsigned char kernel[1026];
    unsigned char bytes[1024];
    mu_record_t records[32];
    mu_host_storage_t storage;
    mu_host_config_t config;
    mu_fake_fixture_t fixture;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    unsigned char *allocation;
    unsigned char *state;
    size_t state_size;
} scenario_t;

static mu_bytes_t task(void)
{
    mu_bytes_t text = { (const unsigned char *)"v", 1 };
    return text;
}

static void initialize(scenario_t *s, int value)
{
    *s = (scenario_t){0};
    memset(s->kernel, 0xa5, sizeof(s->kernel));
    mu_fake_init(&s->fixture, value);
    s->model = mu_fake_model(&s->fixture);
    s->tools = mu_fake_tools(&s->fixture);
    s->storage = (mu_host_storage_t){ s->kernel + 1, sizeof(s->kernel) - 2,
                                     s->records, 32, s->bytes, sizeof(s->bytes) };
    s->config.kernel = (mu_config_t){ 8, MU_FAKE_ACTIONS, 64 };
    s->config.cancel = (mu_cancel_t){ mu_fake_cancelled, &s->fixture };
    s->config.authorize = mu_fake_authorize;
    s->state_size = mu_host_state_size();
    CHECK(s->state_size > 0 && s->state_size < (size_t)-1 - 2);
    s->allocation = malloc(s->state_size + 2);
    CHECK(s->allocation != NULL);
    memset(s->allocation, 0xa5, s->state_size + 2);
    s->state = s->allocation + 1;
}

static void release(scenario_t *s)
{
    CHECK(s->allocation[0] == 0xa5 && s->allocation[s->state_size + 1] == 0xa5);
    CHECK(s->kernel[0] == 0xa5 && s->kernel[sizeof(s->kernel) - 1] == 0xa5);
    CHECK(s->fixture.model_stats.opened == s->fixture.model_stats.closed);
    CHECK(s->fixture.tool_stats.opened == s->fixture.tool_stats.closed);
    free(s->allocation);
}

static void start(scenario_t *s)
{
    CHECK(mu_host_start(s->state, s->state_size, &s->config, &s->model,
                        &s->tools, &s->storage, task()) == MU_OK);
}

static mu_host_event_t advance(scenario_t *s)
{
    mu_host_event_t event = {0};
    CHECK(mu_host_advance(s->state, s->state_size, &event) == MU_OK);
    return event;
}

static void text(mu_bytes_t actual, const char *expected)
{
    CHECK(actual.size == strlen(expected));
    CHECK(actual.size == 0 || memcmp(actual.data, expected, actual.size) == 0);
}

static void stopped(mu_host_event_t event, mu_finish_reason_t finish)
{
    CHECK(event.kind == MU_HOST_STOPPED);
    CHECK(event.data.result.kind == MU_HOST_KERNEL_FINISH);
    CHECK(event.data.result.error == MU_HOST_NO_ERROR);
    CHECK(event.data.result.has_finish && event.data.result.finish == finish);
}

static void reject_after_stop(scenario_t *s)
{
    mu_host_event_t event;
    mu_host_result_t result;
    unsigned char event_before[sizeof(event)], result_before[sizeof(result)];
    unsigned char *state_before = malloc(s->state_size);
    size_t model_closes = s->fixture.model_stats.close_calls;
    size_t tool_closes = s->fixture.tool_stats.close_calls;
    CHECK(state_before != NULL);
    memcpy(state_before, s->state, s->state_size);
    memset(&event, 0xcc, sizeof(event)); memcpy(event_before, &event, sizeof(event));
    memset(&result, 0xdd, sizeof(result)); memcpy(result_before, &result, sizeof(result));
    CHECK(mu_host_advance(s->state, s->state_size, &event) == MU_INVALID_STATE);
    CHECK(mu_host_abort(s->state, s->state_size, &result) == MU_INVALID_STATE);
    CHECK(memcmp(event_before, &event, sizeof(event)) == 0);
    CHECK(memcmp(result_before, &result, sizeof(result)) == 0);
    CHECK(memcmp(state_before, s->state, s->state_size) == 0);
    CHECK(model_closes == s->fixture.model_stats.close_calls);
    CHECK(tool_closes == s->fixture.tool_stats.close_calls);
    free(state_before);
}

static void test_boundary_and_complete_batch(void)
{
    scenario_t s;
    mu_host_event_t event;
    mu_status_t status;
    initialize(&s, 7);
    s.fixture.actions = 3;
    s.model = mu_fake_model(&s.fixture);
    s.config.kernel.max_steps = 5;
    start(&s);
    event = advance(&s);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY && event.data.model.request_id == 1);
    CHECK(event.data.model.context.count == 1);
    CHECK(s.fixture.model_stats.prepared == 0 && s.fixture.tool_stats.executed == 0);
    CHECK(mu_get_status(s.storage.kernel, s.storage.kernel_size, &status) == MU_OK && status == MU_WAITING);
    event = advance(&s);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY && event.data.model.request_id == 5);
    CHECK(event.data.model.context.count == 8);
    CHECK(s.fixture.model_stats.prepared == 1 && s.fixture.model_stats.committed == 1);
    CHECK(s.fixture.tool_stats.executed == 3);
    CHECK(s.fixture.tool_stats.ids[0] == 2 && s.fixture.tool_stats.ids[1] == 3 && s.fixture.tool_stats.ids[2] == 4);
    CHECK(event.data.model.context.records[7].kind == MU_RECORD_OBSERVATION);
    event = advance(&s);
    stopped(event, MU_COMPLETED);
    text(event.data.result.context.records[8].data.decision.text, "22");
    CHECK(s.fixture.model_stats.ids[1] == 5);
    reject_after_stop(&s);
    release(&s);
}

static void test_auxiliary_instance_does_not_advance_main(void)
{
    scenario_t main_run, auxiliary;
    mu_host_event_t event;
    mu_host_result_t auxiliary_result;
    unsigned char kernel_before[sizeof(main_run.kernel)];
    unsigned char records_before[sizeof(main_run.records)];
    unsigned char bytes_before[sizeof(main_run.bytes)];
    size_t i;
    initialize(&main_run, 9);
    main_run.config.kernel.max_steps = 3;
    start(&main_run);
    for (i = 0; i < 2; ++i) {
        event = advance(&main_run);
        CHECK(event.kind == MU_HOST_MODEL_BOUNDARY);
        CHECK(event.data.model.request_id == (i == 0 ? 1u : 3u));
        memcpy(kernel_before, main_run.kernel, sizeof(kernel_before));
        memcpy(records_before, main_run.records, sizeof(records_before));
        memcpy(bytes_before, main_run.bytes, sizeof(bytes_before));
        initialize(&auxiliary, 0);
        auxiliary.fixture.direct = 1;
        auxiliary.fixture.actions = 0;
        auxiliary.model = mu_fake_model(&auxiliary.fixture);
        auxiliary.tools.tools = NULL; auxiliary.tools.tool_count = 0;
        auxiliary.config.kernel = (mu_config_t){ 1, 0, 0 };
        auxiliary.config.authorize = NULL;
        CHECK(mu_host_run(&auxiliary.config, &auxiliary.model, &auxiliary.tools,
                          &auxiliary.storage, task(), &auxiliary_result) == MU_OK);
        CHECK(auxiliary_result.kind == MU_HOST_KERNEL_FINISH && auxiliary_result.finish == MU_COMPLETED);
        CHECK(auxiliary.fixture.model_stats.ids[0] == 1 && auxiliary.fixture.model_stats.prepared == 1);
        CHECK(auxiliary.fixture.tool_stats.executed == 0);
        CHECK(main_run.fixture.model_stats.prepared == i && main_run.fixture.tool_stats.executed == i);
        CHECK(memcmp(kernel_before, main_run.kernel, sizeof(kernel_before)) == 0);
        CHECK(memcmp(records_before, main_run.records, sizeof(records_before)) == 0);
        CHECK(memcmp(bytes_before, main_run.bytes, sizeof(bytes_before)) == 0);
        release(&auxiliary);
    }
    event = advance(&main_run);
    stopped(event, MU_COMPLETED);
    text(event.data.result.context.records[4].data.decision.text, "10");
    release(&main_run);
}

static void test_cancel_and_abort_at_boundary(void)
{
    scenario_t s;
    mu_host_event_t event;
    mu_host_result_t result;
    unsigned char before[sizeof(s.kernel)];
    size_t after_batch;
    for (after_batch = 0; after_batch < 2; ++after_batch) {
        initialize(&s, 7); start(&s);
        event = advance(&s);
        CHECK(event.kind == MU_HOST_MODEL_BOUNDARY);
        if (after_batch) { event = advance(&s); CHECK(event.data.model.request_id == 3); }
        s.fixture.cancel = 1;
        event = advance(&s);
        stopped(event, MU_CANCELLED);
        CHECK(s.fixture.model_stats.prepared == after_batch && s.fixture.tool_stats.executed == after_batch);
        CHECK(event.data.result.context.count == (after_batch ? 4u : 1u));
        reject_after_stop(&s); release(&s);
    }
    initialize(&s, 7); start(&s);
    event = advance(&s); CHECK(event.kind == MU_HOST_MODEL_BOUNDARY);
    memcpy(before, s.kernel, sizeof(before));
    CHECK(mu_host_abort(s.state, s.state_size, &result) == MU_OK);
    CHECK(result.kind == MU_HOST_FAILURE && result.error == MU_HOST_ABORTED);
    CHECK(result.stage == MU_HOST_STAGE_CALLER && !result.has_finish);
    CHECK(result.request_id == 1 && result.context.count == 1 && result.pending.count == 0);
    CHECK(memcmp(before, s.kernel, sizeof(before)) == 0);
    CHECK(s.fixture.model_stats.prepared == 0 && s.fixture.tool_stats.executed == 0);
    reject_after_stop(&s); release(&s);

    initialize(&s, 7);
    s.fixture.model_close_failure = 1; s.fixture.tool_close_failure = 1;
    start(&s);
    CHECK(mu_host_abort(s.state, s.state_size, &result) == MU_OK);
    CHECK(result.error == MU_HOST_ABORTED && !result.has_finish && result.request_id == 0);
    CHECK(result.unclosed_model != NULL && result.unclosed_tool != NULL);
    CHECK(s.fixture.model_stats.close_calls == 1 && s.fixture.tool_stats.close_calls == 1);
    reject_after_stop(&s);
    CHECK(s.model.close(result.unclosed_model) == 0);
    CHECK(s.tools.close(result.unclosed_tool) == 0);
    release(&s);

    initialize(&s, 7); s.fixture.tool_open_failure = 1; start(&s);
    CHECK(mu_host_abort(s.state, s.state_size, &result) == MU_OK);
    CHECK(result.error == MU_HOST_INITIALIZATION && result.stage == MU_HOST_STAGE_TOOL);
    CHECK(s.fixture.model_stats.close_calls == 1);
    reject_after_stop(&s); release(&s);
}

static int shared_cancelled(void *context)
{
    return *(int *)context;
}

static int late_auxiliary_result(void *state, const mu_model_input_t *context,
                                 const mu_tool_spec_t *tools, size_t count,
                                 const mu_request_t *request, const mu_cancel_t *cancel,
                                 mu_model_output_t *output)
{
    (void)state; (void)context; (void)tools;
    CHECK(count == 0);
    *(int *)cancel->context = 1;
    *output = (mu_model_output_t){0};
    output->request_id = request->id;
    output->decision.kind = MU_DECISION_COMPLETE;
    output->text = (mu_bytes_t){ (const unsigned char *)"late summary", 12 };
    return 0;
}

static void test_shared_cancel_discards_late_auxiliary_result(void)
{
    scenario_t main_run, auxiliary;
    mu_host_event_t event;
    mu_host_result_t result;
    unsigned char before[sizeof(main_run.kernel)];
    int cancel = 0;
    initialize(&main_run, 7);
    main_run.config.cancel = (mu_cancel_t){ shared_cancelled, &cancel };
    start(&main_run); event = advance(&main_run);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY);
    memcpy(before, main_run.kernel, sizeof(before));
    initialize(&auxiliary, 0);
    auxiliary.config.cancel = main_run.config.cancel;
    auxiliary.config.kernel = (mu_config_t){ 1, 0, 0 };
    auxiliary.config.authorize = NULL;
    auxiliary.tools.tools = NULL; auxiliary.tools.tool_count = 0;
    auxiliary.model.prepare = late_auxiliary_result;
    CHECK(mu_host_run(&auxiliary.config, &auxiliary.model, &auxiliary.tools,
                      &auxiliary.storage, task(), &result) == MU_OK);
    CHECK(cancel && result.kind == MU_HOST_KERNEL_FINISH && result.finish == MU_CANCELLED);
    CHECK(result.context.count == 1 && result.pending.count == 0);
    CHECK(auxiliary.fixture.model_stats.committed == 0 && auxiliary.fixture.model_stats.discarded == 1);
    CHECK(auxiliary.fixture.tool_stats.executed == 0);
    CHECK(memcmp(before, main_run.kernel, sizeof(before)) == 0);
    event = advance(&main_run);
    stopped(event, MU_CANCELLED);
    CHECK(main_run.fixture.model_stats.prepared == 0 && main_run.fixture.tool_stats.executed == 0);
    release(&auxiliary); release(&main_run);
}

static void equal_span(mu_bytes_t a, mu_bytes_t b)
{
    CHECK(a.size == b.size);
    CHECK(a.size == 0 || memcmp(a.data, b.data, a.size) == 0);
}

static void equal_context(mu_context_t a, mu_context_t b)
{
    size_t i;
    CHECK(a.count == b.count);
    for (i = 0; i < a.count; ++i) {
        const mu_record_t *x = &a.records[i], *y = &b.records[i];
        CHECK(x->kind == y->kind && x->request_id == y->request_id);
        switch (x->kind) {
        case MU_RECORD_USER: equal_span(x->data.user, y->data.user); break;
        case MU_RECORD_STEERING: CHECK(0); break; /* A single task cannot receive session input. */
        case MU_RECORD_DECISION:
            CHECK(x->data.decision.kind == y->data.decision.kind);
            equal_span(x->data.decision.text, y->data.decision.text); break;
        case MU_RECORD_ACTION:
            CHECK(x->data.action.id == y->data.action.id);
            equal_span(x->data.action.name, y->data.action.name);
            equal_span(x->data.action.arguments, y->data.action.arguments); break;
        case MU_RECORD_OBSERVATION:
            CHECK(x->data.observation.model_request_id == y->data.observation.model_request_id);
            CHECK(x->data.observation.action_id == y->data.observation.action_id);
            CHECK(x->data.observation.status == y->data.observation.status);
            equal_span(x->data.observation.output, y->data.observation.output); break;
        }
    }
}

static void equal_stats(const mu_fake_stats_t *a, const mu_fake_stats_t *b)
{
    size_t i;
    CHECK(a->opened == b->opened && a->closed == b->closed && a->close_calls == b->close_calls);
    CHECK(a->prepared == b->prepared && a->committed == b->committed && a->discarded == b->discarded);
    CHECK(a->executed == b->executed && a->validated == b->validated && a->id_count == b->id_count);
    for (i = 0; i < a->id_count; ++i) CHECK(a->ids[i] == b->ids[i]);
}

/* Each case changes a real boundary, not the assertion strength. */
static void configure_case(scenario_t *s, size_t test)
{
    switch (test) {
    case 0: break;
    case 1: s->fixture.direct = 1; break;
    case 2: s->fixture.actions = 2; s->model = mu_fake_model(&s->fixture); break;
    case 3: s->fixture.refuse = 1; break;
    case 4: s->fixture.model_failure = 1; break;
    case 5: s->fixture.tool_failure = 1; break;
    case 6: s->config.authorize = NULL; break;
    case 7: s->fixture.invalid_arguments = 1; break;
    case 8: s->fixture.unknown_tool = 1; break;
    case 9: s->fixture.prepare_failure = 1; break;
    case 10: s->fixture.execute_failure = 1; break;
    case 11: s->fixture.commit_failure = 1; break;
    case 12: s->fixture.commit_failure = 2; break;
    case 13: s->fixture.model_open_failure = 1; break;
    case 14: s->fixture.tool_open_failure = 1; break;
    case 15: s->fixture.model_close_failure = 1; s->fixture.tool_close_failure = 1; break;
    case 16: s->fixture.wrong_model_id = 1; break;
    case 17: s->fixture.wrong_tool_id = 1; break;
    case 18: s->fixture.cancel = 1; break;
    case 19: s->fixture.cancel_prepare = 1; break;
    case 20: s->fixture.cancel_execute = 1; break;
    case 21: s->fixture.cancel_commit = 1; break;
    case 22: s->fixture.direct = 1; s->fixture.cancel_commit = 1; break;
    case 23: s->storage.record_capacity = 0; s->storage.records = NULL; break;
    case 24: s->storage.record_capacity = 1; break;
    case 25: s->storage.record_capacity = 3; break;
    case 26: s->storage.byte_capacity = 0; s->storage.bytes = NULL; break;
    case 27: s->config.kernel.max_steps = 0; break;
    case 28: s->config.kernel.max_steps = 1; break;
    case 29: s->config.kernel.max_steps = 2; break;
    case 30: s->config.kernel.max_actions = 0; break;
    case 31: s->config.kernel.action_bytes = 7; break;
    case 32: s->storage.kernel_size = 1; break;
    case 33: s->fixture.oversize_model = 1; break;
    case 34: s->fixture.oversize_tool = 1; break;
    default: CHECK(0); break;
    }
}

static void test_blocking_and_boundary_equivalence(void)
{
    size_t test;
    for (test = 0; test < 35; ++test) {
        scenario_t a, b;
        mu_host_result_t x, y;
        mu_host_event_t event;
        size_t boundaries = 0;
        initialize(&a, 7); initialize(&b, 7);
        configure_case(&a, test); configure_case(&b, test);
        CHECK(mu_host_run(&a.config, &a.model, &a.tools, &a.storage, task(), &x) == MU_OK);
        start(&b);
        do {
            event = advance(&b);
            CHECK(++boundaries <= 4);
        } while (event.kind == MU_HOST_MODEL_BOUNDARY);
        CHECK(event.kind == MU_HOST_STOPPED); y = event.data.result;
        CHECK(x.kind == y.kind && x.error == y.error && x.stage == y.stage);
        CHECK(x.kernel_error == y.kernel_error && x.has_finish == y.has_finish);
        if (x.has_finish) CHECK(x.finish == y.finish);
        CHECK(x.request_id == y.request_id && x.tool_executed == y.tool_executed);
        CHECK(x.observation_missing == y.observation_missing);
        CHECK((x.unclosed_model == NULL) == (y.unclosed_model == NULL));
        CHECK((x.unclosed_tool == NULL) == (y.unclosed_tool == NULL));
        equal_context(x.context, y.context); equal_context(x.pending, y.pending);
        equal_stats(&a.fixture.model_stats, &b.fixture.model_stats);
        equal_stats(&a.fixture.tool_stats, &b.fixture.tool_stats);
        reject_after_stop(&b);
        if (x.unclosed_model) CHECK(a.model.close(x.unclosed_model) == 0);
        if (y.unclosed_model) CHECK(b.model.close(y.unclosed_model) == 0);
        if (x.unclosed_tool) CHECK(a.tools.close(x.unclosed_tool) == 0);
        if (y.unclosed_tool) CHECK(b.tools.close(y.unclosed_tool) == 0);
        release(&a); release(&b);
    }
}

static mu_bytes_t no_session_input(void *context, size_t request_id)
{
    (void)context; (void)request_id;
    CHECK(0);
    return (mu_bytes_t){0};
}
static void test_arguments_and_task_copy(void)
{
    scenario_t s;
    mu_host_event_t event;
    mu_host_result_t result;
    unsigned char *before;
    unsigned char event_before[sizeof(event)], result_before[sizeof(result)];
    unsigned char mutable_task[] = "v";
    mu_bytes_t input = { mutable_task, 1 };
    initialize(&s, 7);
    before = malloc(s.state_size); CHECK(before != NULL);
    memcpy(before, s.state, s.state_size);
    CHECK(mu_host_start(s.state, s.state_size - 1, &s.config, &s.model, &s.tools, &s.storage, task()) == MU_STORAGE_TOO_SMALL);
    CHECK(mu_host_start(NULL, s.state_size, &s.config, &s.model, &s.tools, &s.storage, task()) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_start(s.state, s.state_size, NULL, &s.model, &s.tools, &s.storage, task()) == MU_INVALID_ARGUMENT);
    s.config.steer = no_session_input;
    CHECK(mu_host_start(s.state, s.state_size, &s.config, &s.model, &s.tools, &s.storage, task()) == MU_INVALID_ARGUMENT);
    s.config.steer = NULL;
    s.model.max_actions = (size_t)-1;
    CHECK(mu_host_start(s.state, s.state_size, &s.config, &s.model, &s.tools, &s.storage, task()) == MU_SIZE_OVERFLOW);
    CHECK(memcmp(before, s.state, s.state_size) == 0);
    CHECK(s.kernel[1] == 0xa5 && s.fixture.model_stats.opened == 0);
    s.model = mu_fake_model(&s.fixture);
    CHECK(mu_host_start(s.state, s.state_size, &s.config, &s.model, &s.tools, &s.storage, input) == MU_OK);
    mutable_task[0] = 'X';
    memcpy(before, s.state, s.state_size);
    memset(&event, 0xcc, sizeof(event)); memcpy(event_before, &event, sizeof(event));
    memset(&result, 0xdd, sizeof(result)); memcpy(result_before, &result, sizeof(result));
    CHECK(mu_host_advance(s.state, s.state_size - 1, &event) == MU_STORAGE_TOO_SMALL);
    CHECK(mu_host_advance(NULL, s.state_size, &event) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_advance(s.state, s.state_size, NULL) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_abort(s.state, s.state_size - 1, &result) == MU_STORAGE_TOO_SMALL);
    CHECK(mu_host_abort(NULL, s.state_size, &result) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_abort(s.state, s.state_size, NULL) == MU_INVALID_ARGUMENT);
    CHECK(memcmp(before, s.state, s.state_size) == 0);
    CHECK(memcmp(event_before, &event, sizeof(event)) == 0);
    CHECK(memcmp(result_before, &result, sizeof(result)) == 0);
    event = advance(&s); CHECK(event.kind == MU_HOST_MODEL_BOUNDARY);
    text(event.data.model.context.records[0].data.user, "v");
    CHECK(mu_host_abort(s.state, s.state_size, &result) == MU_OK);
    CHECK(result.error == MU_HOST_ABORTED);
    free(before); release(&s);
}

static void test_reuse_after_terminal_delivery(void)
{
    scenario_t s;
    mu_host_event_t event;
    mu_host_result_t result;
    initialize(&s, 7);
    start(&s); event = advance(&s);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY && event.data.model.request_id == 1);
    CHECK(mu_host_abort(s.state, s.state_size, &result) == MU_OK);
    CHECK(result.error == MU_HOST_ABORTED && result.unclosed_model == NULL && result.unclosed_tool == NULL);
    CHECK(s.fixture.model_stats.prepared == 0 && s.fixture.model_stats.closed == 1);
    /* Reuse creates a new task; it does not resume the abandoned kernel wait. */
    start(&s); event = advance(&s);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY && event.data.model.request_id == 1);
    CHECK(event.data.model.context.count == 1);
    event = advance(&s);
    CHECK(event.kind == MU_HOST_MODEL_BOUNDARY && event.data.model.request_id == 3);
    event = advance(&s); stopped(event, MU_COMPLETED);
    text(event.data.result.context.records[4].data.decision.text, "8");
    CHECK(s.fixture.model_stats.opened == 2 && s.fixture.model_stats.closed == 2);
    CHECK(s.fixture.model_stats.prepared == 2 && s.fixture.tool_stats.executed == 1);
    reject_after_stop(&s); release(&s);
}

typedef struct {
    scenario_t *scenario;
    mu_model_adapter_t delegate;
    void *delegate_state;
    size_t probes;
} reentry_t;

static void probe_reentry(reentry_t *p)
{
    mu_host_event_t event;
    mu_host_result_t result;
    unsigned char event_before[sizeof(event)], result_before[sizeof(result)];
    memset(&event, 0xcc, sizeof(event)); memcpy(event_before, &event, sizeof(event));
    memset(&result, 0xdd, sizeof(result)); memcpy(result_before, &result, sizeof(result));
    CHECK(mu_host_advance(p->scenario->state, p->scenario->state_size, &event) == MU_INVALID_STATE);
    CHECK(mu_host_abort(p->scenario->state, p->scenario->state_size, &result) == MU_INVALID_STATE);
    CHECK(memcmp(event_before, &event, sizeof(event)) == 0);
    CHECK(memcmp(result_before, &result, sizeof(result)) == 0);
    ++p->probes;
}

static int probe_open(void *configuration, void **state)
{
    reentry_t *p = configuration;
    *state = NULL; probe_reentry(p);
    if (p->delegate.open(p->delegate.configuration, &p->delegate_state) != 0) return 1;
    *state = p; return 0;
}
static int probe_prepare(void *state, const mu_model_input_t *context, const mu_tool_spec_t *tools,
                         size_t count, const mu_request_t *request, const mu_cancel_t *cancel,
                         mu_model_output_t *output)
{
    reentry_t *p = state; probe_reentry(p);
    return p->delegate.prepare(p->delegate_state, context, tools, count, request, cancel, output);
}
static int probe_commit(void *state)
{
    reentry_t *p = state; return p->delegate.commit(p->delegate_state);
}
static void probe_discard(void *state)
{
    reentry_t *p = state; p->delegate.discard(p->delegate_state);
}
static int probe_close(void *state)
{
    reentry_t *p = state; probe_reentry(p);
    return p->delegate.close(p->delegate_state);
}
static int probe_authorize(void *state, const mu_action_t *action)
{
    probe_reentry(state); return mu_fake_authorize(NULL, action);
}

static void test_reentry_is_rejected(void)
{
    scenario_t s;
    reentry_t probe = {0};
    mu_host_event_t event;
    initialize(&s, 7);
    probe.scenario = &s; probe.delegate = s.model;
    s.model.configuration = &probe;
    s.model.open = probe_open; s.model.prepare = probe_prepare; s.model.commit = probe_commit;
    s.model.discard = probe_discard; s.model.close = probe_close;
    s.config.authorize = probe_authorize; s.config.authorization_context = &probe;
    start(&s);
    do { event = advance(&s); } while (event.kind == MU_HOST_MODEL_BOUNDARY);
    stopped(event, MU_COMPLETED);
    CHECK(probe.probes == 5);
    CHECK(s.fixture.model_stats.prepared == 2 && s.fixture.tool_stats.executed == 1);
    release(&s);
}

int main(void)
{
    test_boundary_and_complete_batch();
    test_auxiliary_instance_does_not_advance_main();
    test_cancel_and_abort_at_boundary();
    test_shared_cancel_discards_late_auxiliary_result();
    test_blocking_and_boundary_equivalence();
    test_arguments_and_task_copy();
    test_reuse_after_terminal_delivery();
    test_reentry_is_rejected();
    puts("host_boundary: all checks passed");
    return 0;
}
