#ifndef MU_DECISION_MEMORY_H
#define MU_DECISION_MEMORY_H

#include "mu_adapter.h"

/** @file mu_decision.h
 * @brief Task-local facts derived exclusively from committed, paired observations.
 */

/** Ordered updates within one authorized task and workspace. */
typedef enum {
    MU_FACT_EVENT,  /**< Keep an independent event, including any denial, failure or uncertain effect. */
    MU_FACT_RESULT, /**< Historical result, reusable only with matching complete input evidence. */
    MU_FACT_INPUT,  /**< Latest input fingerprint for this key, empty if no longer known. */
    MU_FACT_REVOKE, /**< Withdraw both previous result and input for this key from the view. */
    MU_FACT_OMIT    /**< Successful observation outside the requested scope or a lookup itself. */
} mu_fact_kind_t;

/** A separate, publicly observed document. Its last observation is displayed
 * by exact source name independently of the primary fact. These are historical
 * data only. No version proof, read permission or authority follows from them. */
typedef struct {
    mu_bytes_t name; /**< Nonempty UTF-8 identifier within this task, without NUL. */
    mu_bytes_t content; /**< UTF-8 without NUL. NULL with size 0 means removed. A present empty file has non-NULL data. */
} mu_fact_source_t;

/** One borrowed description. Keys are exact, nonempty UTF-8 strings identifying
 * the object AND check scope. Values are public UTF-8 data. No embedded NUL.
 * Versions are for RESULT, INPUT and explicitly scoped errors only.
 * Equal nonempty bytes must prove equivalence of ALL relevant inputs,
 * including after a rollback.
 * An older result may be displayed and resolved if it is the newest match
 * for the latest INPUT. An unversioned RESULT or REVOKE ends reuse of all
 * earlier results for that key. An unversioned INPUT suspends matching until
 * another known input arrives. Use empty versions for unverifiable inputs.
 *
 * Only successful observations may describe state or be omitted. An EVENT
 * may carry a key and a short diagnostic. Assign the exact check key to an
 * inconclusive attempt (including a denial or tool error) to block an earlier
 * answer to AFTER_INPUT. Leave unrelated events unkeyed or use another key.
 * Only a keyed MU_ACTION_ERROR event with proven inputs may carry a version.
 * It stays an event and never changes LATEST or CURRENT.
 *
 * For RESULT, an empty value means the details are available by reference
 * only. An optional full_value is a public, complete rendering of the same
 * nonempty RESULT value. It may replace last outside the raw suffix if all
 * latest full values (including the suffix) fit summary_bytes together and
 * the expanded view fits after encoding. If it cannot, an optional excerpt of
 * that same full_value can accompany the compact last outside the suffix.
 * All excerpts for that view must fit together after encoding. They are
 * partial, historical display data only, never a proof of applicability.
 * Neither rendering changes version matching or mu_decision_query.
 * A RESULT or EVENT may also carry sources actually observed by this action,
 * even when the primary operation failed. Denied actions cannot supply them.
 * A later update, including one in the raw suffix, replaces that name only.
 * A summary may omit document bodies as a group to fit its display budget.
 * The observation index is provenance, never an extra lookup reference.
 * Sources and their spans borrow like value. Leave unused fields zeroed.
 * Recompile users of earlier layouts for the trailing fields.
 */
typedef struct {
    mu_fact_kind_t kind; /**< Zero is the conservative independent event. */
    mu_bytes_t key;      /**< Required for RESULT, INPUT and REVOKE. */
    mu_bytes_t value;    /**< Optional for RESULT and EVENT, empty otherwise. */
    mu_bytes_t version;  /**< Opaque comparison bytes, never serialized as a field. */
    mu_bytes_t full_value; /**< Optional UTF-8 display text for RESULT only. */
    mu_bytes_t excerpt;    /**< Optional public UTF-8 selection from full_value, borrowed like value. */
    const mu_fact_source_t *sources; /**< Optional ordered source updates, valid for source_count entries. */
    size_t source_count; /**< Zero when no separate source was observed. */
    /** Opt in this successful unversioned RESULT to historical lookup after
     * a NATIVE rebuild removes its raw group. When superseded, its record
     * number may appear in prior_records for this key. The bytes remain an
     * observation of that action only, never a current or reusable result.
     * Ignored by other modes. Zero excludes superseded observations. Set
     * only when the original output can be disclosed after replacement. */
    int retain_history;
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
    /** Optional byte limit for the encoded source map with document bodies
     * and, independently, the entire view with full values. On overflow
     * the source index remains and nonempty bodies are marked omitted.
     * When full values do not fit, this limit also bounds the encoded cost
     * of adding excerpts to the compact view. Every view must still fit
     * summary_bytes. Zero uses summary_bytes. Recompile earlier callers. */
    size_t detail_bytes;
} mu_decision_memory_t;

/** Time scope supplied by an application that knows the check being requested. */
typedef enum {
    MU_EVIDENCE_LATEST, /**< Last result since withdrawal, regardless of current inputs. */
    MU_EVIDENCE_CURRENT, /**< Newest proven match for the latest input, including reuse. */
    MU_EVIDENCE_AFTER_INPUT /**< Require a matching last result after the latest INPUT. */
} mu_evidence_time_t;

/** Evidence available to a typed reader. No variant authorizes an operation. */
typedef enum {
    MU_EVIDENCE_UNKNOWN, /**< No applicable evidence, including absent or revoked keys. */
    MU_EVIDENCE_RESULT,  /**< A historical observation within the requested scope. */
    MU_EVIDENCE_CHANGED, /**< Known input and tested versions, but no eligible match. */
    MU_EVIDENCE_UNCHECKED, /**< Known input with no subsequent result or keyed event. */
    MU_EVIDENCE_ERROR /**< Version-matched error event, never a successful result. */
} mu_evidence_kind_t;

/** One decision-time selection. The compact value has application-defined meaning. */
typedef struct {
    mu_evidence_kind_t kind; /**< Discriminator for record and value. */
    size_t source_revision;  /**< Same revision as the current model input. */
    size_t record;           /**< Result or error, input for CHANGED or UNCHECKED, zero for UNKNOWN. */
    mu_bytes_t value;        /**< Compact RESULT or ERROR diagnostic, empty if absent or inapplicable. */
} mu_decision_evidence_t;

/** @brief Select one listed fact during a synchronous main model prepare.
 * No allocation, raw output access, I/O or authorization. No inference from
 * a task string. The caller must know the exact key and time scope. A missing
 * detail outside the raw suffix requires an ordinary authorized lookup with
 * the selected reference. An ERROR in the suffix is already in the model
 * input and has no separate lookup reference.
 * @param[in] memory The same task's live descriptor, never shared across runs.
 * @param[in] request Current Host-issued MU_MODEL_REQUEST.
 * @param[in] key Exact nonempty object and check key without embedded NUL.
 * The caller provides UTF-8. Matching compares bytes without decoding.
 * @param[in] when LATEST asks for history. CURRENT allows reuse across a
 * rollback. AFTER_INPUT requires a known INPUT, even for identical bytes.
 * It considers only the last same-key update after that boundary. No update
 * yields UNCHECKED. A mismatched RESULT yields CHANGED. A version-matched
 * error EVENT yields ERROR, which alone proves neither a check verdict nor
 * successful execution. Other events and unversioned results yield UNKNOWN.
 * No earlier result can substitute.
 * Each INPUT starts a new interval. For a post-edit check the application
 * must identify all relevant writes and avoid marking mere reads as edits.
 * Untracked effects invalidate the input proof. No mode inspects the workspace.
 * @param[out] output Separate storage. Copy borrowed value bytes before returning
 * from prepare. The optional display expansion never replaces this compact value.
 * @return MU_OK even for UNKNOWN. MU_INVALID_ARGUMENT for null arguments,
 * an empty or NUL-containing key, invalid time, wrong request kind or zero ID,
 * MU_INVALID_STATE before a live view or in a frozen CHECKPOINT or NATIVE view,
 * MU_REQUEST_MISMATCH for a stale
 * model ID. On error output is unchanged.
 */
mu_result_t mu_decision_query(const mu_decision_memory_t *memory, const mu_request_t *request,
                              mu_bytes_t key, mu_evidence_time_t when, mu_decision_evidence_t *output);

/** @brief Check an exact source in the active evidence summary.
 * Pure, allocation-free comparison in the session's synchronous model or action
 * callback. This tests presentation only, never disk freshness or permission.
 * @param[in] memory Same task's live descriptor.
 * @param[in] model_id Host model request ID for this decision.
 * @param[in] name Nonempty exact source name, without embedded NUL.
 * @param[in] content Exact NUL-free text. NULL data with zero size selects
 * a deletion, distinct from an empty string. Borrow both spans for this call.
 * @return Nonzero only for a matching, fully displayed source. Returns zero
 * for invalid arguments, stale requests, missing or omitted sources, and
 * sources only present in the raw suffix. Checkpoint and Native views are historical.
 */
int mu_decision_source_visible(const mu_decision_memory_t *memory, size_t model_id,
                               mu_bytes_t name, mu_bytes_t content);

/** @brief Resolve one displayed observation in an already authorized tool call.
 * This is a read of past bytes only. It grants no permission and performs no
 * I/O or allocation. A successful lookup does not change the original status.
 * @param[in] memory Same task's descriptor, valid only in its synchronous execute.
 * @param[in] request Host-issued action from the model boundary that saw this view.
 * @param[in] revision Exact source_revision in the displayed mu_decision, even
 * when newer messages have been appended to a frozen CHECKPOINT or NATIVE view.
 * @param[in] record Absolute observation record listed in the view,
 * including an entry in a NATIVE state's prior_records.
 * @param[out] output Separate destination, borrowed only until execute returns.
 * Copy it to tool-owned storage before returning it to the Host.
 * @return MU_OK on a match, MU_INVALID_ARGUMENT for invalid arguments,
 * MU_INVALID_STATE outside a live view, MU_REQUEST_MISMATCH for stale or
 * unlisted references. On error output is unchanged.
 */
mu_result_t mu_decision_resolve(const mu_decision_memory_t *memory, const mu_request_t *request,
                                size_t revision, size_t record, mu_bytes_t *output);

#endif
