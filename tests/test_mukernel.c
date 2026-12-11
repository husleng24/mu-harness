#include "mu.h"
#include "check.h"

#include <string.h>

typedef struct {
    unsigned char memory[2049];
    unsigned char *arena;
    size_t size;
} kernel_t;

static mu_event_t event(mu_event_kind_t kind, size_t id)
{
    mu_event_t value = {0};
    value.kind = kind;
    value.request_id = id;
    return value;
}

static void initialize(kernel_t *kernel, size_t steps, size_t actions, size_t bytes)
{
    mu_config_t config = { steps, actions, bytes };
    memset(kernel->memory, 0xa5, sizeof(kernel->memory));
    kernel->arena = kernel->memory + 1;
    CHECK(mu_storage_size(&config, &kernel->size) == MU_OK);
    CHECK(kernel->size <= sizeof(kernel->memory) - 2);
    CHECK(mu_init(kernel->arena, kernel->size, &config) == MU_OK);
}

static void status(kernel_t *kernel, mu_status_t expected)
{
    mu_status_t actual;
    CHECK(mu_get_status(kernel->arena, kernel->size, &actual) == MU_OK);
    CHECK(actual == expected);
    CHECK(kernel->memory[0] == 0xa5);
    CHECK(kernel->memory[kernel->size + 1] == 0xa5);
}

static void feed(kernel_t *kernel, mu_event_t value)
{
    CHECK(mu_feed(kernel->arena, kernel->size, &value) == MU_OK);
}

static void rejected(kernel_t *kernel, mu_event_t value, mu_result_t expected)
{
    unsigned char before[sizeof(kernel->memory)];
    memcpy(before, kernel->memory, sizeof(before));
    CHECK(mu_feed(kernel->arena, kernel->size, &value) == expected);
    CHECK(memcmp(before, kernel->memory, sizeof(before)) == 0);
}

static mu_request_t take(kernel_t *kernel, mu_request_kind_t kind, size_t id)
{
    mu_request_t request;
    CHECK(mu_next(kernel->arena, kernel->size, &request) == MU_OK);
    CHECK(request.kind == kind);
    CHECK(request.id == id);
    return request;
}

static void no_request(kernel_t *kernel, mu_result_t expected)
{
    mu_request_t request;
    unsigned char before[sizeof(kernel->memory)], output[sizeof(request)];
    memset(&request, 0xcc, sizeof(request));
    memcpy(output, &request, sizeof(request));
    memcpy(before, kernel->memory, sizeof(before));
    CHECK(mu_next(kernel->arena, kernel->size, &request) == expected);
    CHECK(memcmp(before, kernel->memory, sizeof(before)) == 0);
    CHECK(memcmp(output, &request, sizeof(request)) == 0);
}

static void expect_finish(kernel_t *kernel, mu_finish_reason_t reason)
{
    mu_request_t request;
    status(kernel, MU_READY);
    rejected(kernel, event(MU_CANCEL, 0), MU_INVALID_STATE);
    rejected(kernel, event(MU_MODEL_RESULT, 1), MU_INVALID_STATE);
    rejected(kernel, event(MU_ACTION_RESULT, 2), MU_INVALID_STATE);
    request = take(kernel, MU_FINISH, 0);
    CHECK(request.data.finish == reason);
    status(kernel, reason == MU_COMPLETED || reason == MU_REFUSED || reason == MU_CANCELLED
                   ? MU_DONE : MU_ERROR);
    rejected(kernel, event(MU_USER_INPUT, 0), MU_INVALID_STATE);
    rejected(kernel, event(MU_CANCEL, 0), MU_INVALID_STATE);
    rejected(kernel, event(MU_MODEL_RESULT, 1), MU_INVALID_STATE);
    rejected(kernel, event(MU_ACTION_RESULT, 2), MU_INVALID_STATE);
    no_request(kernel, MU_INVALID_STATE);
}

static mu_action_t action(size_t id)
{
    mu_action_t value = { 0, { (const unsigned char *)"lookup", 6 },
                              { (const unsigned char *)"{}", 2 } };
    value.id = id;
    return value;
}

static mu_event_t decision(size_t id, const mu_action_t *actions, size_t count)
{
    mu_event_t value = event(MU_MODEL_RESULT, id);
    value.data.decision.kind = MU_DECISION_ACTIONS;
    value.data.decision.actions = actions;
    value.data.decision.count = count;
    return value;
}

static void start(kernel_t *kernel)
{
    feed(kernel, event(MU_USER_INPUT, 0));
    status(kernel, MU_READY);
    (void)take(kernel, MU_MODEL_REQUEST, 1);
    status(kernel, MU_WAITING);
}

static void test_direct_and_errors(void)
{
    kernel_t kernel;
    mu_event_t value;
    const mu_decision_kind_t kinds[] = { MU_DECISION_COMPLETE, MU_DECISION_REFUSE, MU_DECISION_FAILURE };
    const mu_finish_reason_t reasons[] = { MU_COMPLETED, MU_REFUSED, MU_MODEL_FAILURE };
    size_t i;
    for (i = 0; i < sizeof(kinds) / sizeof(kinds[0]); ++i) {
        initialize(&kernel, 1, 0, 0);
        status(&kernel, MU_WAITING);
        no_request(&kernel, MU_NO_REQUEST);
        rejected(&kernel, event(MU_CANCEL, 0), MU_INVALID_STATE);
        rejected(&kernel, event(MU_MODEL_RESULT, 1), MU_INVALID_STATE);
        rejected(&kernel, event(MU_USER_INPUT, 4), MU_INVALID_ARGUMENT);
        feed(&kernel, event(MU_USER_INPUT, 0));
        rejected(&kernel, event(MU_MODEL_RESULT, 1), MU_INVALID_STATE);
        (void)take(&kernel, MU_MODEL_REQUEST, 1);
        no_request(&kernel, MU_NO_REQUEST);
        rejected(&kernel, event(MU_USER_INPUT, 0), MU_INVALID_STATE);
        rejected(&kernel, event(MU_MODEL_RESULT, 9), MU_REQUEST_MISMATCH);
        rejected(&kernel, event(MU_ACTION_RESULT, 1), MU_INVALID_STATE);
        value = event(MU_MODEL_RESULT, 1);
        value.data.decision.kind = kinds[i];
        feed(&kernel, value);
        rejected(&kernel, value, MU_INVALID_STATE);
        expect_finish(&kernel, reasons[i]);
    }
}

static void test_serial_and_borrows(void)
{
    kernel_t kernel;
    mu_action_t actions[2] = { action(7), action(9) };
    mu_event_t value;
    mu_request_t request;
    unsigned char *name = malloc(6), *arguments = malloc(2);
    size_t i;
    CHECK(name != NULL && arguments != NULL);
    memcpy(name, "lookup", 6);
    memcpy(arguments, "{}", 2);
    actions[0].name.data = name;
    actions[0].arguments.data = arguments;
    initialize(&kernel, 4, 2, 16);
    start(&kernel);
    value = decision(1, actions, 2);
    feed(&kernel, value);
    memset(name, 'x', 6);
    free(name);
    free(arguments);
    memset(actions, 0, sizeof(actions));
    rejected(&kernel, value, MU_INVALID_STATE);
    for (i = 0; i < 2; ++i) {
        request = take(&kernel, MU_ACTION_REQUEST, i + 2);
        CHECK(request.data.action.model_request_id == 1);
        CHECK(request.data.action.action.id == (i == 0 ? 7u : 9u));
        CHECK(request.data.action.action.name.size == 6);
        CHECK(memcmp(request.data.action.action.name.data, "lookup", 6) == 0);
        CHECK(request.data.action.action.arguments.size == 2);
        CHECK(memcmp(request.data.action.action.arguments.data, "{}", 2) == 0);
        no_request(&kernel, MU_NO_REQUEST);
        rejected(&kernel, event(MU_ACTION_RESULT, 99), MU_REQUEST_MISMATCH);
        value = event(MU_ACTION_RESULT, request.id);
        value.data.action_status = i == 0 ? MU_ACTION_ERROR : MU_ACTION_DENIED;
        feed(&kernel, value);
        rejected(&kernel, value, MU_INVALID_STATE);
    }
    (void)take(&kernel, MU_MODEL_REQUEST, 4);
    rejected(&kernel, event(MU_ACTION_RESULT, 3), MU_INVALID_STATE);
    rejected(&kernel, decision(1, NULL, 0), MU_REQUEST_MISMATCH);
    value = event(MU_MODEL_RESULT, 4);
    value.data.decision.kind = MU_DECISION_COMPLETE;
    feed(&kernel, value);
    expect_finish(&kernel, MU_COMPLETED);
}

static void test_repeated_batches(void)
{
    kernel_t kernel;
    mu_action_t call = action(1);
    mu_event_t value;
    mu_request_t request;
    size_t round;
    initialize(&kernel, 5, 1, 8);
    start(&kernel);
    for (round = 0; round < 2; ++round) {
        if (round != 0) {
            call.name.data = (const unsigned char *)"next";
            call.name.size = 4;
            call.arguments.data = NULL;
            call.arguments.size = 0;
        }
        feed(&kernel, decision(round * 2 + 1, &call, 1));
        request = take(&kernel, MU_ACTION_REQUEST, round * 2 + 2);
        CHECK(request.data.action.model_request_id == round * 2 + 1);
        CHECK(request.data.action.action.id == 1);
        CHECK(request.data.action.action.name.size == call.name.size);
        CHECK(memcmp(request.data.action.action.name.data, call.name.data, call.name.size) == 0);
        CHECK(request.data.action.action.arguments.size == call.arguments.size);
        value = event(MU_ACTION_RESULT, request.id);
        value.data.action_status = MU_ACTION_OK;
        feed(&kernel, value);
        (void)take(&kernel, MU_MODEL_REQUEST, round * 2 + 3);
    }
    value = event(MU_MODEL_RESULT, 5);
    value.data.decision.kind = MU_DECISION_COMPLETE;
    feed(&kernel, value);
    expect_finish(&kernel, MU_COMPLETED);
}

static void test_cancellation(void)
{
    kernel_t kernel;
    mu_action_t actions[2] = { action(1), action(2) };
    size_t phase;
    for (phase = 0; phase < 4; ++phase) {
        initialize(&kernel, 5, 2, 16);
        feed(&kernel, event(MU_USER_INPUT, 0));
        if (phase >= 1) (void)take(&kernel, MU_MODEL_REQUEST, 1);
        if (phase >= 2) feed(&kernel, decision(1, actions, 2));
        if (phase >= 3) (void)take(&kernel, MU_ACTION_REQUEST, 2);
        rejected(&kernel, event(MU_CANCEL, 1), MU_INVALID_ARGUMENT);
        feed(&kernel, event(MU_CANCEL, 0));
        expect_finish(&kernel, MU_CANCELLED);
    }
}

static void test_budgets_and_capacity(void)
{
    kernel_t kernel;
    mu_action_t actions[2] = { action(1), action(2) };
    mu_event_t value;
    initialize(&kernel, 0, 0, 0);
    feed(&kernel, event(MU_USER_INPUT, 0));
    expect_finish(&kernel, MU_BUDGET_EXHAUSTED);
    initialize(&kernel, 1, 2, 16);
    start(&kernel);
    feed(&kernel, decision(1, actions, 2));
    expect_finish(&kernel, MU_BUDGET_EXHAUSTED);
    initialize(&kernel, 2, 2, 16);
    start(&kernel);
    feed(&kernel, decision(1, actions, 2));
    (void)take(&kernel, MU_ACTION_REQUEST, 2);
    value = event(MU_ACTION_RESULT, 2);
    value.data.action_status = MU_ACTION_OK;
    feed(&kernel, value);
    expect_finish(&kernel, MU_BUDGET_EXHAUSTED);
    initialize(&kernel, 3, 1, 16);
    start(&kernel);
    feed(&kernel, decision(1, actions, 2));
    expect_finish(&kernel, MU_CAPACITY_EXHAUSTED);
    initialize(&kernel, 3, 2, 15);
    start(&kernel);
    feed(&kernel, decision(1, actions, 2));
    expect_finish(&kernel, MU_CAPACITY_EXHAUSTED);
    initialize(&kernel, 3, 0, 0);
    start(&kernel);
    /* A count beyond capacity must be checked before visiting the array. */
    feed(&kernel, decision(1, NULL, (size_t)-1));
    expect_finish(&kernel, MU_CAPACITY_EXHAUSTED);
}

static void test_invalid_decisions(void)
{
    kernel_t kernel;
    mu_action_t actions[2] = { action(1), action(2) };
    mu_event_t value;
    initialize(&kernel, 4, 2, 16);
    start(&kernel);
    rejected(&kernel, decision(1, NULL, 0), MU_INVALID_ARGUMENT);
    rejected(&kernel, decision(1, NULL, 1), MU_INVALID_ARGUMENT);
    actions[1].id = 1;
    rejected(&kernel, decision(1, actions, 2), MU_INVALID_ARGUMENT);
    actions[1].id = 0;
    rejected(&kernel, decision(1, actions, 2), MU_INVALID_ARGUMENT);
    actions[1] = action(2);
    actions[1].name.size = 0;
    rejected(&kernel, decision(1, actions, 2), MU_INVALID_ARGUMENT);
    actions[1] = action(2);
    actions[1].arguments.data = NULL;
    rejected(&kernel, decision(1, actions, 2), MU_INVALID_ARGUMENT);
    actions[1] = action(2);
    /* Synthetic oversized metadata is rejected without reading its payload. */
    actions[1].arguments.size = (size_t)-1;
    rejected(&kernel, decision(1, actions, 2), MU_SIZE_OVERFLOW);
    actions[1] = action(2);
    value = event(MU_MODEL_RESULT, 1);
    value.data.decision.kind = (mu_decision_kind_t)99;
    rejected(&kernel, value, MU_INVALID_ARGUMENT);
    value.data.decision.kind = MU_DECISION_COMPLETE;
    value.data.decision.actions = actions;
    rejected(&kernel, value, MU_INVALID_ARGUMENT);
    rejected(&kernel, event((mu_event_kind_t)99, 0), MU_INVALID_ARGUMENT);
    feed(&kernel, decision(1, actions, 2));
    (void)take(&kernel, MU_ACTION_REQUEST, 2);
    value = event(MU_ACTION_RESULT, 2);
    value.data.action_status = (mu_action_status_t)99;
    rejected(&kernel, value, MU_INVALID_ARGUMENT);
    feed(&kernel, event(MU_CANCEL, 0));
    expect_finish(&kernel, MU_CANCELLED);
}

static void test_storage_and_arguments(void)
{
    kernel_t kernel;
    mu_config_t config = { 3, 2, 16 }, zero = { 0, 0, 0 };
    size_t required, header_size, n, value;
    unsigned char before[sizeof(kernel.memory)];
    mu_status_t state;
    mu_request_t request;
    mu_event_t input = event(MU_USER_INPUT, 0);
    CHECK(mu_storage_size(&config, &required) == MU_OK);
    CHECK(mu_storage_size(&zero, &header_size) == MU_OK);
    CHECK(required > header_size);
    memset(kernel.memory, 0xa5, sizeof(kernel.memory));
    memcpy(before, kernel.memory, sizeof(before));
    for (n = 0; n < required; ++n) {
        CHECK(mu_init(kernel.memory, n, &config) == MU_STORAGE_TOO_SMALL);
        CHECK(memcmp(before, kernel.memory, sizeof(before)) == 0);
    }
    initialize(&kernel, 3, 2, 16);
    memcpy(before, kernel.memory, sizeof(before));
    for (n = 0; n < required; ++n) {
        state = MU_DONE;
        CHECK(mu_get_status(kernel.arena, n, &state) == MU_STORAGE_TOO_SMALL);
        CHECK(state == MU_DONE);
        CHECK(mu_feed(kernel.arena, n, &input) == MU_STORAGE_TOO_SMALL);
        CHECK(mu_next(kernel.arena, n, &request) == MU_STORAGE_TOO_SMALL);
        CHECK(memcmp(before, kernel.memory, sizeof(before)) == 0);
    }
    /* Exact short allocations expose premature header reads to ASan. */
    for (n = 1; n < header_size; ++n) {
        unsigned char *short_storage = malloc(n);
        CHECK(short_storage != NULL);
        memset(short_storage, 0, n);
        CHECK(mu_get_status(short_storage, n, &state) == MU_STORAGE_TOO_SMALL);
        CHECK(mu_feed(short_storage, n, &input) == MU_STORAGE_TOO_SMALL);
        CHECK(mu_next(short_storage, n, &request) == MU_STORAGE_TOO_SMALL);
        free(short_storage);
    }
    CHECK(mu_init(NULL, required, &config) == MU_INVALID_ARGUMENT);
    CHECK(mu_init(kernel.arena, required, NULL) == MU_INVALID_ARGUMENT);
    CHECK(mu_storage_size(NULL, &required) == MU_INVALID_ARGUMENT);
    CHECK(mu_storage_size(&config, NULL) == MU_INVALID_ARGUMENT);
    CHECK(mu_feed(NULL, required, &input) == MU_INVALID_ARGUMENT);
    CHECK(mu_feed(kernel.arena, required, NULL) == MU_INVALID_ARGUMENT);
    CHECK(mu_next(kernel.arena, required, NULL) == MU_INVALID_ARGUMENT);
    CHECK(mu_get_status(kernel.arena, required, NULL) == MU_INVALID_ARGUMENT);
    CHECK(memcmp(before, kernel.memory, sizeof(before)) == 0);
    config.max_actions = (size_t)-1;
    value = 123;
    CHECK(mu_storage_size(&config, &value) == MU_SIZE_OVERFLOW);
    CHECK(value == 123);
    CHECK(mu_init(kernel.arena, kernel.size, &config) == MU_SIZE_OVERFLOW);
    config.max_actions = 0;
    config.action_bytes = (size_t)-1;
    CHECK(mu_storage_size(&config, &value) == MU_SIZE_OVERFLOW);
    CHECK(value == 123);
    CHECK(memcmp(before, kernel.memory, sizeof(before)) == 0);
    start(&kernel);
    {
        mu_action_t call = action(1);
        feed(&kernel, decision(1, &call, 1));
    }
    /* Truncated copies are only rejection probes, not relocatable live instances.
     * A complete header must not allow access to missing descriptor/payload bytes.
     */
    for (n = header_size; n < kernel.size; ++n) {
        unsigned char *short_storage = malloc(n);
        CHECK(short_storage != NULL);
        memcpy(short_storage, kernel.arena, n);
        CHECK(mu_get_status(short_storage, n, &state) == MU_STORAGE_TOO_SMALL);
        CHECK(mu_feed(short_storage, n, &input) == MU_STORAGE_TOO_SMALL);
        CHECK(mu_next(short_storage, n, &request) == MU_STORAGE_TOO_SMALL);
        CHECK(memcmp(short_storage, kernel.arena, n) == 0);
        free(short_storage);
    }
    feed(&kernel, event(MU_CANCEL, 0));
    expect_finish(&kernel, MU_CANCELLED);
}

static void test_offsets_and_instances(void)
{
    unsigned char memory[2048];
    mu_config_t config = { (size_t)-1, 1, 8 };
    size_t size, offset;
    mu_event_t input = event(MU_USER_INPUT, 0);
    mu_event_t complete = event(MU_MODEL_RESULT, 1);
    mu_request_t request;
    kernel_t a, b;
    complete.data.decision.kind = MU_DECISION_COMPLETE;
    CHECK(mu_storage_size(&config, &size) == MU_OK);
    CHECK(size + 16 < sizeof(memory));
    for (offset = 0; offset < 16; ++offset) {
        CHECK(mu_init(memory + offset, size, &config) == MU_OK);
        CHECK(mu_feed(memory + offset, size, &input) == MU_OK);
        CHECK(mu_next(memory + offset, size, &request) == MU_OK);
        CHECK(request.kind == MU_MODEL_REQUEST && request.id == 1);
        CHECK(mu_feed(memory + offset, size, &complete) == MU_OK);
        CHECK(mu_next(memory + offset, size, &request) == MU_OK);
        CHECK(request.kind == MU_FINISH && request.data.finish == MU_COMPLETED);
    }
    initialize(&a, 1, 0, 0);
    initialize(&b, 1, 0, 0);
    start(&a);
    feed(&b, input);
    feed(&a, event(MU_CANCEL, 0));
    (void)take(&b, MU_MODEL_REQUEST, 1);
    feed(&b, complete);
    expect_finish(&a, MU_CANCELLED);
    expect_finish(&b, MU_COMPLETED);
}

int main(void)
{
    test_direct_and_errors();
    test_serial_and_borrows();
    test_repeated_batches();
    test_cancellation();
    test_budgets_and_capacity();
    test_invalid_decisions();
    test_storage_and_arguments();
    test_offsets_and_instances();
    puts("mukernel: all checks passed");
    return 0;
}
