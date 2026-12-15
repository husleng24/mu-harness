#ifndef MU_DECISION_MEMORY_H
#define MU_DECISION_MEMORY_H

#include "mu_adapter.h"

/** @file mu_decision.h
 * @brief Task-local facts derived exclusively from committed, paired observations.
 */

/** Ordered updates within one authorized task and workspace. */
typedef enum {
    MU_FACT_EVENT,  /**< Keep an independent event, including any denial, failure or uncertain effect. */
    MU_FACT_RESULT, /**< Latest observed result for this key. Not proof of current validity. */
    MU_FACT_INPUT,  /**< Latest input fingerprint for this key, empty if no longer known. */
    MU_FACT_REVOKE, /**< Withdraw both previous result and input for this key from the view. */
    MU_FACT_OMIT    /**< Successful observation outside the requested scope or a lookup itself. */
} mu_fact_kind_t;

/** One borrowed description. Keys are exact, nonempty UTF-8 strings identifying
 * the object AND check scope. Values are public UTF-8 data. No embedded NUL.
 * Only RESULT and INPUT may carry a version. Equal nonempty version bytes must
 * prove equivalence of ALL relevant inputs. Use an empty version otherwise.
 * Only successful observations may describe state or be omitted. For events,
 * key is optional and value may contain a short diagnostic. For RESULT, an
 * empty value means the details are available by reference only.
 */
typedef struct {
    mu_fact_kind_t kind; /**< Zero is the conservative independent event. */
    mu_bytes_t key;      /**< Required for RESULT, INPUT and REVOKE. */
    mu_bytes_t value;    /**< Optional for RESULT and EVENT, empty otherwise. */
    mu_bytes_t version;  /**< Opaque comparison bytes, never serialized as a field. */
} mu_fact_t;

struct mu_decision_snapshot;

/** Caller-owned, zero-initialized before use, exclusive to one synchronous
 * mu_session_run. Bind to trusted tool semantics, never a model-selected
 * extractor. No callback or reference can authorize a tool or change history.
 */
typedef struct {
    void *context; /**< Caller state borrowed throughout the run. */
    /** Classify a checked action/observation pair, in original order on every
     * reconstruction, including the raw suffix. No I/O, Host reentry, execution
     * or retained input borrows. Repeat calls must describe the same evidence.
     * @param[in,out] context Caller configuration and bounded scratch.
     * @param[in] action Proposal, never evidence of execution on its own.
     * @param[in] observation Committed observation linked to this action.
     * @param[out] fact Zero-initialized. Returned spans may borrow either input
     * or caller scratch. They must remain valid until the next call or return
     * from reconstruction. The session copies all needed data.
     * @return MU_OK on success. Invalid descriptions stop with a policy error.
     * MU_STORAGE_TOO_SMALL and MU_SIZE_OVERFLOW report resource failure.
     */
    mu_result_t (*describe)(void *context, const mu_action_t *action,
                           const mu_record_t *observation, mu_fact_t *fact);
    const struct mu_decision_snapshot *private_snapshot; /**< Session-owned. Initialize to NULL, never edit. */
} mu_decision_memory_t;

/** @brief Resolve one displayed observation in an already authorized tool call.
 * This is a read of past bytes only. It grants no permission and performs no
 * I/O or allocation. A successful lookup does not change the original status.
 * @param[in] memory Same task's descriptor, valid only in its synchronous execute.
 * @param[in] request Host-issued action from the model boundary that saw this view.
 * @param[in] revision Exact source_revision in that view.
 * @param[in] record Absolute observation record listed in the view.
 * @param[out] output Separate destination, borrowed only until execute returns.
 * Copy it to tool-owned storage before returning it to the Host.
 * @return MU_OK on a match, MU_INVALID_ARGUMENT for invalid arguments,
 * MU_INVALID_STATE outside a live view, MU_REQUEST_MISMATCH for stale or
 * unlisted references. On error output is unchanged.
 */
mu_result_t mu_decision_resolve(const mu_decision_memory_t *memory, const mu_request_t *request,
                                size_t revision, size_t record, mu_bytes_t *output);

#endif
