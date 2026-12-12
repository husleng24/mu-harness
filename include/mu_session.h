#ifndef MU_SESSION_H
#define MU_SESSION_H

#include "mu_host.h"
#include "mu_memory.h"

/** @file mu_session.h
 * @brief Bounded outer coordination of the common Host, not another agent loop.
 */

/** Visible session failure in addition to the independent main Host outcome. */
typedef enum {
    MU_SESSION_OK,       /**< Inspect the main Host outcome; not proof of task success. */
    MU_SESSION_RESOURCE, /**< Allocation/serialization capacity unavailable. */
    MU_SESSION_POLICY,   /**< Invalid selection or stale/malformed source. */
    MU_SESSION_BUDGET,   /**< Caller-supplied total model-dispatch allowance exhausted. */
    MU_SESSION_SUMMARY,  /**< Auxiliary task or its candidate failed validation/cleanup. */
    MU_SESSION_ARCHIVE   /**< Archived evidence was unavailable or inconsistent. */
} mu_session_error_t;

/** All limits are caller-supplied; there are no automatic retries or fallbacks. */
typedef struct {
    mu_host_config_t host;       /**< Main Host configuration, including shared cancellation. */
    mu_memory_policy_t policy;  /**< Plan once per model boundary, outside Host callbacks. */
    size_t model_requests;      /**< Total main + auxiliary dispatch allowance; zero forbids all. */
    size_t summary_bytes;       /**< Maximum candidate JSON bytes; includes provenance. */
    size_t summary_input_bytes; /**< Maximum serialized auxiliary USER input. */
    size_t json_workspace_bytes; /**< Explicit JSON serialization pool capacity. */
} mu_session_config_t;

/** Session outcome. Main history borrows caller storage. Auxiliary history is
 * transient and not returned; only its finish/error and retained model owner are
 * exposed. Close retained owners through the original supplied descriptors.
 */
typedef struct {
    mu_session_error_t error;      /**< Outer coordination outcome. */
    int has_main;                 /**< main was delivered by Host, including abort/cancel. */
    mu_host_result_t main;         /**< Authoritative main task outcome, not auxiliary COMPLETE. */
    size_t main_dispatches;        /**< Main model continuations authorized by the outer budget. */
    size_t summary_dispatches;     /**< Auxiliary continuations, including failures. */
    int summary_has_finish;        /**< Whether the last auxiliary instance delivered FINISH. */
    mu_finish_reason_t summary_finish; /**< Meaningful only when summary_has_finish is nonzero. */
    mu_host_error_t summary_error;  /**< Last auxiliary Host error, if any. */
    void *unclosed_summary;        /**< Native auxiliary model owner on close failure. */
} mu_session_result_t;

/** @brief Construct the built-in planner with bounded JSON evidence validation.
 * @param[in] options Caller-owned immutable options; normally SUMMARY mode.
 * @return Policy borrowing options, with plan/finish callbacks. finish checks the
 * revision, coverage and nonempty increasing references to omitted source records;
 * schema validity does not prove semantic faithfulness. It allocates a temporary
 * parser bounded by candidate size, performs no I/O and never requests a retry.
 */
mu_memory_policy_t mu_summary_policy(mu_memory_options_t *options);

/** @brief Trusted instructions for the bounded evidence-summary contract.
 * @return Immutable process-lifetime text. Supply as the auxiliary model's
 * instructions; task/evidence bytes must remain untrusted USER data.
 */
const char *mu_session_summary_instructions(void);

/** @brief Execute a task with replaceable context planning and optional summaries.
 * All descriptors/configuration are borrowed, serialized and unchanged through
 * return and required retained-owner cleanup. Main storage follows mu_host_run.
 * summary is an independent model descriptor/state; it may share immutable
 * provider configuration/transport accounting, never native model state.
 *
 * Internally allocates bounded control/view storage, two summary_bytes buffers
 * and, only for a summary, json_workspace_bytes plus auxiliary task/output storage
 * bounded by summary_input_bytes and the summary descriptor's output bounds.
 * An explicit Host journal uses stream zero plus one stream per summary. With
 * journal.read, plan sees the hot suffix and local indices. Summary finish sees
 * the restored original source and absolute cut. Restoring can additionally use
 * json_workspace_bytes for records and summary_input_bytes for cold payloads;
 * exceeding either bound fails without a dispatch. No implicit destination is created. Model/tools
 * execute exclusively through the existing Host. Auxiliary tasks register no
 * tools and allow one decision, not a retry loop or recursive compaction.
 *
 * Dispatches consume the common allowance before continuing a main model request
 * or starting a single-decision auxiliary Host.
 * A subsequent cancellation/reservation failure can prevent prepare/HTTP; these
 * counts are conservative dispatch reservations, not HTTP attempts or charges.
 * Caller-owned provider counters report actual HTTP attempts independently.
 * On auxiliary/policy/budget failure, stop the main Host without new model/tool
 * work; shared cancellation uses normal Host cancellation. Cleanup failure is
 * visible and transfers native owners, never a pointer into temporary storage.
 *
 * @param[in] config Non-NULL limits/policy; callback plan is required.
 * @param[in] model Non-NULL main model descriptor.
 * @param[in] summary Auxiliary descriptor, or NULL if the policy never needs it.
 * @param[in] tools Non-NULL main tool descriptor; original authorization applies.
 * @param[in] storage Non-NULL caller-owned authoritative history/kernel storage.
 * @param[in] task Initial task, borrowed for this call.
 * @param[out] result Non-NULL separate destination; unchanged on argument rejection.
 * @return MU_OK with a session outcome, or a Host API rejection/size overflow.
 * On non-MU_OK no live Host or retained owner is lost. No automatic retry occurs.
 */
mu_result_t mu_session_run(const mu_session_config_t *config,
                          const mu_model_adapter_t *model, const mu_model_adapter_t *summary,
                          const mu_tool_adapter_t *tools, const mu_host_storage_t *storage,
                          mu_bytes_t task, mu_session_result_t *result);

#endif
