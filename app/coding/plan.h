#ifndef MU_PLAN_H
#define MU_PLAN_H
#include "context.h"
#include "actions/local_tools.h"

/** @file plan.h
 * @brief An accepted proposal is immutable task guidance. Only Host
 * authorization of an individual action may cause a tool dispatch.
 */
typedef struct {
    char goal[MU_CONTEXT_TASK_CAP+1u]; /**< Original user goal. */
    size_t revision, extra; /**< Last submitted draft and staged top-up. */
    char *proposal, *accepted; /**< Owned validated proposal and execution envelope. */
    int executing; /**< True only after explicit start, never on accept. */
} mu_plan_t;
/** Release all owned data and reset. Serialized, no live borrowers. */
void mu_plan_clear(mu_plan_t *plan);
/** Invalidate old approval before a new read-only submission. Optionally
 * install the original goal and a revision floor on a fresh instance. */
int mu_plan_begin(mu_plan_t *plan, const char *goal, size_t previous);
/** Restore only the original goal from a selected public history. No
 * approval is restored. Caller retains the JSON. Returns nonzero on success. */
int mu_plan_resume(mu_plan_t *plan, const char *json, size_t previous);
/** Copy and validate the exact, committed final reply of the latest
 * proposal. On failure return a static diagnostic and leave no candidate. */
const char *mu_plan_capture(mu_plan_t *plan, const mu_context_t *context);
/** Accept the displayed revision. No I/O or allocation of model requests.
 * On error return a static diagnostic, leaving no new approval. */
const char *mu_plan_accept(mu_plan_t *plan);
/** Render an immutable plan, its scope and any simulated or live grant.
 * A zero grant denotes an unmetered offline plan. buffer includes a
 * terminator and is ignored on error. No side effects or requests. */
const char *mu_plan_show(const mu_plan_t *plan, mu_local_scope_t scope, mu_budget_t budget,
                         char *buffer, size_t capacity);
/** Classify a proposed effect for individual review. Returns zero only
 * for a listed write or an action without an accepted plan. Never grants
 * permission. All command effects have an open-ended scope. */
int mu_plan_expands(const mu_plan_t *plan, mu_local_operation_t op, mu_bytes_t arguments);
#endif
