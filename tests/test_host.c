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
    /* Declarations can be empty. Only the policy can grant execution. */
    initialize(&scenario, 7);
    scenario.tools.hidden_count = scenario.tools.tool_count;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "8");
    CHECK(scenario.fixture.model_stats.advertised == 0 && scenario.fixture.tool_stats.executed == 1);
    initialize(&scenario, 7);
    scenario.tools.summary_only_count = scenario.tools.tool_count;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    answer(&scenario, "8");
    CHECK(scenario.fixture.model_stats.advertised == 0);
    CHECK(scenario.fixture.tool_stats.validated == 1 && scenario.fixture.tool_stats.executed == 1);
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
    scenario.tools.hidden_count = scenario.tools.tool_count + 1;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      task(), &scenario.result) == MU_INVALID_ARGUMENT);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
    CHECK(scenario.kernel[1] == 0xa5 && scenario.fixture.model_stats.opened == 0);
    /* The two suffixes cannot overlap, even for overflowing input counts. */
    scenario.tools.hidden_count = scenario.tools.tool_count;
    scenario.tools.summary_only_count = (size_t)-1;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      task(), &scenario.result) == MU_INVALID_ARGUMENT);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
    CHECK(scenario.kernel[1] == 0xa5 && scenario.fixture.model_stats.opened == 0);
    scenario.tools.hidden_count = scenario.tools.summary_only_count = 0;
    scenario.model.max_actions = (size_t)-1;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      task(), &scenario.result) == MU_SIZE_OVERFLOW);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
    CHECK(scenario.kernel[1] == 0xa5 && scenario.fixture.model_stats.opened == 0);
}

/* The observer snapshots borrowed data during delivery. Comparing those copies
 * with the returned history detects missing, duplicated or premature records.
 */
typedef struct {
    scenario_t *scenario;
    size_t calls, count, bytes_used;
    size_t batch_sizes[8], commits[8];
    size_t fail_on, cancel_on;
    mu_record_t records[32];
    unsigned char bytes[1024];
} observer_t;

static mu_bytes_t snapshot_span(observer_t *observer, mu_bytes_t span)
{
    mu_bytes_t copy = {NULL, 0};
    CHECK(span.size <= sizeof(observer->bytes) - observer->bytes_used);
    if (span.size != 0) {
        copy.data = observer->bytes + observer->bytes_used;
        copy.size = span.size;
        memcpy(observer->bytes + observer->bytes_used, span.data, span.size);
        observer->bytes_used += span.size;
    }
    return copy;
}

static int observe_records(void *context, const mu_context_t *records)
{
    observer_t *observer = context;
    const mu_fake_fixture_t *fixture = &observer->scenario->fixture;
    mu_status_t status;
    size_t i;
    /* Read-only test instrumentation verifies acceptance precedes delivery,
     * including the USER notification before any model callback exists.
     */
    CHECK(mu_get_status(observer->scenario->storage.kernel,
                        observer->scenario->storage.kernel_size, &status) == MU_OK);
    CHECK(status == MU_READY);
    CHECK(records != NULL && records->records != NULL && records->count != 0);
    CHECK(observer->calls < 8 && records->count <= 32 - observer->count);
    observer->batch_sizes[observer->calls] = records->count;
    observer->commits[observer->calls] = fixture->model_stats.committed;
    ++observer->calls;
    for (i = 0; i < records->count; ++i) {
        mu_record_t *copy = &observer->records[observer->count++];
        *copy = records->records[i];
        switch (copy->kind) {
        case MU_RECORD_USER:
            CHECK(observer->count == 1 && fixture->model_stats.prepared == 0);
            copy->data.user = snapshot_span(observer, copy->data.user);
            break;
        case MU_RECORD_DECISION:
            /* Fake increments its commit count only on successful commit. */
            CHECK(fixture->model_stats.committed == fixture->model_stats.prepared);
            CHECK(fixture->model_stats.committed != 0);
            copy->data.decision.text = snapshot_span(observer, copy->data.decision.text);
            break;
        case MU_RECORD_ACTION:
            copy->data.action.name = snapshot_span(observer, copy->data.action.name);
            copy->data.action.arguments = snapshot_span(observer, copy->data.action.arguments);
            break;
        case MU_RECORD_OBSERVATION:
            copy->data.observation.output = snapshot_span(observer, copy->data.observation.output);
            break;
        default: CHECK(0);
        }
    }
    if (observer->cancel_on == observer->calls) observer->scenario->fixture.cancel = 1;
    return observer->fail_on == observer->calls ? -1 : 0;
}

static void attach_observer(scenario_t *scenario, observer_t *observer)
{
    *observer = (observer_t){0};
    observer->scenario = scenario;
    scenario->config.observe = observe_records;
    scenario->config.observer_context = observer;
}

static void equal_span(mu_bytes_t a, mu_bytes_t b)
{
    CHECK(a.size == b.size);
    CHECK(a.size == 0 || memcmp(a.data, b.data, a.size) == 0);
}

static void check_observed(const observer_t *observer)
{
    const mu_context_t *history = &observer->scenario->result.context;
    size_t i;
    CHECK(observer->count == history->count);
    for (i = 0; i < history->count; ++i) {
        const mu_record_t *a = &observer->records[i], *b = &history->records[i];
        CHECK(a->kind == b->kind && a->request_id == b->request_id);
        switch (a->kind) {
        case MU_RECORD_USER: equal_span(a->data.user, b->data.user); break;
        case MU_RECORD_DECISION:
            CHECK(a->data.decision.kind == b->data.decision.kind);
            equal_span(a->data.decision.text, b->data.decision.text);
            break;
        case MU_RECORD_ACTION:
            CHECK(a->data.action.id == b->data.action.id);
            equal_span(a->data.action.name, b->data.action.name);
            equal_span(a->data.action.arguments, b->data.action.arguments);
            break;
        case MU_RECORD_OBSERVATION:
            CHECK(a->data.observation.model_request_id == b->data.observation.model_request_id);
            CHECK(a->data.observation.action_id == b->data.observation.action_id);
            CHECK(a->data.observation.status == b->data.observation.status);
            equal_span(a->data.observation.output, b->data.observation.output);
            break;
        default: CHECK(0);
        }
    }
}

static void test_observer_publication(void)
{
    scenario_t scenario;
    observer_t observer;
    size_t i;
    for (i = 0; i < 2; ++i) {
        initialize(&scenario, i == 0 ? 7 : 9);
        attach_observer(&scenario, &observer);
        run(&scenario);
        finish(&scenario, MU_COMPLETED);
        check_observed(&observer);
        answer(&scenario, i == 0 ? "8" : "10");
        CHECK(observer.calls == 4);
        CHECK(observer.batch_sizes[0] == 1 && observer.batch_sizes[1] == 2);
        CHECK(observer.batch_sizes[2] == 1 && observer.batch_sizes[3] == 1);
        CHECK(observer.commits[0] == 0 && observer.commits[1] == 1);
        CHECK(observer.commits[2] == 1 && observer.commits[3] == 2);
    }
    initialize(&scenario, 7);
    scenario.fixture.actions = 2;
    scenario.model = mu_fake_model(&scenario.fixture);
    attach_observer(&scenario, &observer);
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    check_observed(&observer);
    CHECK(observer.calls == 5 && observer.batch_sizes[1] == 3);
    CHECK(observer.records[2].kind == MU_RECORD_ACTION && observer.records[3].kind == MU_RECORD_ACTION);
    CHECK(scenario.fixture.tool_stats.executed == 2);
    answer(&scenario, "15");

    initialize(&scenario, 7);
    scenario.fixture.direct = 1;
    attach_observer(&scenario, &observer);
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      (mu_bytes_t){NULL, 0}, &scenario.result) == MU_OK);
    finish(&scenario, MU_COMPLETED);
    check_observed(&observer);
    CHECK(observer.calls == 2 && observer.records[0].data.user.size == 0);
    answer(&scenario, "direct answer");

    /* NULL is a real opt-out even with a non-NULL context. Existing tests also
     * retain the unobserved path, rather than globally enabling observation.
     */
    initialize(&scenario, 7);
    attach_observer(&scenario, &observer);
    scenario.config.observe = NULL;
    run(&scenario);
    finish(&scenario, MU_COMPLETED);
    CHECK(observer.calls == 0);
}

static void test_observer_external_outcomes(void)
{
    scenario_t scenario;
    observer_t observer;
    size_t i;
    for (i = 0; i < 8; ++i) {
        initialize(&scenario, 7);
        if (i == 0) scenario.config.authorize = NULL;
        if (i == 1) scenario.fixture.invalid_arguments = 1;
        if (i == 2) scenario.fixture.tool_failure = 1;
        if (i == 3) scenario.fixture.model_failure = 1;
        if (i == 4) scenario.fixture.refuse = 1;
        if (i == 5) scenario.config.kernel.max_actions = 0;
        if (i == 6) scenario.config.kernel.max_steps = 0;
        if (i == 7) scenario.config.kernel.max_steps = 1;
        attach_observer(&scenario, &observer);
        run(&scenario);
        finish(&scenario, i == 3 ? MU_MODEL_FAILURE : i == 4 ? MU_REFUSED :
                          i == 5 ? MU_CAPACITY_EXHAUSTED : i >= 6 ? MU_BUDGET_EXHAUSTED : MU_COMPLETED);
        check_observed(&observer);
        CHECK(observer.calls == (i < 3 ? 4u : i == 6 ? 1u : 2u));
        CHECK(scenario.fixture.tool_stats.executed == (i == 2 ? 1u : 0u));
    }
}

static void test_observer_excludes_pending(void)
{
    scenario_t scenario;
    observer_t observer;
    size_t i;
    for (i = 0; i < 11; ++i) {
        initialize(&scenario, 7);
        if (i == 0) scenario.fixture.wrong_model_id = 1;
        if (i == 1) scenario.fixture.commit_failure = 1;
        if (i == 2) scenario.fixture.prepare_failure = 1;
        if (i == 3) scenario.fixture.oversize_model = 1;
        if (i == 4) scenario.fixture.cancel_prepare = 1;
        if (i == 5) scenario.fixture.wrong_tool_id = 1;
        if (i == 6) scenario.fixture.cancel_execute = 1;
        if (i == 7) scenario.fixture.commit_failure = 2;
        if (i == 8) scenario.storage.record_capacity = 3;
        if (i == 9) scenario.storage.record_capacity = 0;
        if (i == 10) scenario.storage.kernel_size = 1;
        attach_observer(&scenario, &observer);
        run(&scenario);
        check_observed(&observer);
        CHECK(observer.calls == (i < 5 ? 1u : i == 7 ? 3u : i >= 9 ? 0u : 2u));
        if (i == 0 || i == 1 || i == 5 || i == 6 || i == 7)
            CHECK(scenario.result.pending.count != 0);
        CHECK(scenario.result.error != MU_HOST_OBSERVER);
    }
}

static void test_observer_failure_and_cancellation(void)
{
    scenario_t scenario;
    observer_t observer;
    size_t i;
    for (i = 1; i <= 4; ++i) {
        initialize(&scenario, 7);
        attach_observer(&scenario, &observer);
        observer.fail_on = i;
        run(&scenario);
        failure(&scenario, MU_HOST_OBSERVER, MU_READY);
        check_observed(&observer);
        CHECK(observer.calls == i && scenario.result.pending.count == 0);
        CHECK(scenario.result.stage == MU_HOST_STAGE_OBSERVER && scenario.result.kernel_error == MU_OK);
        CHECK(scenario.result.request_id == i - 1);
        CHECK(scenario.fixture.model_stats.prepared == (i == 1 ? 0u : i == 4 ? 2u : 1u));
        CHECK(scenario.fixture.tool_stats.executed == (i >= 3 ? 1u : 0u));
        CHECK(scenario.result.tool_executed == (i == 3));
        CHECK(!scenario.result.observation_missing);
        CHECK(scenario.fixture.model_stats.discarded == 0);
        if (i == 1) CHECK(scenario.fixture.model_stats.opened == 0);

        initialize(&scenario, 7);
        attach_observer(&scenario, &observer);
        observer.cancel_on = i;
        run(&scenario);
        finish(&scenario, i == 4 ? MU_COMPLETED : MU_CANCELLED);
        check_observed(&observer);
        CHECK(observer.calls == i && scenario.result.pending.count == 0);
        CHECK(scenario.fixture.tool_stats.executed == (i >= 3 ? 1u : 0u));
    }
    /* A cancellation raised inside private commit cannot suppress publication. */
    for (i = 0; i < 2; ++i) {
        initialize(&scenario, 7);
        scenario.fixture.cancel_commit = 1;
        scenario.fixture.direct = (int)i;
        attach_observer(&scenario, &observer);
        run(&scenario);
        finish(&scenario, i == 0 ? MU_CANCELLED : MU_COMPLETED);
        check_observed(&observer);
        CHECK(observer.calls == 2 && scenario.fixture.model_stats.committed == 1);
        CHECK(scenario.fixture.tool_stats.executed == 0);
    }
    /* An observer fault remains the first failure even when cleanup fails. */
    initialize(&scenario, 7);
    scenario.fixture.model_close_failure = 1;
    scenario.fixture.tool_close_failure = 1;
    attach_observer(&scenario, &observer);
    observer.fail_on = 3;
    run(&scenario);
    check_observed(&observer);
    CHECK(scenario.result.kind == MU_HOST_FAILURE && scenario.result.error == MU_HOST_OBSERVER);
    CHECK(scenario.result.stage == MU_HOST_STAGE_OBSERVER && !scenario.result.has_finish);
    CHECK(scenario.result.tool_executed && scenario.result.pending.count == 0);
    CHECK(scenario.result.unclosed_model != NULL && scenario.result.unclosed_tool != NULL);
    CHECK(scenario.fixture.model_stats.close_calls == 1 && scenario.fixture.tool_stats.close_calls == 1);
    CHECK(scenario.model.close(scenario.result.unclosed_model) == 0);
    CHECK(scenario.tools.close(scenario.result.unclosed_tool) == 0);

    /* Observed final text is not proof that cleanup or the overall run succeeded. */
    initialize(&scenario, 7);
    scenario.fixture.model_close_failure = 1;
    attach_observer(&scenario, &observer);
    run(&scenario);
    check_observed(&observer);
    CHECK(observer.calls == 4 && scenario.result.error == MU_HOST_CLEANUP);
    CHECK(scenario.result.has_finish && scenario.result.finish == MU_COMPLETED);
    CHECK(scenario.model.close(scenario.result.unclosed_model) == 0);
}

static void test_observer_not_called_on_api_rejection(void)
{
    scenario_t scenario;
    observer_t observer;
    unsigned char before[sizeof(mu_host_result_t)];
    initialize(&scenario, 7);
    attach_observer(&scenario, &observer);
    memset(&scenario.result, 0xcc, sizeof(scenario.result));
    memcpy(before, &scenario.result, sizeof(before));
    scenario.model.prepare = NULL;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
                      task(), &scenario.result) == MU_INVALID_ARGUMENT);
    CHECK(observer.calls == 0 && scenario.kernel[1] == 0xa5);
    CHECK(memcmp(before, &scenario.result, sizeof(before)) == 0);
}

typedef struct {
    scenario_t *scenario;
    mu_host_authorization_t outcome;
    size_t calls;
    int cancel;
} request_policy_t;
static mu_host_authorization_t request_policy(void *context, const mu_request_t *request)
{
    request_policy_t *policy = context;
    ++policy->calls;
    CHECK(request->kind == MU_ACTION_REQUEST && request->id == 2);
    CHECK(request->data.action.model_request_id == 1 && request->data.action.action.id == 1);
    text(request->data.action.action.name, "lookup");
    text(request->data.action.action.arguments, "{}");
    if (policy->cancel) policy->scenario->fixture.cancel = 1;
    return policy->outcome;
}
static int take_one(void *context)
{
    size_t *remaining = context;
    if (!*remaining) return 0;
    --*remaining;
    return 1;
}
static void test_shared_budget(void)
{
    scenario_t scenario;
    size_t quota;
    for (quota = 0; quota < 3; ++quota) {
        size_t remaining = quota;
        initialize(&scenario, 7);
        scenario.config.reserve_model = take_one;
        scenario.config.budget_context = &remaining;
        run(&scenario);
        if (quota == 2) finish(&scenario, MU_COMPLETED);
        else {
            failure(&scenario, MU_HOST_BUDGET, MU_WAITING);
            CHECK(scenario.result.stage == MU_HOST_STAGE_MODEL);
            CHECK(scenario.result.request_id == 1 + 2*quota && !scenario.result.pending.count);
        }
        CHECK(!remaining && scenario.fixture.model_stats.prepared == quota);
        CHECK(scenario.fixture.tool_stats.executed == (quota > 0 ? 1u : 0u));
    }
}
static void test_request_authorization(void)
{
    scenario_t scenario;
    request_policy_t policy;
    size_t i;
    for (i = 0; i < 5; ++i) {
        initialize(&scenario, 7);
        policy = (request_policy_t){&scenario, i == 0 ? MU_HOST_AUTH_ALLOW : i == 1 ? MU_HOST_AUTH_DENY :
            i == 2 ? MU_HOST_AUTH_ERROR : i == 3 ? (mu_host_authorization_t)99 : MU_HOST_AUTH_ALLOW, 0, i == 4};
        scenario.config.authorize = NULL;
        scenario.config.authorize_request = request_policy;
        scenario.config.authorization_context = &policy;
        run(&scenario);
        CHECK(policy.calls == 1 && scenario.fixture.tool_stats.executed == (i == 0 ? 1u : 0u));
        if (i == 2 || i == 3) {
            failure(&scenario, MU_HOST_AUTHORIZATION, MU_WAITING);
            CHECK(scenario.result.stage == MU_HOST_STAGE_AUTHORIZATION && scenario.result.request_id == 2);
            CHECK(scenario.result.pending.count == 0 && scenario.result.context.count == 3);
        } else {
            finish(&scenario, i == 4 ? MU_CANCELLED : MU_COMPLETED);
            if (i == 0) answer(&scenario, "8");
            if (i == 1) CHECK(scenario.records[3].data.observation.status == MU_ACTION_DENIED);
            if (i == 4) CHECK(scenario.result.pending.count == 0 && scenario.result.context.count == 3);
        }
    }
    initialize(&scenario, 7);
    scenario.config.authorize_request = request_policy;
    CHECK(mu_host_run(&scenario.config, &scenario.model, &scenario.tools, &scenario.storage,
        task(), &scenario.result) == MU_INVALID_ARGUMENT);
    CHECK(scenario.fixture.model_stats.opened == 0 && scenario.kernel[1] == 0xa5);
}

typedef struct {
    size_t published, tool_attempts, fail_on;
} journal_probe_t;

static int record_journal(void *context, const mu_journal_entry_t *entry)
{
    journal_probe_t *probe = context;
    if (entry->phase == MU_JOURNAL_ATTEMPT && entry->request->kind == MU_ACTION_REQUEST)
        ++probe->tool_attempts;
    if (entry->phase != MU_JOURNAL_PUBLISHED) return 0;
    CHECK(entry->first == probe->published);
    probe->published += entry->records.count;
    return probe->published == probe->fail_on;
}

typedef struct {
    scenario_t *scenario;
    mu_journal_phase_t phase;
    size_t request;
} journal_cancel_t;

static mu_bytes_t deny_guard(void *state, const mu_request_t *r, const mu_cancel_t *cancel)
{
    (void)state; (void)cancel;
    CHECK(r->id == 2 && r->data.action.model_request_id == 1);
    return (mu_bytes_t){(const unsigned char *)"unseen rule", 11};
}
static mu_bytes_t broken_guard(void *state, const mu_request_t *r, const mu_cancel_t *cancel)
{
    (void)state; (void)r; (void)cancel;
    return (mu_bytes_t){NULL, 1};
}
static void test_preconditions(void)
{
    scenario_t s;
    request_policy_t policy = {&s, MU_HOST_AUTH_ALLOW, 0, 0};
    journal_probe_t probe = {0};
    mu_host_journal_t journal = {.context=&probe, .write=record_journal};
    initialize(&s, 7);
    s.tools.guard = deny_guard;
    s.config.authorize = NULL; s.config.authorize_request = request_policy;
    s.config.authorization_context = &policy;
    s.config.journal = &journal;
    run(&s);
    finish(&s, MU_COMPLETED);
    CHECK(!policy.calls && !probe.tool_attempts && !s.fixture.tool_stats.executed);
    CHECK(s.records[3].data.observation.status == MU_ACTION_DENIED);
    text(s.records[3].data.observation.output, "unseen rule");
    initialize(&s, 7);
    s.tools.guard = broken_guard;
    run(&s);
    failure(&s, MU_HOST_ADAPTER, MU_WAITING);
    CHECK(!s.fixture.tool_stats.executed && s.result.context.count == 3);
}

static int cancel_on_write(void *context, const mu_journal_entry_t *entry)
{
    journal_cancel_t *probe = context;
    size_t id;
    if (entry->phase != probe->phase) return 0;
    if (entry->phase == MU_JOURNAL_ATTEMPT) {
        CHECK(entry->request && !entry->records.count);
        id = entry->request->id;
    } else {
        CHECK(!entry->request && entry->records.count);
        id = entry->records.records[0].request_id;
    }
    if (id == probe->request) probe->scenario->fixture.cancel = 1;
    return 0;
}

static void test_journal_cancellation(void)
{
    scenario_t s;
    journal_cancel_t probe = {&s, MU_JOURNAL_ATTEMPT, 0};
    mu_host_journal_t journal = {.context = &probe, .write = cancel_on_write};
    size_t i;
    /* ATTEMPT cancellation prevents dispatch. OBSERVED preserves diagnostics
     * but cannot commit a model candidate or publish an executed result. */
    for (i = 0; i < 4; ++i) {
        int model = i < 2, observed = i % 2 != 0;
        initialize(&s, 7);
        probe.request = model ? 1u : 2u;
        probe.phase = observed ? MU_JOURNAL_OBSERVED : MU_JOURNAL_ATTEMPT;
        s.config.journal = &journal;
        run(&s);
        finish(&s, MU_CANCELLED);
        CHECK(s.result.request_id == probe.request && s.result.context.count == (model ? 1u : 3u));
        CHECK(s.result.pending.count == (observed ? (model ? 2u : 1u) : 0u));
        CHECK(s.fixture.model_stats.prepared == (!model || observed ? 1u : 0u));
        CHECK(s.fixture.model_stats.discarded == (model && observed ? 1u : 0u));
        CHECK(s.fixture.model_stats.committed == (model ? 0u : 1u));
        CHECK(s.fixture.tool_stats.executed == (!model && observed ? 1u : 0u));
    }
}

static void test_publication_channels(void)
{
    scenario_t s;
    mu_host_session_t session = {0};
    journal_probe_t probe = {0};
    mu_host_journal_t journal = {.context = &probe, .write = record_journal};
    observer_t observer;
    request_policy_t policy;
    size_t i;
    for (i = 0; i < 4; ++i) {
        initialize(&s, 7);
        attach_observer(&s, &observer);
        policy = (request_policy_t){&s, i == 0 ? MU_HOST_AUTH_DENY : MU_HOST_AUTH_ALLOW, 0, 0};
        s.config.authorize = NULL;
        s.config.authorize_request = request_policy;
        s.config.authorization_context = &policy;
        s.config.journal = &journal;
        probe = (journal_probe_t){.fail_on = i >= 2 ? 4u : 0u};
        observer.fail_on = i == 1 || i == 3 ? 3u : 0u;
        run(&s);
        check_observed(&observer);
        CHECK(policy.calls == 1 && probe.published == observer.count);
        CHECK(probe.tool_attempts == (i == 0 ? 0u : 1u));
        CHECK(s.fixture.tool_stats.executed == probe.tool_attempts);
        if (!i) finish(&s, MU_COMPLETED);
        else {
            failure(&s, i == 1 ? MU_HOST_OBSERVER : MU_HOST_JOURNAL, MU_READY);
            CHECK(s.result.stage == (i == 1 ? MU_HOST_STAGE_OBSERVER : MU_HOST_STAGE_TOOL));
            CHECK(observer.count == 4 && s.fixture.model_stats.prepared == 1);
        }
    }
    /* A one-task journal cannot encode multiple USERs or reused request IDs. */
    initialize(&s, 7);
    s.config.journal = &journal;
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_session_ready(&session) && mu_host_session_context(&session).count == 0);
    CHECK(s.fixture.model_stats.opened == 0 && s.kernel[1] == 0xa5);
    CHECK(mu_host_session_close(&session) == 0);
}

typedef struct {
    scenario_t *run;
    mu_bytes_t note;
    unsigned offered, published;
    int cancel_offer, cancel_publish, fail_publish;
} steering_t;
static mu_bytes_t steer(void *context, size_t request_id)
{
    steering_t *s = context;
    CHECK(!s->offered++ && request_id == 4);
    CHECK(s->run->fixture.model_stats.prepared == 1);
    CHECK(s->run->fixture.tool_stats.executed == 2);
    if (s->cancel_offer) s->run->fixture.cancel = 1;
    return s->note;
}
static int observe_steering(void *context, const mu_context_t *records)
{
    steering_t *s = context;
    const mu_record_t *r = records->records;
    if (r->kind != MU_RECORD_STEERING) return 0;
    CHECK(records->count == 1 && s->offered == 1 && !s->published++);
    CHECK(r->run_id == 1 && r->request_id == 4 && r->data.user.data != s->note.data);
    CHECK(s->run->fixture.model_stats.prepared == 1);
    text(r->data.user, "sum");
    if (s->cancel_publish) s->run->fixture.cancel = 1;
    return s->fail_publish;
}
static void test_steering(void)
{
    enum { SUM, OTHER_VALUE, EMPTY, FINAL, STEPS, BEFORE, AFTER, FAIL, BASE, RECORDS, BYTES, INVALID, OVERFLOW };
    int mode;
    for (mode = SUM; mode <= OVERFLOW; ++mode) {
        scenario_t s;
        mu_host_session_t session = {0};
        steering_t note = {0};
        int accepted = mode == SUM || mode == OTHER_VALUE || mode == AFTER || mode == FAIL;
        initialize(&s, mode == OTHER_VALUE ? 9 : 7);
        s.fixture.actions = 2; s.model = mu_fake_model(&s.fixture);
        note.run = &s; note.note = (mu_bytes_t){(const unsigned char *)"sum", 3};
        s.config.steer = steer; s.config.steering_context = &note;
        s.config.observe = observe_steering; s.config.observer_context = &note;
        if (mode == EMPTY) note.note = (mu_bytes_t){0};
        if (mode == FINAL) s.fixture.direct = 1;
        if (mode == STEPS) s.config.kernel.max_steps = 3;
        note.cancel_offer = mode == BEFORE; note.cancel_publish = mode == AFTER; note.fail_publish = mode == FAIL;
        /* Six facts precede model #4. Its three-record reservation must
         * coexist with the instruction, even for a smaller actual decision. */
        if (mode == BASE) s.storage.record_capacity = 8;
        if (mode == RECORDS) s.storage.record_capacity = 9;
        if (mode == BYTES) s.storage.byte_capacity = 1 + 2 * 8 + 2 + s.model.max_bytes;
        if (mode == INVALID) note.note.data = NULL;
        if (mode == OVERFLOW) note.note.size = (size_t)-1;
        CHECK(mu_host_run(&s.config, &s.model, &s.tools, &s.storage, task(), &s.result) == MU_INVALID_ARGUMENT);
        CHECK(!s.fixture.model_stats.opened && s.kernel[1] == 0xa5);
        CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
        CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
        CHECK(note.offered == (unsigned)(mode != FINAL && mode != STEPS && mode != BASE));
        if (mode == BASE) CHECK(s.result.request_id == 4 && s.result.context.count == 6);
        CHECK(note.published == (unsigned)accepted && !s.result.pending.count);
        CHECK(s.fixture.model_stats.prepared == (mode <= EMPTY ? 2u : 1u));
        CHECK(s.fixture.tool_stats.executed == (mode == FINAL ? 0u : 2u));
        if (mode <= FINAL)
            answer(&s, mode == SUM ? "14" : mode == OTHER_VALUE ? "18" : mode == EMPTY ? "15" : "direct answer");
        if (accepted) {
            CHECK(s.records[4].kind == MU_RECORD_OBSERVATION && s.records[5].kind == MU_RECORD_OBSERVATION);
            CHECK(s.records[6].kind == MU_RECORD_STEERING && s.records[6].request_id == 4);
            CHECK(s.result.context.count == (mode <= OTHER_VALUE ? 8u : 7u));
        }
        CHECK(!mu_host_session_close(&session));
        if (mode <= FINAL) finish(&s, MU_COMPLETED);
        else if (mode == STEPS) finish(&s, MU_BUDGET_EXHAUSTED);
        else if (mode == BEFORE || mode == AFTER) finish(&s, MU_CANCELLED);
        else failure(&s, mode == FAIL ? MU_HOST_OBSERVER : mode == INVALID ? MU_HOST_ADAPTER : MU_HOST_CAPACITY, MU_WAITING);
    }
}
static mu_bytes_t repeat_once(void *context, size_t request_id)
{
    (void)context;
    CHECK(request_id == 3);
    return (mu_bytes_t){(const unsigned char *)"repeat", 6};
}
static mu_bytes_t after_second_result(void *context, size_t request_id)
{
    unsigned *calls = context;
    CHECK(request_id == (*calls % 2 ? 5u : 3u));
    ++*calls;
    if (request_id == 3) return (mu_bytes_t){0};
    return (mu_bytes_t){(const unsigned char *)"repeat", 6};
}
static void test_steering_per_run(void)
{
    scenario_t s;
    mu_host_session_t session = {0};
    mu_bytes_t twice = {(const unsigned char *)"twice", 5};
    unsigned calls = 0;
    size_t turn;
    initialize(&s, 7);
    s.config.steer = after_second_result;
    s.config.steering_context = &calls;
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    for (turn = 1; turn <= 2; ++turn) {
        const mu_record_t *note = &s.records[12 * (turn - 1) + 7];
        CHECK(mu_host_session_run(&session, &s.config, &s.tools, twice, &s.result) == MU_OK);
        CHECK(calls == 2 * turn && s.fixture.tool_stats.executed == 3 * turn);
        CHECK(s.result.context.count == 12 * turn && note->kind == MU_RECORD_STEERING);
        CHECK(note->run_id == turn && note->request_id == 5);
        answer(&s, turn == 1 ? "22" : "43");
    }
    CHECK(!mu_host_session_close(&session));
    finish(&s, MU_COMPLETED);
}
static mu_host_authorization_t deny_repeat(void *context, const mu_request_t *request)
{
    unsigned *calls = context;
    CHECK(request->id == (*calls ? 4u : 2u));
    CHECK(request->data.action.model_request_id == request->id - 1 && request->data.action.action.id == 1);
    ++*calls;
    return *calls == 1 ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}
static void test_steering_does_not_authorize(void)
{
    scenario_t s;
    mu_host_session_t session = {0};
    unsigned calls = 0;
    initialize(&s, 7);
    s.config.steer = repeat_once;
    s.config.authorize = NULL;
    s.config.authorize_request = deny_repeat;
    s.config.authorization_context = &calls;
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(calls == 2 && s.fixture.tool_stats.executed == 1 && s.fixture.model_stats.prepared == 3);
    CHECK(s.result.context.count == 9 && s.records[4].kind == MU_RECORD_STEERING);
    CHECK(s.records[7].kind == MU_RECORD_OBSERVATION && s.records[7].data.observation.status == MU_ACTION_DENIED);
    answer(&s, "tool denied");
    CHECK(!mu_host_session_close(&session));
    finish(&s, MU_COMPLETED);
}
typedef struct {
    size_t records, turns, first_requests, attempts, results;
    int stop;
} session_log_t;

static int record_turn(void *context, size_t run, const mu_journal_entry_t *entry)
{
    session_log_t *log = context;
    CHECK(entry->stream == 0 && !entry->generation && entry->first == log->records);
    if (entry->phase == MU_JOURNAL_ATTEMPT) {
        CHECK(entry->request && !entry->records.count && entry->max_records);
        ++log->attempts;
        if (entry->request->id == 1) {
            CHECK(entry->request->kind == MU_MODEL_REQUEST);
            ++log->first_requests;
        }
        if (log->stop && entry->request->kind == MU_ACTION_REQUEST) return 1;
    } else {
        const mu_record_t *r = entry->records.records;
        CHECK(!entry->request && entry->records.count && r->run_id == run);
        if (entry->phase == MU_JOURNAL_OBSERVED) ++log->results;
        else {
            if (r->kind == MU_RECORD_USER) ++log->turns;
            log->records += entry->records.count;
        }
    }
    CHECK(run == log->turns);
    return 0;
}

static void test_logged_session(void)
{
    scenario_t s;
    session_log_t log = {0};
    mu_host_session_t session = {0};
    mu_turn_journal_t journal = {&log, NULL};
    initialize(&s, 7);
    CHECK(mu_host_session_init_logged(&session, &s.model, &s.storage, &journal) == MU_INVALID_ARGUMENT);
    journal.write = record_turn;
    CHECK(mu_host_session_init_logged(&session, &s.model, &s.storage, &journal) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(log.turns == 2 && log.first_requests == 2 && log.attempts == 4 && log.results == 4);
    CHECK(log.records == 7 && mu_host_session_ready(&session));
    answer(&s, "8");
    CHECK(!mu_host_session_close(&session));

    initialize(&s, 3);
    log = (session_log_t){.stop = 1};
    CHECK(mu_host_session_init_logged(&session, &s.model, &s.storage, &journal) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(s.result.error == MU_HOST_JOURNAL && !mu_host_session_ready(&session));
    CHECK(log.records == 3 && log.attempts == 2 && !s.fixture.tool_stats.executed);
    CHECK(!mu_host_session_close(&session));
}
static void test_sessions(void)
{
    scenario_t s;
    mu_host_session_t session = {0};
    mu_host_result_t previous;
    size_t i;
    initialize(&s, 7);
    s.config.user_attachment = task();
    CHECK(mu_host_run(&s.config, &s.model, &s.tools, &s.storage, task(), &s.result) == MU_INVALID_ARGUMENT);
    s.config.user_attachment = (mu_bytes_t){NULL, 1};
    CHECK(mu_host_session_init(NULL, &s.model, &s.storage) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_INVALID_STATE);
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_INVALID_STATE);
    CHECK(mu_host_session_ready(&session) && s.fixture.model_stats.opened == 0 && s.kernel[1] == 0xa5);
    CHECK(mu_host_session_run(&session, NULL, &s.tools, task(), &s.result) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_INVALID_ARGUMENT);
    s.config.user_attachment = (mu_bytes_t){0};
    CHECK(mu_host_session_context(&session).count == 0 && mu_host_session_ready(&session));
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(s.result.finish == MU_COMPLETED && s.result.context.count == 5 && mu_host_session_ready(&session));
    CHECK(s.fixture.model_stats.opened == 1 && s.fixture.model_stats.closed == 0);
    CHECK(s.fixture.tool_stats.opened == 1 && s.fixture.tool_stats.closed == 1);
    for (i = 0; i < 5; ++i) CHECK(s.records[i].run_id == 1);
    s.fixture.value = 99;
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(s.result.finish == MU_COMPLETED && s.result.context.count == 7);
    CHECK(s.records[5].kind == MU_RECORD_USER && s.records[5].run_id == 2);
    CHECK(s.records[6].run_id == 2 && s.records[6].request_id == 1);
    CHECK(s.records[6].data.decision.text.size == 1 && s.records[6].data.decision.text.data[0] == '8');
    CHECK(s.fixture.tool_stats.executed == 1 && s.fixture.model_stats.opened == 1);
    CHECK(s.fixture.tool_stats.opened == 2 && s.fixture.tool_stats.closed == 2);
    CHECK(mu_host_session_context(&session).count == 7);
    CHECK(mu_host_session_close(&session) == 0 && s.fixture.model_stats.closed == 1);
    CHECK(!mu_host_session_ready(&session) && mu_host_session_context(&session).count == 0);
    CHECK(mu_host_session_close(&session) == 0 && mu_host_session_close(NULL) == 0);
    /* Non-completion never fabricates the missing continuation or repeats work. */
    for (i = 0; i < 5; ++i) {
        size_t calls, actions;
        initialize(&s, 7);
        if (i == 0) s.fixture.cancel = 1;
        if (i == 1) s.fixture.refuse = 1;
        if (i == 2) s.fixture.model_failure = 1;
        if (i == 3) s.config.kernel.max_steps = 1;
        if (i == 4) s.storage.record_capacity = 1;
        CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
        CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
        CHECK(!mu_host_session_ready(&session));
        calls = s.fixture.model_stats.prepared; actions = s.fixture.tool_stats.executed;
        previous = s.result;
        CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_INVALID_STATE);
        CHECK(s.fixture.model_stats.prepared == calls && s.fixture.tool_stats.executed == actions);
        CHECK(s.result.context.count == previous.context.count && s.result.finish == previous.finish);
        CHECK(mu_host_session_close(&session) == 0);
    }
    initialize(&s, 7); s.fixture.direct = 1; s.storage.record_capacity = 3;
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK && mu_host_session_ready(&session));
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(s.result.error == MU_HOST_CAPACITY && !mu_host_session_ready(&session));
    CHECK(s.fixture.model_stats.prepared == 1 && mu_host_session_context(&session).count == 3);
    CHECK(mu_host_session_close(&session) == 0);
    initialize(&s, 7); s.fixture.direct = 1; s.fixture.model_close_failure = 1;
    CHECK(mu_host_session_init(&session, &s.model, &s.storage) == MU_OK);
    CHECK(mu_host_session_run(&session, &s.config, &s.tools, task(), &s.result) == MU_OK);
    CHECK(s.result.finish == MU_COMPLETED && s.fixture.model_stats.closed == 0);
    CHECK(mu_host_session_close(&session) != 0 && !mu_host_session_ready(&session));
    CHECK(mu_host_session_context(&session).count == 2);
    s.fixture.model_close_failure = 0;
    CHECK(mu_host_session_close(&session) == 0);
}

int main(void)
{
    test_logged_session();
    test_sessions();
    test_steering();
    test_steering_per_run();
    test_steering_does_not_authorize();
    test_journal_cancellation();
    test_publication_channels();
    test_request_authorization();
    test_shared_budget();
    test_preconditions();
    test_observer_publication();
    test_observer_external_outcomes();
    test_observer_excludes_pending();
    test_observer_failure_and_cancellation();
    test_observer_not_called_on_api_rejection();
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
