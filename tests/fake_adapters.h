#ifndef MU_FAKE_ADAPTERS_H
#define MU_FAKE_ADAPTERS_H

#include "mu_adapter.h"

/* Fixture bounds, not production defaults. */
#define MU_FAKE_ACTIONS 3
#define MU_FAKE_TRACE 16

typedef struct {
    size_t opened;
    size_t closed;
    size_t close_calls;
    size_t prepared;
    size_t advertised;
    size_t committed;
    size_t discarded;
    size_t executed;
    size_t validated;
    size_t ids[MU_FAKE_TRACE];
    size_t id_count;
} mu_fake_stats_t;

typedef struct {
    int value;
    size_t actions;
    int direct;
    int refuse;
    int model_failure;
    int tool_failure;
    int invalid_arguments;
    int unknown_tool;
    int wrong_model_id;
    int wrong_tool_id;
    int commit_failure; /* One-based commit attempt to fail; zero disables it. */
    int model_open_failure;
    int tool_open_failure;
    int model_close_failure;
    int tool_close_failure;
    int cancel_prepare;
    int cancel_execute;
    int cancel_commit;
    int cancel;
    int oversize_model;
    int oversize_tool;
    int prepare_failure;
    int execute_failure;
    mu_fake_stats_t model_stats;
    mu_fake_stats_t tool_stats;
} mu_fake_fixture_t;

/** Initialize deterministic fixture data; create descriptors without opening them. */
void mu_fake_init(mu_fake_fixture_t *fixture, int value);
mu_model_adapter_t mu_fake_model(mu_fake_fixture_t *fixture);
mu_tool_adapter_t mu_fake_tools(mu_fake_fixture_t *fixture);
int mu_fake_cancelled(void *fixture);
int mu_fake_authorize(void *context, const mu_action_t *action);

#endif
