#ifndef MU_MEMORY_H
#define MU_MEMORY_H

#include "mu_adapter.h"

/** @file mu_memory.h
 * @brief Pure, bounded context selection; no allocation, I/O or model execution.
 */

/** Context planning outcome. A summary request is data, not execution. */
typedef enum {
    MU_MEMORY_KEEP,    /**< Keep the current projection unchanged. */
    MU_MEMORY_WINDOW,  /**< Rebuild from the original task and retained groups. */
    MU_MEMORY_SUMMARY  /**< Summarize omitted original evidence before rebuilding. */
} mu_memory_mode_t;

/** Built-in policy configuration, borrowed unchanged throughout selection. */
typedef struct {
    mu_memory_mode_t mode; /**< KEEP is identity; other modes explicitly opt into omission. */
    size_t trigger_groups; /**< Rebuild when the current view exceeds this many complete groups. */
    size_t keep_groups;    /**< Number of most recent complete groups retained after rebuilding. */
} mu_memory_options_t;

/** Candidate selection; source facts are never changed by planning. */
typedef struct {
    mu_memory_mode_t mode; /**< KEEP, WINDOW or SUMMARY. */
    size_t first_record;   /**< Retained source suffix starts here; original USER is pinned. */
} mu_memory_plan_t;

/** Replaceable policy, selected at assembly time; no callback may reenter Host,
 * perform external work or mutate source records. Any private state is caller-owned.
 */
typedef struct {
    void *configuration; /**< Retained immutable configuration or caller-owned policy state. */
    /** Plan once at a safe boundary. Inputs are borrowed until return.
     * @param[in,out] configuration Policy-owned state; never execution authority.
     * @param[in] source Non-NULL full committed, closed-group source.
     * @param[in] first_record Current projection's retained suffix start.
     * @param[out] plan Non-NULL destination; unchanged on rejection.
     * @return MU_OK for a bounded plan, otherwise a visible error; no execution occurs.
     */
    mu_result_t (*plan)(void *configuration, const mu_context_t *source,
                       size_t first_record, mu_memory_plan_t *plan);
    /** Validate a completed auxiliary candidate, without running another task.
     * Inputs are call-borrowed. Output may borrow candidate or policy-owned data
     * until the runner copies it immediately after return. No mutation of source,
     * external I/O or Host reentry is permitted. Never grants execution authority.
     * @param[in,out] configuration Same policy state used by plan.
     * @param[in] source Original source, including restored cold records if enabled.
     * @param[in] plan SUMMARY plan, with the cut translated to absolute indices.
     * @param[in] candidate Complete auxiliary public output, not a trusted fact.
     * @param[out] summary Bounded derived data to copy; unchanged on error.
     * @return MU_OK for an accepted candidate or a visible error. NULL rejects
     * SUMMARY plans; Identity and Window do not call finish.
     */
    mu_result_t (*finish)(void *configuration, const mu_context_t *source,
                         const mu_memory_plan_t *plan, mu_bytes_t candidate, mu_bytes_t *summary);
} mu_memory_policy_t;

/** @brief Validate a closed source and count groups at/after an exact boundary.
 * Arrays/spans must be readable and non-overlapping with groups. The source begins
 * with one USER, then serial ACTIONS decisions, proposals and matching observations.
 * Empty suffixes are valid. Neither incomplete groups nor arbitrary record cuts
 * are accepted. No allocation, I/O or mutation of source occurs.
 * @param[in] source Non-NULL borrowed view.
 * @param[in] first_record Source index in [1,count], at a complete-group boundary.
 * @param[out] groups Non-NULL count destination, unchanged on error.
 * @return MU_OK, MU_INVALID_ARGUMENT for malformed input/cut, or MU_SIZE_OVERFLOW.
 */
mu_result_t mu_memory_check(const mu_context_t *source, size_t first_record, size_t *groups);

/** @brief Construct the built-in Identity/Window/Summary planner without work.
 * Non-KEEP modes require trigger_groups > keep_groups. Values are supplied by
 * the caller, not hidden policy constants. Invalid options fail when plan runs.
 * @param[in] options Caller-owned options, valid and unchanged until last plan.
 * @return Descriptor borrowing options; construction allocates nothing. finish
 * is NULL; use mu_summary_policy() from the optional session module for SUMMARY.
 */
mu_memory_policy_t mu_memory_policy(mu_memory_options_t *options);

#endif
