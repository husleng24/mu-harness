#ifndef MU_HOST_H
#define MU_HOST_H

#include "mu_adapter.h"

/** @file mu_host.h
 * @brief Caller-funded, synchronous reference host with no provider-specific paths.
 */

/** Per-run execution limits and caller policy, kept unchanged during mu_host_run().
 * Policy state and cancellation flags are caller-owned; they are not kernel state.
 */
typedef struct {
    mu_config_t kernel; /**< Budgets used to initialize a fresh, single-task kernel instance. */
    mu_cancel_t cancel; /**< Optional cooperative query; may be called repeatedly per request. */
    /** Authorize a registered, validated action; NULL denies every eligible action.
     * Host calls this at most once for that action, after reserving result space.
     * It may signal cancellation via caller-owned state but must not mutate the
     * action, host storage or run descriptors. Approval does not guarantee execute
     * will be called: a subsequent cancellation check may stop it first.
     * @param[in,out] context Caller policy state, passed from authorization_context.
     * @param[in] action Non-NULL validated action, borrowed only for this callback.
     * @return Nonzero to authorize execution; zero to record MU_ACTION_DENIED.
     */
    int (*authorize)(void *context, const mu_action_t *action);
    void *authorization_context; /**< Passed unchanged to authorize; keep valid during the run. */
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
    MU_HOST_CLEANUP          /**< Cleanup failed without an earlier host error. */
} mu_host_error_t;

/** Location of the first host failure, not a second kernel state machine. */
typedef enum {
    MU_HOST_STAGE_KERNEL,  /**< Kernel initialization, cancellation or request retrieval. */
    MU_HOST_STAGE_TASK,    /**< Initial task reservation or event submission. */
    MU_HOST_STAGE_MODEL,   /**< Model open, reservation, preparation, submission or commit. */
    MU_HOST_STAGE_TOOL,    /**< Tool open, reservation, execution or result submission. */
    MU_HOST_STAGE_CLEANUP  /**< Cleanup after otherwise successful host processing. */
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
 * Host processes no cancellation or new request between acceptance and publication.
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
 * span/array has NULL data, or a tool description has an empty name.
 * @retval MU_SIZE_OVERFLOW Declared record/tool/model-action array sizing is unrepresentable.
 * @post Non-MU_OK returns leave all storage and result untouched and open no adapters.
 */
mu_result_t mu_host_run(const mu_host_config_t *config,
                        const mu_model_adapter_t *model,
                        const mu_tool_adapter_t *tools,
                        const mu_host_storage_t *storage,
                        mu_bytes_t task, mu_host_result_t *result);

#endif
