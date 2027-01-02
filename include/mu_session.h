#ifndef MU_SESSION_H
#define MU_SESSION_H

#include "mu_host.h"
#include "mu_memory.h"
#include "mu_decision.h"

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
    size_t summary_bytes;       /**< Derived view limit in bytes, including provenance. */
    size_t summary_input_bytes; /**< Maximum auxiliary USER input or restored cold payload bytes. */
    size_t json_workspace_bytes; /**< Fixed encoding pool including any decision reference copies. */
    mu_decision_memory_t *decision; /**< Exclusive descriptor for DECISION, CHECKPOINT, CAPACITY or NATIVE. Otherwise NULL. */
    mu_model_measure_fn measure; /**< Optional pre-dispatch measurement paired with the main adapter and decision descriptor. */
    /** Optional notification after final view selection and before dispatch.
     * No reentry or I/O. first_model is the first visible decision ID or
     * SIZE_MAX for an empty suffix. A nonzero full_prefix means all prior
     * observations remain available in raw form. No delivery is implied. */
    void (*selected)(void *context, size_t first_model, int full_prefix);
    void *selection_context; /**< Borrowed for selected. */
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
    /** Byte length of the mandatory evidence index if
     * successfully encoded but too large for summary_bytes (MU_SESSION_RESOURCE).
     * Zero on success, optional detail omission and all other failures.
     * Recompile users of earlier result layouts. */
    size_t rejected_index_bytes;
    mu_model_measurement_t measurement; /**< Last measured request, including a rejected candidate. */
    size_t peak_request_bytes; /**< Largest selected Native request before dispatch. */
} mu_session_result_t;

/** @brief Construct the built-in planner with bounded JSON evidence validation.
 * @param[in] options Caller-owned immutable options; supports SUMMARY and ADAPTIVE.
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
 * SUMMARY and ADAPTIVE plans require a summary descriptor, finish callback
 * and nonzero byte limits. ADAPTIVE retains at least one complete group and
 * encodes the entire earlier public prefix as untrusted JSON in input.summary:
 * kind=mu_progress, source_revision, through_record (exclusive absolute cut),
 * authority and ordered records [1,cut). A fit in summary_bytes, including
 * equality, uses no auxiliary dispatch. Only a successfully encoded larger
 * prefix requests a summary; errors never trigger fallback or truncation.
 *
 * DECISION uses the decision descriptor and the same nonzero byte limits,
 * without an auxiliary model. It recomputes the latest scoped facts from all
 * original observations, with an unmodified suffix of at least one group.
 * mu_decision evidence is untrusted data. Record references are scoped to the
 * originating model request. The workspace remains live through its tool batch.
 * In an otherwise oversized evidence index, an event may
 * replace its key with key_from_record. Read only the key from that earlier
 * same-tool event in this summary. The earlier key is always explicit.
 * Status, detail and observation lookup still belong to each event's own record.
 * Do not share the descriptor across concurrent runs, or reuse its references.
 * After DECISION, a custom planner must rebuild or replace the view at the
 * next model boundary. KEEP would retain stale state and is a policy error.
 *
 * CHECKPOINT uses the same budgets, descriptor and suffix, but records only
 * historical observations. Use only for unversioned EVENT, RESULT and OMIT
 * sources without revocation. Other facts fail on reconstruction. KEEP may
 * append new turns to this generation. The summary and its source_revision
 * stay fixed until replacement. Each model request gets its own lookup scope
 * for exactly that snapshot. No current-state query is available.
 *
 * CAPACITY requires measure paired with the main adapter and the same
 * decision descriptor and budgets as CHECKPOINT. An enabled measurement
 * runs before planning and costs no dispatch. Encoding errors stop with
 * MU_SESSION_RESOURCE. Only the selected view is prepared, once. A rebuilt
 * request can still exceed the adapter's limit. Zero-initialize configuration
 * and recompile users of the earlier layout and callback signatures.
 *
 * NATIVE requires the same descriptor and limits, with the main adapter's
 * measure callback. Missing decision descriptors fail with MU_SESSION_POLICY
 * before measurement. Measure the active request once. On excess, first
 * rebuild with its entire active public suffix, then remove whole groups
 * while keeping at least the last one. The first fitting view is selected.
 * Failure to measure or fit stops with MU_SESSION_RESOURCE and no dispatch.
 * No auxiliary work. Only successful committed decisions activate a rebuild.
 *
 * Internally allocates bounded control/view storage, two summary_bytes buffers,
 * json_workspace_bytes for prefix encoding when needed, and for a model summary
 * auxiliary storage bounded by summary_input_bytes and the model's output bounds.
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
 * @param[in] summary Independent auxiliary descriptor; only required for SUMMARY/ADAPTIVE.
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
