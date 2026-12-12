#include "mu_host.h"
#include "fake_adapters.h"
#include "check.h"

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
    mu_host_result_t result;
} scenario_t;

static mu_bytes_t task(void)
{
    mu_bytes_t value = { (const unsigned char *)"v", 1 };
    return value;
}

static void initialize(scenario_t *scenario, int value)
{
    *scenario = (scenario_t){0};
    memset(scenario->kernel, 0xa5, sizeof(scenario->kernel));
    mu_fake_init(&scenario->fixture, value);
    scenario->model = mu_fake_model(&scenario->fixture);
    scenario->tools = mu_fake_tools(&scenario->fixture);
    scenario->storage.kernel = scenario->kernel + 1;
    scenario->storage.kernel_size = sizeof(scenario->kernel) - 2;
    scenario->storage.records = scenario->records;
    scenario->storage.record_capacity = sizeof(scenario->records) / sizeof(scenario->records[0]);
    scenario->storage.bytes = scenario->bytes;
    scenario->storage.byte_capacity = sizeof(scenario->bytes);
    scenario->config.kernel.max_steps = 8;
    scenario->config.kernel.max_actions = MU_FAKE_ACTIONS;
    scenario->config.kernel.action_bytes = 64;
    scenario->config.cancel.requested = mu_fake_cancelled;
    scenario->config.cancel.context = &scenario->fixture;
    scenario->config.authorize = mu_fake_authorize;
}

static void run(scenario_t *scenario)
{
    size_t i;
    CHECK(mu_host_run(&scenario->config, &scenario->model, &scenario->tools,
                      &scenario->storage, task(), &scenario->result) == MU_OK);
    CHECK(scenario->kernel[0] == 0xa5);
    CHECK(scenario->kernel[sizeof(scenario->kernel) - 1] == 0xa5);
    for (i = scenario->storage.byte_capacity; i < sizeof(scenario->bytes); ++i)
        CHECK(scenario->bytes[i] == 0);
    for (i = scenario->storage.record_capacity; i < 32; ++i) {
        CHECK(scenario->records[i].kind == MU_RECORD_USER);
        CHECK(scenario->records[i].request_id == 0);
        CHECK(scenario->records[i].data.user.size == 0);
        CHECK(scenario->records[i].data.user.data == NULL);
    }
}

static void finish(scenario_t *scenario, mu_finish_reason_t reason)
{
    CHECK(scenario->result.kind == MU_HOST_KERNEL_FINISH);
    CHECK(scenario->result.error == MU_HOST_NO_ERROR);
    CHECK(scenario->result.has_finish);
    CHECK(scenario->result.finish == reason);
    CHECK(scenario->result.unclosed_model == NULL && scenario->result.unclosed_tool == NULL);
    CHECK(scenario->fixture.model_stats.opened == scenario->fixture.model_stats.closed);
    CHECK(scenario->fixture.tool_stats.opened == scenario->fixture.tool_stats.closed);
}

static void failure(scenario_t *scenario, mu_host_error_t error, mu_status_t state)
{
    mu_status_t actual;
    CHECK(scenario->result.kind == MU_HOST_FAILURE);
    CHECK(scenario->result.error == error);
    CHECK(!scenario->result.has_finish);
    CHECK(mu_get_status(scenario->storage.kernel, scenario->storage.kernel_size, &actual) == MU_OK);
    CHECK(actual == state);
    CHECK(scenario->fixture.model_stats.opened == scenario->fixture.model_stats.closed);
    CHECK(scenario->fixture.tool_stats.opened == scenario->fixture.tool_stats.closed);
}

static void text(mu_bytes_t value, const char *expected)
{
    CHECK(value.size == strlen(expected));
    CHECK(value.size == 0 || memcmp(value.data, expected, value.size) == 0);
}

static void answer(scenario_t *scenario, const char *expected)
{
    const mu_record_t *last;
    CHECK(scenario->result.context.count != 0);
    last = &scenario->result.context.records[scenario->result.context.count - 1];
    CHECK(last->kind == MU_RECORD_DECISION);
    CHECK(last->data.decision.kind == MU_DECISION_COMPLETE);
    text(last->data.decision.text, expected);
}

static void test_observation_changes_answer(void)
{
    scenario_t scenario;
    const int values[] = { 7, 9 };
    const char *expected[] = { "8", "10" };
    size_t i;
    for (i = 0; i < 2; ++i) {
        initialize(&scenario, values[i]);
        scenario.config.kernel.max_steps = 3;
        run(&scenario);
        finish(&scenario, MU_COMPLETED);
        answer(&scenario, expected[i]);
        CHECK(scenario.result.context.count == 5);
        CHECK(scenario.result.pending.count == 0);
        CHECK(scenario.fixture.model_stats.prepared == 2);
        CHECK(scenario.fixture.model_stats.committed == 2);
        CHECK(scenario.fixture.model_stats.discarded == 0);
        CHECK(scenario.fixture.tool_stats.executed == 1);
        CHECK(scenario.fixture.model_stats.ids[0] == 1 && scenario.fixture.model_stats.ids[1] == 3);
        CHECK(scenario.fixture.tool_stats.ids[0] == 2);
        CHECK(scenario.records[0].kind == MU_RECORD_USER && scenario.records[0].request_id == 0);
        CHECK(scenario.records[1].kind == MU_RECORD_DECISION && scenario.records[1].request_id == 1);
        CHECK(scenario.records[2].kind == MU_RECORD_ACTION && scenario.records[2].request_id == 1);
        text(scenario.records[2].data.action.name, "lookup");
        text(scenario.records[2].data.action.arguments, "{}");
        CHECK(scenario.records[3].kind == MU_RECORD_OBSERVATION && scenario.records[3].request_id == 2);
        CHECK(scenario.records[3].data.observation.action_id == 1);
        CHECK(scenario.records[3].data.observation.model_request_id == 1);
        CHECK(scenario.records[3].data.observation.status == MU_ACTION_OK);
        text(scenario.records[3].data.observation.output, i == 0 ? "7" : "9");
        CHECK(scenario.records[4].request_id == 3);
    }
}

static void test_direct_serial_and_external_failures(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.fixture.direct = 1;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "direct answer");
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.actions = 2;
    scenario.model = mu_fake_model(&scenario.fixture);
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "15");
    CHECK(scenario.result.context.count == 7);
    CHECK(scenario.fixture.tool_stats.executed == 2);
    CHECK(scenario.fixture.tool_stats.ids[0] == 2 && scenario.fixture.tool_stats.ids[1] == 3);
    CHECK(scenario.fixture.model_stats.ids[1] == 4);
    initialize(&scenario, 7);
    scenario.fixture.tool_failure = 1;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "tool failed");
    CHECK(scenario.records[3].data.observation.status == MU_ACTION_ERROR);
    CHECK(scenario.fixture.tool_stats.executed == 1);
    initialize(&scenario, 7);
    scenario.fixture.model_failure = 1;
    run(&scenario);
    finish(&scenario, MU_MODEL_FAILURE);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    text(scenario.records[1].data.decision.text, "model failed");
    initialize(&scenario, 7);
    scenario.fixture.refuse = 1;
    run(&scenario);
    finish(&scenario, MU_REFUSED);
    CHECK(scenario.fixture.tool_stats.executed == 0);
}

static int deny_counted(void *context, const mu_action_t *action)
{
    size_t *calls = context;
    ++*calls;
    CHECK(action->arguments.size == 2 && memcmp(action->arguments.data, "{}", 2) == 0);
    return 0;
}

static int cancel_approval(void *context, const mu_action_t *action)
{
    mu_fake_fixture_t *fixture = context;
    (void)action;
    fixture->cancel = 1;
    return 1;
}

static void test_authorization_and_validation(void)
{
    scenario_t scenario;
    size_t authorizations = 0;
    initialize(&scenario, 7);
    scenario.config.authorize = NULL;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "tool denied");
    CHECK(scenario.fixture.tool_stats.validated == 1);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    CHECK(scenario.records[3].data.observation.status == MU_ACTION_DENIED);
    initialize(&scenario, 7);
    scenario.fixture.invalid_arguments = 1;
    scenario.config.authorize = deny_counted;
    scenario.config.authorization_context = &authorizations;
    run(&scenario);
    CHECK(authorizations == 0);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "tool failed");
    CHECK(scenario.fixture.tool_stats.validated == 1);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.unknown_tool = 1;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "tool failed");
    CHECK(scenario.fixture.tool_stats.validated == 0);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.config.authorize = deny_counted;
    scenario.config.authorization_context = &authorizations;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "tool denied");
    CHECK(authorizations == 1 && scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.config.authorize = cancel_approval;
    scenario.config.authorization_context = &scenario.fixture;
    run(&scenario);
    finish(&scenario, MU_CANCELLED);
    CHECK(scenario.fixture.tool_stats.executed == 0);
}

static void test_reservation_failures(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.storage.record_capacity = 0;
    scenario.storage.records = NULL;
    run(&scenario);
    failure(&scenario, MU_HOST_CAPACITY, MU_WAITING);
    CHECK(scenario.fixture.model_stats.opened == 0);
    CHECK(scenario.result.context.count == 0);
    initialize(&scenario, 7);
    scenario.storage.record_capacity = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_CAPACITY, MU_WAITING);
    CHECK(scenario.fixture.model_stats.prepared == 0);
    CHECK(scenario.result.context.count == 1);
    initialize(&scenario, 7);
    scenario.storage.record_capacity = 3;
    run(&scenario);
    failure(&scenario, MU_HOST_CAPACITY, MU_WAITING);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    CHECK(scenario.fixture.tool_stats.validated == 0);
    CHECK(scenario.result.context.count == 3);
    CHECK(scenario.result.request_id == 2);
    CHECK(scenario.result.stage == MU_HOST_STAGE_TOOL);
    initialize(&scenario, 7);
    scenario.model.max_bytes = 8;
    scenario.storage.byte_capacity = 9;
    run(&scenario);
    failure(&scenario, MU_HOST_CAPACITY, MU_WAITING);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.storage.byte_capacity = 0;
    scenario.storage.bytes = NULL;
    run(&scenario);
    failure(&scenario, MU_HOST_CAPACITY, MU_WAITING);
}

static void test_mismatches_and_commit_failures(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.fixture.wrong_model_id = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_KERNEL_REJECTED, MU_WAITING);
    CHECK(scenario.result.kernel_error == MU_REQUEST_MISMATCH);
    CHECK(scenario.result.context.count == 1 && scenario.result.pending.count == 2);
    CHECK(scenario.result.stage == MU_HOST_STAGE_MODEL);
    CHECK(scenario.fixture.model_stats.committed == 0 && scenario.fixture.model_stats.discarded == 1);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.wrong_tool_id = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_KERNEL_REJECTED, MU_WAITING);
    CHECK(scenario.result.kernel_error == MU_REQUEST_MISMATCH);
    CHECK(scenario.fixture.tool_stats.executed == 1);
    CHECK(scenario.fixture.model_stats.prepared == 1);
    CHECK(scenario.result.tool_executed && scenario.result.request_id == 2);
    CHECK(scenario.result.context.count == 3 && scenario.result.pending.count == 1);
    CHECK(scenario.result.pending.records[0].request_id == 0);
    text(scenario.result.pending.records[0].data.observation.output, "7");
    initialize(&scenario, 7);
    scenario.fixture.commit_failure = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_COMMIT, MU_READY);
    CHECK(scenario.result.context.count == 1 && scenario.result.pending.count == 2);
    CHECK(scenario.fixture.model_stats.committed == 0 && scenario.fixture.model_stats.discarded == 1);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.commit_failure = 2;
    run(&scenario);
    failure(&scenario, MU_HOST_COMMIT, MU_READY);
    CHECK(scenario.fixture.model_stats.prepared == 2 && scenario.fixture.model_stats.committed == 1);
    CHECK(scenario.fixture.model_stats.discarded == 1);
    CHECK(scenario.fixture.tool_stats.executed == 1);
    CHECK(scenario.result.context.count == 4 && scenario.result.pending.count == 1);
    text(scenario.records[3].data.observation.output, "7");
    text(scenario.result.pending.records[0].data.decision.text, "8");
}

static void test_cancellation(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.fixture.cancel = 1;
    run(&scenario);
    finish(&scenario, MU_CANCELLED);
    CHECK(scenario.fixture.model_stats.prepared == 0 && scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.cancel_prepare = 1;
    scenario.fixture.wrong_model_id = 1;
    run(&scenario);
    finish(&scenario, MU_CANCELLED);
    CHECK(scenario.fixture.model_stats.committed == 0 && scenario.fixture.model_stats.discarded == 1);
    CHECK(scenario.result.context.count == 1);
    initialize(&scenario, 7);
    scenario.fixture.cancel_commit = 1;
    run(&scenario);
    finish(&scenario, MU_CANCELLED);
    CHECK(scenario.result.context.count == 3);
    CHECK(scenario.fixture.tool_stats.executed == 0);
    initialize(&scenario, 7);
    scenario.fixture.cancel_execute = 1;
    scenario.fixture.wrong_tool_id = 1;
    run(&scenario);
    finish(&scenario, MU_CANCELLED);
    CHECK(scenario.fixture.tool_stats.executed == 1 && scenario.fixture.model_stats.prepared == 1);
    CHECK(scenario.result.context.count == 3 && scenario.result.pending.count == 1);
    CHECK(scenario.result.tool_executed);
    text(scenario.result.pending.records[0].data.observation.output, "7");
    initialize(&scenario, 7);
    scenario.fixture.direct = 1;
    scenario.fixture.cancel_commit = 1;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "direct answer");
    CHECK(scenario.fixture.cancel);
}

static void test_kernel_limits(void)
{
    scenario_t scenario;
    size_t steps;
    for (steps = 0; steps < 3; ++steps) {
        initialize(&scenario, 7);
        scenario.config.kernel.max_steps = steps;
        run(&scenario);
        finish(&scenario, MU_BUDGET_EXHAUSTED);
        CHECK(scenario.fixture.model_stats.prepared == (steps == 0 ? 0u : 1u));
        CHECK(scenario.fixture.tool_stats.executed == (steps < 2 ? 0u : 1u));
    }
    initialize(&scenario, 7);
    scenario.config.kernel.max_actions = 0;
    run(&scenario);
    finish(&scenario, MU_CAPACITY_EXHAUSTED);
    CHECK(scenario.fixture.tool_stats.executed == 0 && scenario.fixture.model_stats.committed == 1);
    initialize(&scenario, 7);
    scenario.config.kernel.action_bytes = 7;
    run(&scenario);
    finish(&scenario, MU_CAPACITY_EXHAUSTED);
    CHECK(scenario.fixture.tool_stats.executed == 0);
}

static void test_adapter_and_initialization_failures(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.fixture.oversize_model = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_ADAPTER, MU_WAITING);
    CHECK(scenario.fixture.model_stats.discarded == 1 && scenario.fixture.model_stats.committed == 0);
    CHECK(scenario.result.context.count == 1);
    initialize(&scenario, 7);
    scenario.fixture.oversize_tool = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_ADAPTER, MU_WAITING);
    CHECK(scenario.result.tool_executed && scenario.result.request_id == 2);
    CHECK(scenario.result.observation_missing && scenario.result.stage == MU_HOST_STAGE_TOOL);
    CHECK(scenario.fixture.tool_stats.executed == 1);
    initialize(&scenario, 7);
    scenario.fixture.prepare_failure = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_ADAPTER, MU_WAITING);
    CHECK(scenario.fixture.model_stats.discarded == 1);
    initialize(&scenario, 7);
    scenario.fixture.execute_failure = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_ADAPTER, MU_WAITING);
    CHECK(scenario.fixture.tool_stats.executed == 1 && scenario.fixture.model_stats.prepared == 1);
    CHECK(scenario.result.tool_executed);
    initialize(&scenario, 7);
    scenario.fixture.model_open_failure = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_INITIALIZATION, MU_READY);
    CHECK(scenario.fixture.model_stats.opened == 0 && scenario.fixture.tool_stats.opened == 0);
    initialize(&scenario, 7);
    scenario.fixture.tool_open_failure = 1;
    run(&scenario);
    failure(&scenario, MU_HOST_INITIALIZATION, MU_READY);
    CHECK(scenario.fixture.model_stats.closed == 1 && scenario.fixture.tool_stats.opened == 0);
    initialize(&scenario, 7);
    scenario.storage.kernel_size = 1;
    run(&scenario);
    CHECK(scenario.result.kind == MU_HOST_FAILURE && scenario.result.error == MU_HOST_INITIALIZATION);
    CHECK(scenario.result.kernel_error == MU_STORAGE_TOO_SMALL && !scenario.result.has_finish);
    CHECK(scenario.fixture.model_stats.opened == 0);
}

static void test_cleanup_ownership(void)
{
    scenario_t scenario;
    initialize(&scenario, 7);
    scenario.fixture.direct = 1;
    scenario.fixture.model_close_failure = 1;
    scenario.fixture.tool_close_failure = 1;
    run(&scenario);
    CHECK(scenario.result.kind == MU_HOST_FAILURE && scenario.result.error == MU_HOST_CLEANUP);
    CHECK(scenario.result.has_finish && scenario.result.finish == MU_COMPLETED);
    CHECK(scenario.result.unclosed_model != NULL && scenario.result.unclosed_tool != NULL);
    CHECK(scenario.fixture.model_stats.close_calls == 1 && scenario.fixture.model_stats.closed == 0);
    CHECK(scenario.fixture.tool_stats.close_calls == 1 && scenario.fixture.tool_stats.closed == 0);
    CHECK(scenario.model.close(scenario.result.unclosed_model) == 0);
    CHECK(scenario.tools.close(scenario.result.unclosed_tool) == 0);
    CHECK(scenario.fixture.model_stats.closed == 1 && scenario.fixture.tool_stats.closed == 1);
    CHECK(scenario.result.stage == MU_HOST_STAGE_CLEANUP);
    answer(&scenario, "direct answer");
    initialize(&scenario, 7);
    scenario.fixture.cancel_execute = 1;
    scenario.fixture.tool_close_failure = 1;
    run(&scenario);
    CHECK(scenario.result.kind == MU_HOST_FAILURE && scenario.result.error == MU_HOST_CLEANUP);
    CHECK(scenario.result.has_finish && scenario.result.finish == MU_CANCELLED);
    CHECK(scenario.result.pending.count == 1 && scenario.fixture.tool_stats.executed == 1);
    text(scenario.result.pending.records[0].data.observation.output, "7");
    CHECK(scenario.result.unclosed_tool != NULL);
    CHECK(scenario.tools.close(scenario.result.unclosed_tool) == 0);
    initialize(&scenario, 7);
    scenario.fixture.wrong_model_id = 1;
    scenario.fixture.model_close_failure = 1;
    run(&scenario);
    CHECK(scenario.result.kind == MU_HOST_FAILURE && !scenario.result.has_finish);
    CHECK(scenario.result.error == MU_HOST_KERNEL_REJECTED && scenario.result.stage == MU_HOST_STAGE_MODEL);
    CHECK(scenario.result.kernel_error == MU_REQUEST_MISMATCH);
    CHECK(scenario.result.unclosed_model != NULL && scenario.fixture.model_stats.close_calls == 1);
    CHECK(scenario.model.close(scenario.result.unclosed_model) == 0);
    text(scenario.result.pending.records[1].data.action.name, "lookup");
}

/* A successful return cannot substitute for a usable instance handle. */
static int open_without_state(void *configuration, void **state)
{
    size_t *calls = configuration;
    ++*calls;
    *state = NULL;
    return 0;
}

static void test_open_requires_nonnull_state(void)
{
    scenario_t scenario;
    size_t calls = 0;
    initialize(&scenario, 7);
    scenario.model.configuration = &calls;
    scenario.model.open = open_without_state;
    run(&scenario);
    failure(&scenario, MU_HOST_INITIALIZATION, MU_READY);
    CHECK(scenario.result.stage == MU_HOST_STAGE_MODEL);
    CHECK(calls == 1 && scenario.result.request_id == 0);
    CHECK(scenario.fixture.model_stats.prepared == 0 && scenario.fixture.tool_stats.opened == 0);
    CHECK(scenario.fixture.model_stats.close_calls == 0);
    CHECK(scenario.result.unclosed_model == NULL && scenario.result.unclosed_tool == NULL);

    initialize(&scenario, 7);
    calls = 0;
    scenario.tools.configuration = &calls;
    scenario.tools.open = open_without_state;
    run(&scenario);
    failure(&scenario, MU_HOST_INITIALIZATION, MU_READY);
    CHECK(scenario.result.stage == MU_HOST_STAGE_TOOL);
    CHECK(calls == 1 && scenario.result.request_id == 0);
    CHECK(scenario.fixture.model_stats.prepared == 0 && scenario.fixture.tool_stats.executed == 0);
    CHECK(scenario.fixture.model_stats.close_calls == 1 && scenario.fixture.tool_stats.close_calls == 0);
    CHECK(scenario.result.unclosed_model == NULL && scenario.result.unclosed_tool == NULL);
}

typedef struct {
    mu_model_adapter_t delegate;
    size_t polls;
    size_t preparations;
} poll_probe_t;

static int counted_query(void *context)
{
    poll_probe_t *probe = context;
    ++probe->polls;
    return 0;
}

static int prepare_with_repeated_queries(void *state, const mu_model_input_t *context,
                                         const mu_tool_spec_t *tools, size_t tool_count,
                                         const mu_request_t *request, const mu_cancel_t *cancel,
                                         mu_model_output_t *output)
{
    poll_probe_t *probe = cancel->context;
    size_t before = probe->polls;
    /* An adapter may poll repeatedly within a single request; these are not
     * repeated model executions. Use the real Host and the original adapter.
     */
    CHECK(cancel->requested(cancel->context) == 0);
    CHECK(cancel->requested(cancel->context) == 0);
    CHECK(probe->polls == before + 2);
    ++probe->preparations;
    return probe->delegate.prepare(state, context, tools, tool_count, request, cancel, output);
}

static void test_repeated_queries_without_reexecution(void)
{
    scenario_t scenario;
    poll_probe_t probe = {0};
    initialize(&scenario, 7);
    probe.delegate = scenario.model;
    scenario.model.prepare = prepare_with_repeated_queries;
    scenario.config.cancel.requested = counted_query;
    scenario.config.cancel.context = &probe;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "8");
    CHECK(probe.preparations == 2 && probe.polls > 2 * probe.preparations);
    CHECK(scenario.fixture.model_stats.prepared == 2 && scenario.fixture.model_stats.committed == 2);
    CHECK(scenario.fixture.model_stats.ids[0] == 1 && scenario.fixture.model_stats.ids[1] == 3);
    CHECK(scenario.fixture.tool_stats.executed == 1 && scenario.fixture.tool_stats.ids[0] == 2);
}

static void test_invalid_top_level_arguments(void)
{
    scenario_t scenario;
    unsigned char before[sizeof(mu_host_result_t)];
    initialize(&scenario, 7);
    memset(&scenario.result, 0xcc, sizeof(scenario.result));
    memcpy(before, &scenario.result, sizeof(before));
    CHECK(mu_host_run(NULL, &scenario.model, &scenario.tools, &scenario.storage, task(),
                      &scenario.result) == MU_INVALID_ARGUMENT);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
    CHECK(scenario.kernel[1] == 0xa5 && scenario.fixture.model_stats.opened == 0);
    scenario.model.max_actions = (size_t)-1;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      task(), &scenario.result) == MU_SIZE_OVERFLOW);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
    CHECK(scenario.kernel[1] == 0xa5 && scenario.fixture.model_stats.opened == 0);
}

int main(void)
{
    test_observation_changes_answer();
    test_direct_serial_and_external_failures();
    test_authorization_and_validation();
    test_reservation_failures();
    test_mismatches_and_commit_failures();
    test_cancellation();
    test_kernel_limits();
    test_adapter_and_initialization_failures();
    test_cleanup_ownership();
    test_open_requires_nonnull_state();
    test_repeated_queries_without_reexecution();
    test_invalid_top_level_arguments();
    puts("host: all checks passed");
    return 0;
}
