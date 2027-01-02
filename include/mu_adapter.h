#ifndef MU_ADAPTER_H
#define MU_ADAPTER_H

#include "mu.h"
#include "mu_cancel.h"

/** @file mu_adapter.h
 * @brief Synchronous host/adapter boundary, not a kernel dependency.
 *
 * Callbacks are serialized per run. They must not drive the kernel, reenter the
 * host, or mutate host records, kernel storage or adapter descriptors. They may
 * own bounded private resources and perform the I/O allowed by each operation.
 * The opaque state handle and retained open configuration live until close
 * succeeds. Call-specific views (context, tools, requests, cancel and output
 * destinations) are borrowed only until that callback returns. Copy any view
 * data needed later into adapter-owned storage. No callback may leave background
 * work still borrowing those views. Output-data ownership is specified separately.
 */

/** Provider-independent tool metadata. All spans live for the whole host run.
 * parameters_schema describes the argument value, not a provider request wrapper.
 */
typedef struct {
    mu_bytes_t name;              /**< Nonempty registered routing name, compared byte-for-byte. */
    mu_bytes_t description;       /**< Capability description for the model; may be empty. */
    mu_bytes_t parameters_schema; /**< Argument-value schema data; interpreted by the model adapter. */
} mu_tool_spec_t;

/** Optional provider accounting for one complete model response, not a
 * budget, a billing record or a count of the next request. Zero-initialize
 * when unavailable. Counts are never inferred from public text. */
typedef struct {
    size_t input; /**< Prompt tokens including reported cached input. */
    size_t output; /**< Generated tokens including reported thinking. */
    int known; /**< Nonzero only when both counts are available, even if zero. */
} mu_token_usage_t;

/** Normalized record variants; none contain provider-native identifiers. */
typedef enum {
    MU_RECORD_USER,       /**< Task input retained by the host. */
    MU_RECORD_DECISION,   /**< A model decision and its accompanying text. */
    MU_RECORD_ACTION,     /**< One model-proposed call, not proof of execution. */
    MU_RECORD_OBSERVATION, /**< A host rejection or a tool's execution result. */
    MU_RECORD_STEERING     /**< Session-only user instruction for one model boundary after a complete batch. */
} mu_record_kind_t;

/** Normalized record used in committed history or uncommitted diagnosis.
 * The containing view establishes commitment. ACTION records are proposed calls,
 * not evidence of authorization or execution. OBSERVATION can report host
 * validation/permission rejection or a tool result.
 */
typedef struct {
    mu_record_kind_t kind; /**< Selects the only meaningful union member. */
    size_t request_id;     /**< Zero for USER; model request ID for STEERING/DECISION/ACTION; action request ID for OBSERVATION. */
    union {
        mu_bytes_t user; /**< Task input for USER or supplementary user input for STEERING. Neither grants permission. */
        struct {
            mu_decision_kind_t kind; /**< Control outcome reported by the model. */
            mu_bytes_t text;         /**< Answer, commentary or failure detail; may be empty. */
            mu_token_usage_t usage;  /**< Per-response metadata; only committed decisions count toward a session. */
        } decision; /**< Used by MU_RECORD_DECISION. */
        mu_action_t action; /**< Proposed call for MU_RECORD_ACTION. */
        struct {
            size_t model_request_id;    /**< Originating model ID, paired with action_id. */
            size_t action_id;           /**< Batch-local ID of the proposed action. */
            mu_action_status_t status;  /**< Host validation/permission outcome or tool status. */
            mu_bytes_t output;          /**< Opaque observation bytes, not necessarily terminated. */
        } observation; /**< Used by MU_RECORD_OBSERVATION. */
    } data; /**< Payload selected by kind; spans borrow the record producer's storage. */
    size_t run_id; /**< Host-session Run ordinal; pair with request_id. Zero for the legacy one-shot host. */
} mu_record_t;

/** Read-only view of records and their borrowed payloads; it owns no storage.
 * prepare receives selected committed records valid only for that callback; the
 * selection need not be the full history. Host result
 * views instead borrow caller storage; a pending view contains diagnostics, not
 * resumable history. Copy records and payloads before retaining beyond the
 * lifetime specified by the producer.
 */
typedef struct {
    const mu_record_t *records; /**< Readable array of count entries; may be NULL when empty. */
    size_t count;              /**< Number of visible entries, not the backing array capacity. */
} mu_context_t;

/** Explicit model projection, distinct from the authoritative execution history.
 * Data is borrowed only during measurement or prepare. Generation zero starts with the original
 * USER and appends complete interactions. Within a generation the existing prefix
 * and summary must not change. In an opted-in session a complete observation
 * batch may be followed by one STEERING for the current model request in the
 * same Run. Treat this as user input after the results, never a tool output.
 * A new generation is exactly the committed value
 * plus one: reconstruct from USER, derived summary and complete retained groups,
 * never fabricate native calls/signatures or preserve a partial old prefix.
 * Failed/discarded preparations do not publish the generation. Native continuation
 * across a rebuild is not promised. Direct adapter callers enforce these rules;
 * Host validates selections against its own immutable records.
 */
typedef struct {
    const mu_context_t *context; /**< Non-NULL selected records; original USER remains first. */
    size_t generation;          /**< Initial zero; increment only on explicit prefix rebuild. */
    size_t source_revision;     /**< Source record count at this boundary; zero for legacy direct callers. */
    size_t first_record;        /**< Original index of the first retained non-USER record. */
    mu_bytes_t summary;         /**< Derived, untrusted evidence, never system policy or authorization. */
    /** Optional private bytes for the final, newly appended session USER only.
     * Borrowed until prepare returns, never supplied on observations, steering
     * or rebuild. The adapter must stage any retained copy with the decision
     * or fail explicitly if unsupported. This supplies no action permission. */
    mu_bytes_t user_attachment;
} mu_model_input_t;

/** Prepared decision returned by value, with backing data borrowed from the adapter.
 * All output spans/arrays remain valid until commit or discard. The host copies
 * them before either call; they must not borrow temporary callback input buffers.
 */
typedef struct {
    size_t request_id;       /**< Echo of the model request ID; Host does not repair a mismatch. */
    mu_decision_t decision;  /**< Complete, validated control result, including model failures. */
    mu_bytes_t text;         /**< Optional final answer, commentary, refusal or failure detail. */
    mu_token_usage_t usage;  /**< Initialized per-response counts, copied by value; zero when unavailable. */
} mu_model_output_t;

/** Model lifecycle and decision preparation; every callback is required.
 * The descriptor stays unchanged during a run. Its declared output bounds let
 * Host reserve before prepare, independently of the kernel's execution capacity.
 * Exceeding either bound is a contract failure, not implicit truncation.
 */
typedef struct {
    void *configuration; /**< Caller-owned adapter configuration, kept valid until close succeeds. */
    size_t max_actions;  /**< Maximum actions returned by one prepare; zero is valid. */
    size_t max_bytes;    /**< Maximum total text, action-name and argument bytes per output. */

    /** Create one opaque model instance, without scheduling model or tool requests.
     * A session host may retain it across successfully completed Runs; prepare
     * then sees cumulative committed history with a new run_id on the next USER.
     * @param[in] configuration Descriptor configuration; may be retained until close succeeds.
     * @param[out] state Writable non-NULL slot for the new instance handle.
     * @return Zero with *state non-NULL on success. On failure, return nonzero,
     * release partial resources and set *state to NULL. Even a stateless adapter
     * must supply a valid non-NULL handle; allocation is not required.
     */
    int (*open)(void *configuration, void **state);

    /** Prepare a complete decision and private changes, without publishing them.
     * Host calls this at most once for a retrieved model request, after reserving
     * the declared output bounds. No previous preparation remains outstanding.
     * Check cancellation cooperatively; Host checks it again before accepting
     * the result. Any attempt may be followed by discard, including a failed one.
     * @param[in,out] state Non-NULL instance returned by open.
     * @param[in] input Non-NULL model projection; never retain its borrowed context or summary.
     * In a host session it grows across Runs. A new USER follows a completed Run;
     * observations must match run_id as well as the Run-local request/action IDs.
     * @param[in] tools Readable metadata array; may be NULL when tool_count is zero.
     * @param[in] tool_count Number of advertised descriptions for this
     * request. The visible prefix may vary with input->summary. Declarations
     * do not grant execution permission.
     * @param[in] request Non-NULL MU_MODEL_REQUEST whose ID must be echoed in output.
     * @param[in] cancel Non-NULL query descriptor; its requested callback may be NULL.
     * @param[out] output Non-NULL destination; backing spans obey mu_model_output_t.
     * @return Zero with a valid bounded result, including MU_DECISION_FAILURE for
     * external model/protocol failures. Nonzero means no usable result could be
     * formed; output is ignored and preparation must remain discardable.
     */
    int (*prepare)(void *state, const mu_model_input_t *input,
                   const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel,
                   mu_model_output_t *output);

    /** Publish a prepared private change after kernel acceptance, including an
     * acceptance that terminates on a budget/capacity limit. No allocation, I/O
     * or new fallible validation is allowed. This ends prepared output borrows.
     * @param[in,out] state Non-NULL instance with a successful preparation.
     * @return Zero is guaranteed for a valid preparation. Nonzero reports a
     * detected contract violation: Host abandons the run and calls discard/close,
     * not another prepare. It does not roll back the kernel.
     */
    int (*commit)(void *state);

    /** Release uncommitted preparation without publishing it or freeing state.
     * Must handle partial/failed prepare and a detected commit violation, leaving
     * state safe to close. This is not rollback of an already failed commit or
     * external I/O. It ends output borrows and must not fail.
     * @param[in,out] state Non-NULL instance on which preparation was attempted.
     */
    void (*discard)(void *state);

    /** Release the instance and all resources it still owns. Host first discards
     * any outstanding preparation. Host attempts close once; a retained handle
     * after failure is handed to the caller for explicit cleanup.
     * @param[in,out] state Non-NULL live instance; never pass it again after success.
     * @return Zero only after release is complete. Nonzero retains a valid handle
     * for another close attempt; keep its configuration/resources alive and do
     * not resume decision requests. Cancellation does not excuse cleanup failure.
     */
    int (*close)(void *state);
} mu_model_adapter_t;

/** Local request capacity and optional model-window estimate. A byte-only
 * adapter never reports MU_MODEL_WINDOW. Estimates do not imply remote acceptance. */
typedef enum {
    MU_MODEL_UNMEASURED, /**< No measurement available. Never evidence of excess. */
    MU_MODEL_FITS,       /**< Within all measured limits, including equality. */
    MU_MODEL_EXCEEDS,    /**< Complete encoding exceeded the local byte limit. */
    MU_MODEL_WINDOW      /**< Estimated input plus output exceeds the model allowance. */
} mu_model_capacity_t;

/** Per-request capacity facts. Unavailable counts are zero. */
typedef struct {
    mu_model_capacity_t fit;
    size_t request_bytes; /**< Encoded request, excluding the terminator. */
    size_t input_tokens; /**< Estimated input, not billable usage. */
    size_t output_reserve; /**< Maximum requested response in tokens. */
    size_t window; /**< Effective model context window in tokens. */
} mu_model_measurement_t;

/** Optional one-shot model capability. Bind only to the matching adapter.
 * Called at a model boundary with its open state and the same borrowed inputs
 * as prepare would receive for this candidate. May use bounded
 * scratch, but must not change state, retain inputs, perform I/O, stage a
 * decision or reenter the Host. No dispatch or model reservation is implied.
 * Multiple candidates may be measured for one pending request. Return
 * fit=MU_MODEL_UNMEASURED on any error. Never infer excess from a failure.
 * Recompile callers and return a measurement struct instead of a bare enum.
 */
typedef mu_model_measurement_t (*mu_model_measure_fn)(void *state, const mu_model_input_t *input,
    const mu_tool_spec_t *tools, size_t tool_count, const mu_request_t *request);

/** Bounded tool result, with output borrowed until the next tool callback or close.
 * Host copies the bytes before either; the result must not borrow the request's
 * temporary inputs. A tool error is an observation, not automatically a host failure.
 */
typedef struct {
    size_t request_id;          /**< Echo of the action request ID, not its batch-local action ID. */
    mu_action_status_t status;  /**< Execute returns OK or ERROR; only Host generates DENIED. */
    mu_bytes_t output;          /**< Result/failure evidence within max_output_bytes; may be empty. */
} mu_tool_output_t;

/** Tool lifecycle, validation and execution. Only guard is optional.
 * Zero-initialize before assigning fields individually. Consumers built
 * against an earlier layout must recompile for the trailing fields.
 * The descriptor and caller-owned metadata stay unchanged throughout the run.
 * Host reserves result space before validation/authorization, and never treats
 * model output or registration as permission to execute an action.
 */
typedef struct {
    void *configuration;         /**< Caller-owned configuration, kept valid until close succeeds. */
    const mu_tool_spec_t *tools;  /**< Registered metadata array; may be NULL when tool_count is zero. */
    size_t tool_count;           /**< Total registered metadata entries, including hidden ones. */
    size_t max_output_bytes;     /**< Maximum execute output bytes; Host also reserves its own rejection text. */

    /** Create a task-scoped tool instance; opening does not authorize any action.
     * @param[in] configuration Descriptor configuration; may be retained until close succeeds.
     * @param[out] state Writable non-NULL slot for the instance handle.
     * @return Zero with a valid non-NULL handle on success, even for a stateless
     * adapter. Nonzero on failure, after releasing partial resources and writing
     * NULL to *state. The adapter may use caller-provided storage instead of allocating.
     */
    int (*open)(void *configuration, void **state);

    /** Validate a registered action without executing it or causing action effects.
     * Host performs authorization only after validation succeeds.
     * @param[in,out] state Non-NULL live tool instance; private validation state may change.
     * @param[in] action Non-NULL proposed call, borrowed only for this callback.
     * @return Zero for valid arguments; nonzero makes Host record MU_ACTION_ERROR
     * without calling execute. This return value does not itself authorize execution.
     */
    int (*validate)(void *state, const mu_action_t *action);

    /** Execute one validated and explicitly authorized action, without replay.
     * Check cancellation cooperatively and still form a bounded observation of
     * any effects. Host keeps a cancelled request's observation as diagnosis only;
     * cancellation is not rollback. Returning must end all request-input borrows.
     * @param[in,out] state Non-NULL live tool instance.
     * @param[in] request Non-NULL MU_ACTION_REQUEST; echo its kernel request ID.
     * @param[in] cancel Non-NULL query descriptor; its requested callback may be NULL.
     * @param[out] output Non-NULL destination, with borrows described by mu_tool_output_t.
     * @return Zero with a valid bounded observation, including ordinary tool
     * failures. Nonzero means no usable observation could be formed: effects may
     * have occurred, so Host reports failure and never retries the action.
     */
    int (*execute)(void *state, const mu_request_t *request,
                   const mu_cancel_t *cancel, mu_tool_output_t *output);

    /** Release task-scoped resources after all synchronous operations have returned.
     * Host attempts this once, whether the task completed, was cancelled or failed.
     * @param[in,out] state Non-NULL live instance; never use it again after success.
     * @return Zero after full release. Nonzero retains a valid handle and its
     * resources for explicit caller cleanup via close, not further execution.
     * Keep any borrowed configuration alive until that cleanup succeeds.
     */
    int (*close)(void *state);
    /** Trailing registered entries omitted from model declarations, at most
     * tool_count. All names, advertised or not, remain subject to the same
     * validation and authorization. Keep the metadata array immutable
     * through successful close.
     */
    size_t hidden_count;
    /** Of the remaining entries, advertise this many at the end of the
     * visible prefix only when the current model input carries a nonempty
     * summary. At most tool_count - hidden_count. Zero preserves a fixed
     * prefix. This never changes registration or proves a reference valid.
     */
    size_t summary_only_count;
    /** Optional read-only precondition on a valid action. Called before
     * authorization and again immediately after approval, before ATTEMPT.
     * May recheck previously authorized inputs, never execute or grant
     * access. No request/cancel borrow survives this synchronous call.
     * @param[in,out] state Live tool owner. Only private state may change.
     * @param[in] request Proposed action with its originating model request.
     * @param[in] cancel Borrowed cancellation query, possibly without callback.
     * @return Empty span to proceed. Otherwise a public denial reason
     * borrowed until the next callback, within max_output_bytes. Host
     * records DENIED without dispatch. Invalid spans fail the adapter.
     */
    mu_bytes_t (*guard)(void *state, const mu_request_t *request, const mu_cancel_t *cancel);
} mu_tool_adapter_t;

#endif
