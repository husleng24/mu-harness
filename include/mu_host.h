#ifndef MU_HOST_H
#define MU_HOST_H

#include "mu_adapter.h"

/** @file mu_host.h
 * @brief Caller-funded execution with blocking and model-boundary drivers.
 */

/** Explicit authorization outcome; channel failure is not a policy denial. */
typedef enum {
    MU_HOST_AUTH_DENY,  /**< Do not execute; commit a denied observation unless cancelled. */
    MU_HOST_AUTH_ALLOW, /**< Permit this request only, subject to the final cancellation check. */
    MU_HOST_AUTH_ERROR  /**< Stop with a host authorization failure; do not execute or forge a denial. */
} mu_host_authorization_t;

/** Stages outside the infallible local kernel/adapter/history commit segment. */
typedef enum {
    MU_JOURNAL_ATTEMPT,  /**< Before prepare or authorized execute; not proof of execution. */
    MU_JOURNAL_OBSERVED, /**< Staged, associated external output; not yet accepted. */
    MU_JOURNAL_PUBLISHED /**< Accepted records, including USER and local rejections. */
} mu_journal_phase_t;

/** A synchronous, call-scoped write. Never retain any pointer from this view. */
typedef struct {
    mu_journal_phase_t phase; /**< Determines which fields are available. */
    size_t stream;            /**< Zero for main; separate nonzero auxiliary identities. */
    size_t first;             /**< Absolute start in this stream, USER at zero. */
    size_t generation;        /**< Committed generation at this stage. */
    const mu_request_t *request; /**< Claimed request on ATTEMPT only; otherwise NULL. */
    mu_context_t records;     /**< Delta only; empty on ATTEMPT. */
    size_t max_records;       /**< ATTEMPT: maximum output record count. */
    size_t max_bytes;         /**< ATTEMPT: maximum combined output payload bytes. */
    mu_bytes_t summary;       /**< PUBLISHED decision: active derived text, never a mere candidate. */
} mu_journal_entry_t;

/** Optional caller-owned synchronous journal. Its callbacks may perform I/O,
 * but cannot reenter a Host, modify inputs, or invoke external work on its behalf.
 * Each successful write must be durable before returning. Serialize all access.
 */
typedef struct {
    void *context; /**< Caller-owned state valid throughout the run. */
    size_t stream; /**< Use zero for a session; auxiliaries get separate streams. */
    /** @param[in,out] context Journal state.
     * @param[in] entry Borrowed event. ATTEMPT precedes external work, OBSERVED
     * may remain unaccepted, PUBLISHED follows local acceptance before new work.
     * @return Zero on success. Any failure stops this Host without replay.
     */
    int (*write)(void *context, const mu_journal_entry_t *entry);
    /** Non-NULL opts into reclaiming published prefixes on a successful rebuild.
     * Read exactly the given contiguous, committed, non-USER main records.
     * @param[in,out] context Journal state, bound to this run.
     * @param[in] first First absolute record index (at least one).
     * @param[in] count Number of records to return.
     * @param[out] records Caller-owned array of count entries.
     * @param[out] bytes Caller-owned backing for every returned payload.
     * @param[in] capacity Available bytes, with no implicit extension.
     * @return Zero for a complete copy. On failure discard both output buffers.
     */
    int (*read)(void *context, size_t first, size_t count, mu_record_t *records,
                unsigned char *bytes, size_t capacity);
} mu_host_journal_t;

/** Write-only journal for an entire interactive Host lifetime. The stream is
 * zero, first counts records across Runs in this instance, and each accepted
 * USER starts a new turn. Request IDs repeat. A new instance starts at zero
 * records even when the destination already contains persistent history.
 */
typedef struct {
    void *context; /**< Borrowed until successful session close. */
    /** Synchronous, serialized, same durability and non-reentry rules as
     * mu_host_journal_t. No callback arguments may be retained.
     * @param[in,out] context Bound application state.
     * @param[in] run_id Instance-local Run ordinal, also on every record.
     * @param[in] entry ATTEMPT, OBSERVED or PUBLISHED. USER, STEERING and
     * local rejections go directly to PUBLISHED.
     * @return Zero after durable acceptance. Failure freezes this instance
     * without replay or rollback of locally published records.
     */
    int (*write)(void *context, size_t run_id, const mu_journal_entry_t *entry);
} mu_turn_journal_t;

/** Per-run limits and policy, kept unchanged until Host termination and required
 * cleanup. Policy state and cancellation flags are caller-owned, not kernel state.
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
    const mu_host_journal_t *journal; /**< Optional borrowed descriptor; NULL preserves volatile semantics. */
    /** Observe a nonempty batch of newly committed public records; NULL disables observation.
     * Called synchronously on the driving thread after local publication.
     * USER, decisions and observations require prior kernel acceptance and
     * any private model commit. STEERING is a local input for a retrieved
     * model request, published before prepare without a kernel event. An optional
     * journal gets PUBLISHED first. Delivery still occurs if that write fails;
     * the journal error then remains primary. This is not proof of durability. A model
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
    /** Optional session-only user input for a model request. Called once after
     * a fully published action batch if the next model request was retrieved,
     * cancellation was not observed and the model output reservation succeeded.
     * Never called on the first request, after accepting one instruction in
     * this Run or in place of authorization. An empty reply leaves later
     * boundaries eligible.
     * Requires an adapter that supports MU_RECORD_STEERING. No Host reentry
     * or mutation of storage or descriptors. Same serialization as observe.
     * @param[in,out] context Caller state from steering_context.
     * @param[in] request_id The retrieved model request in this Run.
     * @return Empty for no input. Otherwise a valid, separate span, immutable
     * until the next observe/steer call or end of Run. The Host copies and publishes it
     * only if not cancelled and both input and model reservation fit. Invalid
     * spans fail with MU_HOST_ADAPTER. Publication means local acceptance, not
     * a provider call, successful delivery or permission to run an action.
     */
    mu_bytes_t (*steer)(void *context, size_t request_id);
    void *steering_context; /**< Borrowed for the duration of this synchronous session Run. */
    /** Optional private payload accompanying this session Run's USER. Only
     * the first model preparation borrows it. Keep it immutable until the Run
     * returns. Host never copies it to records, journals or observations.
     * Sender and adapter agree on format and size before submission. Empty
     * means absent. Invalid outside mu_host_session_run. */
    mu_bytes_t user_attachment;
    /** Optional synchronous application allowance shared by independent Runs.
     * Called at most once per model request, after local capacity checks and
     * before ATTEMPT or prepare. Nonzero admits one dispatch. Zero stops
     * with MU_HOST_BUDGET, without a model attempt or a fabricated decision.
     * The owner accounts for any reservation, including cancellation, and
     * serializes updates. No external work, Host reentry or changes to other
     * descriptors. NULL preserves normal dispatch. Zero-init and recompile. */
    int (*reserve_model)(void *context);
    void *budget_context; /**< Caller state, borrowed for this Run only. */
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
    MU_HOST_ABORTED,         /**< Caller abandoned a live Host without cancelling the kernel. */
    MU_HOST_JOURNAL,         /**< Durable write failed; external effects may be unknown. */
    MU_HOST_OBSERVER,        /**< Observer rejected delivery after records were committed. */
    MU_HOST_AUTHORIZATION,   /**< Authorization callback failed or returned an invalid outcome. */
    MU_HOST_BUDGET           /**< Application declined the next model dispatch. */
} mu_host_error_t;

/** Location of the first host failure, not a second kernel state machine. */
typedef enum {
    MU_HOST_STAGE_KERNEL,  /**< Kernel initialization, cancellation or request retrieval. */
    MU_HOST_STAGE_TASK,    /**< Initial task reservation or event submission. */
    MU_HOST_STAGE_MODEL,   /**< Model open, reservation, preparation, submission or commit. */
    MU_HOST_STAGE_TOOL,    /**< Tool open, reservation, execution or result submission. */
    MU_HOST_STAGE_CLEANUP, /**< Cleanup after otherwise successful host processing. */
    MU_HOST_STAGE_CALLER,  /**< Caller abandoned execution outside adapter callbacks. */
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
    mu_context_t context;     /**< Committed USER and hot suffix. Full history unless archival is enabled. */
    size_t archived_records;  /**< Read missing records [1, archived_records+1) from this run's journal. */
    mu_context_t pending;     /**< Uncommitted diagnostic records, including late cancelled results. */
    void *unclosed_model;      /**< Retained model handle on close failure; otherwise NULL. */
    void *unclosed_tool;       /**< Retained tool handle on close failure; otherwise NULL. */
    size_t context_generation; /**< Last successfully published model projection; zero initially. */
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
    mu_turn_journal_t private_log; /**< Optional journal bound for all Runs. */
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
/** As mu_host_session_init, additionally copying a required multi-turn writer.
 * A missing descriptor or write callback returns MU_INVALID_ARGUMENT without
 * binding the owner. No I/O until a Run. The application records its terminal
 * diagnostic after cleanup. This does not enable single-task journals,
 * prefix reclamation, or mutation of a frozen instance.
 * @param[in,out] session Stationary zero-initialized owner.
 * @param[in] model Copied descriptor with borrowed configuration.
 * @param[in] storage Copied descriptor with exclusive caller-owned storage.
 * @param[in] journal Copied writer whose context stays live until successful close.
 * @return MU_OK on success. Invalid arguments or a live owner leave the session unchanged.
 */
mu_result_t mu_host_session_init_logged(mu_host_session_t *session, const mu_model_adapter_t *model,
    const mu_host_storage_t *storage, const mu_turn_journal_t *journal);
/** Run a new USER through the same execution path as mu_host_run, with a fresh
 * kernel/tool instance and cumulative history. Model open occurs only on the
 * first Run and model close belongs to session_close. Record run_id starts at 1.
 * Only a retrieved COMPLETED with successful cleanup permits another Run. Any
 * other outcome freezes execution until explicit close, retaining diagnostics;
 * no missing tool observations are invented and no side effects are replayed.
 * This is an append-only identity projection; the single-task journal format
 * cannot represent repeated USERs and Run-local IDs, so config->journal must
 * be NULL (otherwise MU_INVALID_ARGUMENT). Only this entry accepts config->steer and a nonempty user_attachment.
 * Each accepted instruction is a separate, immediately observed session record
 * with the upcoming model request ID. It does not start another kernel Run.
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

/** Read-only identity context at a safe model boundary. No model preparation or
 * tool callback is outstanding. The preceding action batch is fully committed.
 * This is not permission to modify records, descriptors or native model state.
 */
typedef struct {
    size_t request_id;     /**< Already retrieved model request; its kernel step is consumed. */
    mu_context_t context; /**< USER and committed hot suffix, borrowed until next advance/abort. */
    size_t archived_records; /**< Already persisted and removed non-USER records; cuts use local indices. */
    const void *instance;  /**< Process-local identity, valid only for this start/stop lifecycle. */
    size_t generation;     /**< Currently committed projection generation. */
    size_t first_record;   /**< Current retained source suffix, initially one. */
} mu_host_model_boundary_t;

/** Candidate projection selected from Host-owned facts. Never edits the facts.
 * Source is the current boundary; indices must delimit complete interaction
 * groups. Original USER is always retained. All buffers must be separate from
 * Host/source/input storage. Summary is derived data, not original USER text.
 */
typedef struct {
    mu_host_model_boundary_t source; /**< Current live-instance snapshot, not a persistent token. */
    size_t first_record;             /**< Retain [first_record, source.context.count). */
    mu_bytes_t summary;              /**< Borrowed, immutable until replacement commits or Host stops. */
    mu_record_t *records;            /**< Caller-owned scratch array for the model projection. */
    size_t record_capacity;          /**< Array elements available; payloads borrow source/summary. */
} mu_host_context_t;

/** A model boundary is a live suspension; STOPPED is terminal, not resumable. */
typedef enum {
    MU_HOST_MODEL_BOUNDARY, /**< Next advance executes the already retrieved model request. */
    MU_HOST_STOPPED         /**< Cleanup attempted; inspect the independent Host result. */
} mu_host_event_kind_t;

/** Output of advance. Only the union member selected by kind is meaningful. */
typedef struct {
    mu_host_event_kind_t kind; /**< Selects model or result. */
    union {
        mu_host_model_boundary_t model; /**< Live boundary, not a kernel event. */
        mu_host_result_t result;        /**< Terminal result with original cleanup ownership. */
    } data; /**< Spans borrow caller storage, never transient driver state. */
} mu_host_event_t;

/** @brief Size of the opaque live Host control state, in bytes.
 * This excludes kernel/history storage and adapter resources. Use a separate
 * unsigned-char array or allocated byte region; no extra alignment is required.
 * State contains process-local ownership and pointers: never copy, move, persist,
 * inspect or modify a live representation. It is not a recovery format.
 * @return Nonzero byte capacity required by this build.
 */
size_t mu_host_state_size(void);

/** @brief Start one live Host without preparing a model or executing an action.
 * Validates all descriptors before mutation, initializes the kernel, copies task,
 * and opens adapters. Runtime initialization failure is saved for the first
 * advance/abort to clean up and deliver; MU_OK means a Host was created, not a
 * task succeeded.
 *
 * State and the three run storage areas must be mutually disjoint and must not
 * overlap borrowed descriptors or inputs. Descriptors and immutable borrowed data
 * remain unchanged; referenced resources stay valid through terminal delivery and
 * required cleanup. Mutable adapter/policy state follows its original contract.
 * task is only borrowed during this call. Instances and callbacks are serialized;
 * do not start a live instance or reenter any Host from an adapter/policy callback.
 * After MU_OK, eventually advance to STOPPED or call abort before releasing state.
 *
 * @param[out] state Non-NULL caller-owned byte region, not already live.
 * @param[in] state_size Actual accessible capacity, at least mu_host_state_size().
 * @param[in] config Non-NULL limits and caller policy.
 * @param[in] model Non-NULL model descriptor with every callback.
 * @param[in] tools Non-NULL tool descriptor with every callback.
 * @param[in] storage Non-NULL caller storage descriptor, as for mu_host_run().
 * @param[in] task Task bytes, copied before any adapter open; empty is valid.
 * @retval MU_OK Created state, including a pending runtime failure result.
 * @retval MU_INVALID_ARGUMENT Invalid required pointer, span or callback, or session-only steering configured.
 * @retval MU_STORAGE_TOO_SMALL Host control state capacity is insufficient.
 * @retval MU_SIZE_OVERFLOW A declared array size is unrepresentable.
 * @post Non-MU_OK leaves all storage unchanged and opens no adapters.
 */
mu_result_t mu_host_start(void *state, size_t state_size,
                          const mu_host_config_t *config,
                          const mu_model_adapter_t *model,
                          const mu_tool_adapter_t *tools,
                          const mu_host_storage_t *storage, mu_bytes_t task);

/** @brief Drive to the next model boundary or terminal result.
 * The first boundary precedes the first prepare. Advancing again explicitly
 * continues that retrieved request using unchanged committed history, then runs
 * its serial action batch until another model boundary or termination. Each
 * boundary is delivered once; this is not a polling/query operation. Output
 * reservation still precedes prepare/execute, but is not promised at a boundary.
 *
 * Cancellation is checked before continuing a suspended request. No work is
 * left borrowing callback inputs on return. Callers must not drive the kernel,
 * edit history or inject a summary by mutating the returned view; use the explicit
 * staging contract instead. Live suspension
 * neither reinitializes the kernel nor resets IDs or budgets.
 *
 * STOPPED delivers cleanup owners exactly once. Only start may reuse the state
 * afterward, with all prior ownership obligations satisfied. Advance/abort on
 * stopped or callback-active state returns MU_INVALID_STATE without callbacks.
 *
 * @param[in,out] state Initialized live state from a successful start.
 * @param[in] state_size Actual accessible capacity, at least mu_host_state_size().
 * @param[out] event Non-NULL separate destination, unchanged on API rejection.
 * @retval MU_OK A model boundary or terminal result was returned.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL.
 * @retval MU_STORAGE_TOO_SMALL Host control state capacity is insufficient.
 * @retval MU_INVALID_STATE State has stopped or a callback is active.
 */
mu_result_t mu_host_advance(void *state, size_t state_size, mu_host_event_t *event);

/** @brief Stage one explicit context rebuild at the current model boundary.
 * No model/tool callback, allocation or I/O occurs. A source from another live
 * instance, stale revision/generation/request, duplicate staging or non-group cut
 * is rejected without changing state. Tokens expire when their Host lifecycle
 * ends; do not reuse them after start reuses the byte region.
 *
 * The record array and summary stay valid through the next advance/abort. After
 * successful model acceptance/commit they stay valid until replaced or stopped.
 * Old buffers must also survive that advance. Failed/cancelled preparation never
 * publishes a new generation. Scratch contents may change during advance, even
 * on failure; the old selection survives a rejected rebuild. With journal.read,
 * a published replacement permits reclaiming the omitted prefix; new boundaries
 * use local indices, while the adapter and journal always use absolute indices.
 * Caller must not modify either candidate or active data while borrowed.
 *
 * @param[in,out] state Initialized Host suspended at a model boundary.
 * @param[in] state_size Actual accessible control capacity.
 * @param[in] context Non-NULL candidate; separate readable descriptor.
 * @return MU_OK when staged; MU_INVALID_ARGUMENT for malformed cuts/spans,
 * MU_INVALID_STATE for stale/active/stopped use, MU_STORAGE_TOO_SMALL for short
 * control/projection storage, or MU_SIZE_OVERFLOW. Rejection performs no work.
 */
mu_result_t mu_host_set_context(void *state, size_t state_size, const mu_host_context_t *context);

/** @brief Abandon a Host outside callbacks and attempt cleanup once.
 * Does not call mu_feed/mu_next, forge CANCEL/FINISH, or retry external work.
 * A live run reports MU_HOST_ABORTED at CALLER stage; an initialization failure
 * already pending preserves its original result. Cleanup failure retains the
 * first error and transfers unclosed owners. Delivery ends the Host lifecycle.
 * To request ordinary cancellation instead, set the shared flag and advance.
 *
 * @param[in,out] state Initialized, not yet stopped Host state.
 * @param[in] state_size Actual accessible capacity, at least mu_host_state_size().
 * @param[out] result Non-NULL separate destination; original result borrowing rules apply.
 * @retval MU_OK Terminal Host result delivered; cleanup may have failed.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL.
 * @retval MU_STORAGE_TOO_SMALL Host control state capacity is insufficient.
 * @retval MU_INVALID_STATE State has stopped or a callback is active.
 * @post Non-MU_OK leaves state/result unchanged and performs no callbacks.
 */
mu_result_t mu_host_abort(void *state, size_t state_size, mu_host_result_t *result);

/** @brief Execute one task through the supplied model and tool adapters.
 * Uses the same execution engine as start/advance, automatically continuing each
 * identity model boundary. No second loop executes models or tools.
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
 * span/array has NULL data, a tool description has an empty name, session-only
 * steering is configured or both authorization callbacks are configured.
 * @retval MU_SIZE_OVERFLOW Declared record/tool/model-action array sizing is unrepresentable.
 * @post Non-MU_OK returns leave all storage and result untouched and open no adapters.
 */
mu_result_t mu_host_run(const mu_host_config_t *config,
                        const mu_model_adapter_t *model,
                        const mu_tool_adapter_t *tools,
                        const mu_host_storage_t *storage,
                        mu_bytes_t task, mu_host_result_t *result);

#endif
