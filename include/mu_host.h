#ifndef MU_HOST_H
#define MU_HOST_H

#include "mu_adapter.h"

/** @file mu_host.h
 * @brief Caller-funded, synchronous reference host with no provider-specific paths.
 */

/** Explicit authorization outcome; channel failure is not a policy denial. */
typedef enum {
    MU_HOST_AUTH_DENY,  /**< Do not execute; commit a denied observation unless cancelled. */
    MU_HOST_AUTH_ALLOW, /**< Permit this request only, subject to the final cancellation check. */
    MU_HOST_AUTH_ERROR  /**< Stop with a host authorization failure; do not execute or forge a denial. */
} mu_host_authorization_t;

/** Per-run execution limits and caller policy, kept unchanged during mu_host_run().
 * Initialize the entire object, for example with a zero or designated initializer.
 * Policy state and cancellation flags are caller-owned; they are not kernel state.
 */
typedef struct {
    mu_config_t kernel; /**< Budgets used to initialize a fresh, single-task kernel instance. */
    mu_cancel_t cancel; /**< Optional cooperative query; may be called repeatedly per request. */
    /** Authorize a registered, validated action; NULL denies every eligible action
     * unless authorize_request is configured instead. Host calls this at most once for that action, after reserving result space.
     * It may signal cancellation via caller-owned state but must not mutate the
     * action, host storage or run descriptors. Approval does not guarantee execute
     * will be called: a subsequent cancellation check may stop it first.
     * @param[in,out] context Caller policy state, passed from authorization_context.
     * @param[in] action Non-NULL validated action, borrowed only for this callback.
     * @return Nonzero to authorize execution; zero to record MU_ACTION_DENIED.
     */
    int (*authorize)(void *context, const mu_action_t *action);
    void *authorization_context; /**< Passed unchanged to either authorization callback; valid during the run. */
    /** Observe a nonempty batch of newly committed public records; NULL disables observation.
     * Called synchronously on the mu_host_run() thread after kernel acceptance,
     * private model commit (if any), and public history publication. A model
     * decision and all its proposed actions form one batch; proposals are not
     * execution or authorization evidence. Every committed record is offered
     * once, in order, including the initial USER. Pending diagnostics and private
     * protocol state are never offered. The final outcome and cleanup facts are
     * available only in the returned mu_host_result_t, not through this callback.
     *
     * The callback must not mutate descriptors, host storage or records, reenter
     * this run, or execute proposed actions. It may update caller policy state,
     * including cooperative cancellation, observed at the usual run boundaries.
     * Payloads may contain sensitive user text, arguments and file contents;
     * display/logging policy and terminal escaping belong to the observer.
     * @param[in,out] context Caller state from observer_context.
     * @param[in] records Non-NULL view of only this batch. The view and all its
     * payloads are borrowed for this callback only; copy before asynchronous use.
     * @return Zero on success. Nonzero stops scheduling with MU_HOST_OBSERVER;
     * cleanup still runs. Published records remain committed, the callback is
     * not retried, and no cancellation or FINISH is fabricated. Even if a final
     * decision was accepted, an unretrieved FINISH is not reported as retrieved.
     */
    int (*observe)(void *context, const mu_context_t *records);
    void *observer_context; /**< Passed unchanged to observe; keep valid during the run. */
    /** Request-aware alternative to authorize; configuring both is an API error.
     * Called once for a registered, validated ACTION_REQUEST after reserving its
     * result. The request and all payloads are borrowed for this callback only.
     * Its kernel ID is unique only within this run; a frontend must also bind
     * responses to its own run identity. Same serialization/mutation restrictions
     * as authorize apply. Cancellation uses config.cancel and is checked again
     * before execution, including after an ALLOW. ERROR or an invalid enum value
     * stops scheduling with MU_HOST_AUTHORIZATION, without a denied observation.
     * @param[in,out] context Caller state from authorization_context.
     * @param[in] request Non-NULL validated ACTION_REQUEST with full correlation.
     * @return Explicit authorization outcome, never evidence of execution.
     */
    mu_host_authorization_t (*authorize_request)(void *context, const mu_request_t *request);
} mu_host_config_t;

/** Separate, nonoverlapping caller-owned storage, valid until all result views
 * are released. records is a properly aligned array of mu_record_t. Byte pools
 * need no extra alignment. Capacity is measured in records or bytes as named.
 */
typedef struct {
    unsigned char *kernel; /**< Non-NULL arena, with the ownership/alignment rules of mu.h. */
    size_t kernel_size;    /**< Actual accessible arena bytes; insufficiency is a host run failure. */
    mu_record_t *records;  /**< Writable typed array; NULL is valid only at zero capacity. */
    size_t record_capacity; /**< Array capacity in records, not bytes. */
    unsigned char *bytes;  /**< Writable payload pool; NULL is valid only at zero capacity. */
    size_t byte_capacity;  /**< Actual accessible payload bytes, with no implicit growth. */
} mu_host_storage_t;

/** Host completion is distinct from both API acceptance and task success. */
typedef enum {
    MU_HOST_KERNEL_FINISH, /**< FINISH was retrieved and all required cleanup succeeded. */
    MU_HOST_FAILURE        /**< Host could not continue or clean up; it abandoned the kernel. */
} mu_host_result_kind_t;

/** First host failure category, with stage providing the responsible subsystem. */
typedef enum {
    MU_HOST_NO_ERROR,        /**< No host failure; the kernel may still have reported task failure. */
    MU_HOST_INITIALIZATION,  /**< Kernel initialization or adapter open failed. */
    MU_HOST_CAPACITY,        /**< Task/result history could not be reserved before external work. */
    MU_HOST_ADAPTER,         /**< A callback failed to form a usable bounded result. */
    MU_HOST_KERNEL_REJECTED, /**< A scheduled host operation was unexpectedly rejected by the kernel. */
    MU_HOST_COMMIT,          /**< Model commit violated its guaranteed-success contract. */
    MU_HOST_CLEANUP,         /**< Cleanup failed without an earlier host error. */
    MU_HOST_OBSERVER,        /**< Observer rejected delivery after records were committed. */
    MU_HOST_AUTHORIZATION    /**< Authorization callback failed or returned an invalid outcome. */
} mu_host_error_t;

/** Location of the first host failure, not a second kernel state machine. */
typedef enum {
    MU_HOST_STAGE_KERNEL,  /**< Kernel initialization, cancellation or request retrieval. */
    MU_HOST_STAGE_TASK,    /**< Initial task reservation or event submission. */
    MU_HOST_STAGE_MODEL,   /**< Model open, reservation, preparation, submission or commit. */
    MU_HOST_STAGE_TOOL,    /**< Tool open, reservation, execution or result submission. */
    MU_HOST_STAGE_CLEANUP, /**< Cleanup after otherwise successful host processing. */
    MU_HOST_STAGE_OBSERVER, /**< Delivery of already committed public records. */
    MU_HOST_STAGE_AUTHORIZATION /**< Request-aware authorization, before tool execution. */
} mu_host_stage_t;

/** Run result returned without allocation, even if history is full.
 * A host failure never authorizes resuming the abandoned kernel. Record views and
 * all their payloads borrow caller storage until it is reused, not adapter buffers.
 * An unclosed handle remains caller-owned: use the same adapter's close for
 * explicit cleanup, retain its configuration/resources until success, and never
 * use that handle again after successful close. Later cleanup failure preserves
 * the first error/stage/kernel_error and is additionally visible in these handles.
 */
typedef struct {
    mu_host_result_kind_t kind; /**< Whether kernel delivery/cleanup succeeded or Host failed. */
    mu_host_error_t error;     /**< First host error; NO_ERROR only for KERNEL_FINISH. */
    mu_host_stage_t stage;     /**< First failure location; meaningful only if error is not NO_ERROR. */
    mu_result_t kernel_error;  /**< First failure's kernel API code, or MU_OK if none was reported. */
    int has_finish;            /**< Nonzero only when Host actually retrieved a FINISH notification. */
    mu_finish_reason_t finish; /**< Original kernel outcome; meaningful only when has_finish is nonzero. */
    size_t request_id;         /**< Last retrieved external request ID, or zero if there was none. */
    int tool_executed;         /**< Whether execute was called for request_id; not proof of its effects. */
    int observation_missing;   /**< Executed tool supplied no usable bounded observation; only metadata survives. */
    mu_context_t context;     /**< Committed history only; a failed task can still have committed actions. */
    mu_context_t pending;     /**< Uncommitted diagnostic records, including late cancelled results. */
    void *unclosed_model;      /**< Retained model handle on close failure; otherwise NULL. */
    void *unclosed_tool;       /**< Retained tool handle on close failure; otherwise NULL. */
} mu_host_result_t;

/** Caller-funded session owner. Initialize to zero and use only the operations
 * below; fields are Host-managed implementation state, not a second state API.
 * Do not copy/move a live owner, reinitialize it, or reuse its storage. All calls
 * and callbacks are serialized; no operation allocates Host heap memory or does
 * external I/O except through the supplied adapter/policy callbacks.
 */
typedef struct {
    mu_model_adapter_t private_model; /**< Frozen descriptor; configuration borrowed until close. */
    mu_host_storage_t private_storage; /**< Caller storage, borrowed until close and view release. */
    void *private_state; /**< Retained native model instance; never inspected by callers. */
    size_t private_records; /**< Committed prefix maintained only by Host. */
    size_t private_bytes; /**< Committed byte cursor maintained only by Host. */
    size_t private_run; /**< Monotonic context-local Run identity. */
    int private_initialized; /**< Owner lifecycle, maintained only by Host. */
    int private_ready; /**< Whether a new Run may be admitted. */
} mu_host_session_t;
/** Bind an empty zero-initialized owner to caller storage and a model descriptor.
 * Does not open adapters or write storage; descriptor/storage validity is checked
 * before each run, as for mu_host_run. Model configuration stays immutable/live
 * until close, even between Runs. Storage must not alias the owner or descriptors.
 * @param[in,out] session Stationary, zero-initialized owner for the new session.
 * @param[in] model Descriptor copied by value; its configuration is borrowed until successful close.
 * @param[in] storage Descriptor copied by value; its backing areas remain caller-owned and exclusive.
 * @return MU_OK; MU_INVALID_ARGUMENT for NULL pointers; MU_INVALID_STATE if live.
 * Failure leaves owner and storage unchanged.
 */
mu_result_t mu_host_session_init(mu_host_session_t *session, const mu_model_adapter_t *model,
                                 const mu_host_storage_t *storage);
/** Run a new USER through the same execution path as mu_host_run, with a fresh
 * kernel/tool instance and cumulative history. Model open occurs only on the
 * first Run and model close belongs to session_close. Record run_id starts at 1.
 * Only a retrieved COMPLETED with successful cleanup permits another Run. Any
 * other outcome freezes execution until explicit close, retaining diagnostics;
 * no missing tool observations are invented and no side effects are replayed.
 * API rejection leaves owner/storage/result unchanged. Observer sees only newly
 * committed records. Result context includes prior Runs; pending is diagnosis.
 * unclosed_model is always NULL because the session owns the model; a failed
 * tool close still returns unclosed_tool, which the caller must explicitly close
 * before releasing its configuration or session storage. Result/view borrows
 * expire on the next admitted Run or session close. All other run rules apply.
 * @param[in,out] session Ready owner with unchanged model configuration and backing storage.
 * @param[in] config Limits and policy callbacks borrowed for this synchronous Run only.
 * @param[in] tools Per-Run descriptor; keep its configuration alive through successful tool cleanup.
 * @param[in] task Borrowed USER bytes, copied before dispatch; an empty span is valid.
 * @param[out] result Non-NULL result destination, written only on MU_OK.
 * @return mu_host_run API outcomes; MU_INVALID_STATE for an uninitialized/frozen
 * owner or exhausted Run identities. MU_OK is not proof of task success.
 */
mu_result_t mu_host_session_run(mu_host_session_t *session, const mu_host_config_t *config,
    const mu_tool_adapter_t *tools, mu_bytes_t task, mu_host_result_t *result);
/** Query only between synchronous operations; no state inference is required.
 * @param[in] session Owner to query, or NULL. Does not check provider access or remaining quota.
 * @return Nonzero if a new Run can be admitted; zero for NULL/closed/frozen owners.
 */
int mu_host_session_ready(const mu_host_session_t *session);
/** Borrow committed records only between Runs, never concurrently with run.
 * @param[in] session Idle owner, including a frozen session, or NULL.
 * @return Empty for NULL/closed owners. Payloads borrow caller storage; view
 * expires on the next admitted Run or close. Pending diagnostics are excluded.
 */
mu_context_t mu_host_session_context(const mu_host_session_t *session);
/** Close the model once; no execution is retried. NULL/closed owners succeed.
 * Nonzero retains the entire owner and configuration for explicit cleanup only;
 * no further Runs are allowed. Caller storage is never freed or cleared.
 * @param[in,out] session Idle owner to release, or NULL. Success ends the configuration borrow.
 * @return Zero after release, nonzero on model cleanup failure.
 */
int mu_host_session_close(mu_host_session_t *session);

/** @brief Execute one task through the supplied model and tool adapters.
 * Nonempty arrays/spans must be valid. Configurations, descriptors, task data and
 * result must be separate from the three storage areas. Storage must not be in
 * use by an earlier run; callbacks follow the serialized mu_adapter.h contract.
 *
 * Each retrieved model/action request invokes prepare/execute at most once, and
 * may invoke neither if reservation or policy checks prevent execution. Host does
 * not retry external work or cleanup. Cancellation queries may be repeated by
 * Host and adapters within one request; they are not execution attempts.
 *
 * Validated actions require explicit authorization. Reservations precede external
 * work; kernel acceptance precedes private commit and host-history publication.
 * Host processes no cancellation, observer callback or new request between
 * acceptance and publication. Optional observation runs after publication, not
 * during adapter preparation or cleanup; it adds no host allocation or I/O.
 * Host failures stop scheduling without forging CANCEL/FINISH. The host itself
 * allocates no heap and performs no I/O; callbacks may do so where permitted.
 *
 * @param[in] config Non-NULL per-run limits and policy; keep the descriptor unchanged.
 * @param[in] model Non-NULL model descriptor; every callback is required, even for direct completion.
 * @param[in] tools Non-NULL tool descriptor with required callbacks, even when tool_count is zero.
 * @param[in] storage Non-NULL capacity descriptor; backing areas are written by Host/kernel.
 * @param[in] task Borrowed task bytes, copied before dispatch; an empty span is valid.
 * @param[out] result Non-NULL destination; valid after MU_OK, unchanged on API rejection.
 * @retval MU_OK A run result was returned, not necessarily success. Inspect kind,
 * error and has_finish; read finish only if has_finish is nonzero. Kernel sizing
 * and initialization errors are reported here as host failures, with kernel_error.
 * @retval MU_INVALID_ARGUMENT A required pointer/callback is NULL, a nonempty
 * span/array has NULL data, a tool description has an empty name, or both
 * authorization callbacks are configured.
 * @retval MU_SIZE_OVERFLOW Declared record/tool/model-action array sizing is unrepresentable.
 * @post Non-MU_OK returns leave all storage and result untouched and open no adapters.
 */
mu_result_t mu_host_run(const mu_host_config_t *config,
                        const mu_model_adapter_t *model,
                        const mu_tool_adapter_t *tools,
                        const mu_host_storage_t *storage,
                        mu_bytes_t task, mu_host_result_t *result);

#endif
