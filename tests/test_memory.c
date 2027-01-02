#include "mu_memory.h"
#include "mu_host.h"
#include "fake_adapters.h"
#include "check.h"
#include <stdlib.h>
#include <string.h>

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void validation(void)
{
    mu_record_t r[9] = {{0}}, saved;
    mu_context_t source = {r, 9};
    mu_memory_options_t options = {MU_MEMORY_WINDOW, 1, 0};
    mu_memory_policy_t policy = mu_memory_policy(&options);
    mu_memory_plan_t plan = {MU_MEMORY_KEEP, 99};
    size_t i, groups;
    r[0].kind = MU_RECORD_USER; r[0].data.user = bytes("task");
    r[1].kind = MU_RECORD_DECISION; r[1].request_id = 1; r[1].data.decision.kind = MU_DECISION_ACTIONS;
    r[2].kind = MU_RECORD_ACTION; r[2].request_id = 1; r[2].data.action = (mu_action_t){1, bytes("a"), bytes("{}")};
    r[3] = r[2]; r[3].data.action.id = 2;
    r[4].kind = MU_RECORD_OBSERVATION; r[4].request_id = 2;
    r[4].data.observation.model_request_id = 1; r[4].data.observation.action_id = 1;
    r[4].data.observation.status = MU_ACTION_DENIED; r[4].data.observation.output = bytes("denied");
    r[5] = r[4]; r[5].request_id = 3; r[5].data.observation.action_id = 2; r[5].data.observation.status = MU_ACTION_ERROR;
    r[6] = r[1]; r[6].request_id = 4;
    r[7] = r[2]; r[7].request_id = 4;
    r[8] = r[4]; r[8].request_id = 5; r[8].data.observation.model_request_id = 4;
    {
        /* Action IDs are batch-local and need not be sorted or consecutive. */
        mu_record_t batch[8];
        mu_context_t history = {batch, 8};
        size_t a, b, c;
        batch[0] = r[0]; batch[1] = r[1];
        for (i = 0; i < 3; ++i) {
            batch[2+i] = r[2]; batch[5+i] = r[4]; batch[5+i].request_id = 2+i;
        }
        for (a = 0; a < 4; ++a) for (b = 0; b < 4; ++b) for (c = 0; c < 4; ++c) {
            const size_t ids[] = {0, 1, 9, (size_t)-1};
            int valid = a && b && c && a != b && b != c && a != c;
            batch[2].data.action.id = batch[5].data.observation.action_id = ids[a];
            batch[3].data.action.id = batch[6].data.observation.action_id = ids[b];
            batch[4].data.action.id = batch[7].data.observation.action_id = ids[c];
            groups = 99;
            CHECK(mu_memory_check(&history, 1, &groups) == (valid ? MU_OK : MU_INVALID_ARGUMENT));
            CHECK(groups == (valid ? 1u : 99u));
        }
    }
    {
        /* Start after a previous cut, then retain groups of unequal sizes. */
        mu_record_t rows[17] = {{0}};
        mu_context_t history = {rows, 17};
        mu_memory_options_t window = {MU_MEMORY_WINDOW, 2, 1};
        mu_memory_policy_t planner = mu_memory_policy(&window);
        mu_memory_plan_t selected = {0};
        memcpy(rows, r, sizeof(r));
        memcpy(rows + 9, r + 1, 8 * sizeof(*r));
        for (i = 9; i < history.count; ++i) {
            rows[i].request_id += 5;
            if (rows[i].kind == MU_RECORD_OBSERVATION) rows[i].data.observation.model_request_id += 5;
        }
        CHECK(planner.plan(&window, &history, 6, MU_MODEL_UNMEASURED, &selected) == MU_OK);
        CHECK(selected.mode == MU_MEMORY_WINDOW && selected.first_record == 14);
        window.keep_groups = 0;
        CHECK(planner.plan(&window, &history, 6, MU_MODEL_UNMEASURED, &selected) == MU_OK && selected.first_record == 17);
        window.trigger_groups = 3; window.keep_groups = 2;
        CHECK(planner.plan(&window, &history, 1, MU_MODEL_UNMEASURED, &selected) == MU_OK && selected.first_record == 9);
        window.mode = MU_MEMORY_CHECKPOINT;
        CHECK(planner.plan(&window, &history, 1, MU_MODEL_UNMEASURED, &selected) == MU_OK &&
              selected.mode == MU_MEMORY_CHECKPOINT && selected.first_record == 9);
        CHECK(planner.plan(&window, &history, 9, MU_MODEL_UNMEASURED, &selected) == MU_OK &&
              selected.mode == MU_MEMORY_KEEP && selected.first_record == 9);
        window.keep_groups = 0;
        CHECK(planner.plan(&window, &history, 1, MU_MODEL_UNMEASURED, &selected) == MU_INVALID_ARGUMENT);
        window = (mu_memory_options_t){MU_MEMORY_WINDOW, 3, 2};
        rows[3].data.action.id = 1;
        CHECK(planner.plan(&window, &history, 6, MU_MODEL_UNMEASURED, &selected) == MU_INVALID_ARGUMENT && selected.first_record == 9);
    }
    for (i = 0; i <= 10; ++i) {
        groups = 99;
        if (i == 1 || i == 6 || i == 9) {
            CHECK(mu_memory_check(&source, i, &groups) == MU_OK);
            CHECK(groups == (i == 1 ? 2u : i == 6 ? 1u : 0u));
        } else CHECK(mu_memory_check(&source, i, &groups) == MU_INVALID_ARGUMENT && groups == 99);
    }
    CHECK(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_OK && plan.mode == MU_MEMORY_WINDOW && plan.first_record == 9);
    CHECK(policy.plan(policy.configuration, &source, 6, MU_MODEL_UNMEASURED, &plan) == MU_OK && plan.mode == MU_MEMORY_KEEP && plan.first_record == 6);
    options.keep_groups = 1; plan.first_record = 99;
    CHECK(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT && plan.first_record == 99);
    options.trigger_groups = 2;
    CHECK(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_OK && plan.mode == MU_MEMORY_KEEP);
    options.mode = MU_MEMORY_ADAPTIVE;
    CHECK(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_OK && plan.mode == MU_MEMORY_KEEP);
    options.keep_groups = 0;
    CHECK(policy.plan(policy.configuration, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT && plan.mode == MU_MEMORY_KEEP);
    options.mode = MU_MEMORY_DECISION;
    options.trigger_groups = 0;
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT);
    options.keep_groups = 1;
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_DECISION && plan.first_record == 6);
    CHECK(policy.plan(&options, &source, 6, MU_MODEL_UNMEASURED, &plan) == MU_OK && plan.mode == MU_MEMORY_KEEP);
    options.trigger_groups = 2;
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT);
    options.mode = MU_MEMORY_CAPACITY;
    CHECK(!mu_memory_options_valid(&options));
    options.trigger_groups = 0;
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT);
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_FITS, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_KEEP && plan.first_record == 1);
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_EXCEEDS, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_CHECKPOINT && plan.first_record == 6);
    CHECK(policy.plan(&options, &source, 6, MU_MODEL_EXCEEDS, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_KEEP && plan.first_record == 6);
    options.keep_groups = 0;
    CHECK(!mu_memory_options_valid(&options));
    options.mode = MU_MEMORY_NATIVE;
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_UNMEASURED, &plan) == MU_INVALID_ARGUMENT);
    CHECK(policy.plan(&options, &source, 1, MU_MODEL_FITS, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_NATIVE && plan.first_record == 1);
    CHECK(policy.plan(&options, &source, 6, MU_MODEL_WINDOW, &plan) == MU_OK);
    CHECK(plan.mode == MU_MEMORY_NATIVE && plan.first_record == 6);
    options.keep_groups = 1;
    CHECK(!mu_memory_options_valid(&options));
    options.keep_groups = 0; options.trigger_groups = 1;
    CHECK(!mu_memory_options_valid(&options));
    /* A cut cannot hide records from another Run with the same local IDs. */
    for (i = 0; i < source.count; ++i) {
        r[i].run_id = 1;
        groups = 99;
        CHECK(mu_memory_check(&source, 9, &groups) == MU_INVALID_ARGUMENT && groups == 99);
        r[i].run_id = 0;
    }
    saved = r[3]; r[3].data.action.id = 1;
    CHECK(mu_memory_check(&source, 6, &groups) == MU_INVALID_ARGUMENT); r[3] = saved;
    saved = r[4]; r[4].data.observation.model_request_id = 4;
    CHECK(mu_memory_check(&source, 9, &groups) == MU_INVALID_ARGUMENT); r[4] = saved;
    r[4].data.observation.action_id = 2;
    CHECK(mu_memory_check(&source, 1, &groups) == MU_INVALID_ARGUMENT); r[4] = saved;
    r[4].data.observation.output = (mu_bytes_t){NULL, 1};
    CHECK(mu_memory_check(&source, 1, &groups) == MU_INVALID_ARGUMENT); r[4] = saved;
    source.count = 8;
    CHECK(mu_memory_check(&source, 6, &groups) == MU_INVALID_ARGUMENT);
    source.count = (size_t)-1;
    CHECK(mu_memory_check(&source, 1, &groups) == MU_SIZE_OVERFLOW);
    CHECK(mu_memory_check(NULL, 1, &groups) == MU_INVALID_ARGUMENT);
}
static void host_selection(int fault)
{
    unsigned char kernel[1024], payload[2048], saved_payload[2048];
    mu_record_t records[32], saved_records[4], view[16];
    mu_host_config_t config = {0};
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, payload, sizeof(payload)};
    mu_fake_fixture_t fixture;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_host_event_t event;
    mu_host_model_boundary_t old;
    mu_host_context_t candidate, bad;
    size_t size = mu_host_state_size(), i;
    unsigned char *allocation = malloc(size + 2), *saved_state = malloc(size);
    void *state;
    CHECK(allocation && saved_state); memset(allocation, 0xa5, size + 2); state = allocation + 1;
    memset(payload, 0xa5, sizeof(payload)); memset(records, 0, sizeof(records));
    mu_fake_init(&fixture, 7); model = mu_fake_model(&fixture); tools = mu_fake_tools(&fixture);
    config.kernel = (mu_config_t){8, MU_FAKE_ACTIONS, 64};
    config.cancel = (mu_cancel_t){mu_fake_cancelled, &fixture}; config.authorize = mu_fake_authorize;
    CHECK(mu_host_start(state, size, &config, &model, &tools, &storage, bytes("task")) == MU_OK);
    CHECK(mu_host_advance(state, size, &event) == MU_OK && event.kind == MU_HOST_MODEL_BOUNDARY);
    old = event.data.model;
    CHECK(mu_host_advance(state, size, &event) == MU_OK && event.kind == MU_HOST_MODEL_BOUNDARY);
    CHECK(event.data.model.context.count == 4 && event.data.model.request_id == 3);
    candidate = (mu_host_context_t){event.data.model, 4, bytes("untrusted summary"), view, 16};
    memcpy(saved_state, state, size); memcpy(saved_records, records, sizeof(saved_records)); memcpy(saved_payload, payload, sizeof(payload));
    for (i = 0; i < 9; ++i) {
        mu_result_t expected = MU_INVALID_STATE;
        bad = candidate;
        switch (i) {
        case 0: bad.source = old; break;
        case 1: bad.source.instance = kernel; break;
        case 2: ++bad.source.generation; break;
        case 3: --bad.source.context.count; break;
        case 4: ++bad.source.first_record; break;
        case 5: bad.first_record = 2; expected = MU_INVALID_ARGUMENT; break;
        case 6: bad.record_capacity = 0; expected = MU_STORAGE_TOO_SMALL; break;
        case 7: bad.record_capacity = (size_t)-1; expected = MU_SIZE_OVERFLOW; break;
        case 8: bad.summary = (mu_bytes_t){NULL, 1}; expected = MU_INVALID_ARGUMENT; break;
        }
        CHECK(mu_host_set_context(state, size, &bad) == expected && !memcmp(saved_state, state, size));
        CHECK(!memcmp(saved_records, records, sizeof(saved_records)) && !memcmp(saved_payload, payload, sizeof(payload)));
        CHECK(fixture.model_stats.prepared == 1 && fixture.tool_stats.executed == 1);
    }
    CHECK(mu_host_set_context(NULL, size, &candidate) == MU_INVALID_ARGUMENT);
    CHECK(mu_host_set_context(state, size - 1, &candidate) == MU_STORAGE_TOO_SMALL);
    CHECK(mu_host_set_context(state, size, &candidate) == MU_OK);
    CHECK(mu_host_set_context(state, size, &candidate) == MU_INVALID_STATE);
    fixture.direct = 1;
    if (fault == 1) fixture.cancel_prepare = 1;
    if (fault == 2) fixture.model_failure = 1;
    if (fault == 3) fixture.prepare_failure = 1;
    if (fault == 4) fixture.wrong_model_id = 1;
    if (fault == 5) fixture.commit_failure = 2;
    if (fault == 6) {
        CHECK(mu_host_abort(state, size, &event.data.result) == MU_OK); event.kind = MU_HOST_STOPPED;
    } else CHECK(mu_host_advance(state, size, &event) == MU_OK);
    CHECK(event.kind == MU_HOST_STOPPED && event.data.result.context_generation == (fault ? 0u : 1u));
    CHECK(!memcmp(saved_records, records, sizeof(saved_records)));
    CHECK(!memcmp(saved_payload, payload, 4));
    CHECK(event.data.result.context.count == ((fault == 0 || fault == 2) ? 5u : 4u));
    CHECK(fixture.tool_stats.executed == 1 && fixture.model_stats.prepared == (fault == 6 ? 1u : 2u));
    if (!fault) CHECK(event.data.result.has_finish && event.data.result.finish == MU_COMPLETED);
    if (fault == 1) CHECK(event.data.result.has_finish && event.data.result.finish == MU_CANCELLED);
    CHECK(mu_host_set_context(state, size, &candidate) == MU_INVALID_STATE);
    CHECK(allocation[0] == 0xa5 && allocation[size + 1] == 0xa5);
    CHECK(fixture.model_stats.opened == fixture.model_stats.closed && fixture.tool_stats.opened == fixture.tool_stats.closed);
    free(saved_state); free(allocation);
}
int main(void)
{
    int i;
    validation();
    for (i = 0; i <= 6; ++i) host_selection(i);
    puts("memory selection tests passed"); return 0;
}
