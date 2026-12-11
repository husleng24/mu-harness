#ifndef MU_H
#define MU_H

#include <stddef.h>

/** @file mu.h
 * @brief Portable, allocation-free request/response kernel.
 *
 * Storage is a caller-owned unsigned char array. Its address must remain stable;
 * only the kernel may modify it until the instance is abandoned or finishes.
 * storage_size must not exceed the actual accessible allocation. State operations
 * require successful initialization; initialization does not revive old requests.
 * Calls on one instance must be serialized; independent instances share no state.
 * API objects and input spans must not overlap storage. Nonempty spans and arrays
 * must designate readable objects of the stated length for the duration of a call.
 * Output objects must be writable and separate from storage and other arguments.
 * No function performs I/O, allocates memory, or invokes a callback.
 * Length checks precede access to each storage region; they do not validate an
 * arbitrary non-NULL pointer or recover an uninitialized/corrupted instance.
 */

/** A byte span, not necessarily NUL-terminated.
 * Ownership and lifetime are specified by the containing API.
 */
typedef struct {
    const unsigned char *data; /**< Readable bytes; NULL is allowed only for size 0. */
    size_t size;               /**< Byte count, without an implicit terminator. */
} mu_bytes_t;

/** API outcome, separate from task completion and mu_status_t. */
typedef enum {
    MU_OK,                /**< Call accepted; inspect the task or host outcome separately. */
    MU_INVALID_ARGUMENT,  /**< A required pointer is NULL or a checked value is malformed. */
    MU_INVALID_STATE,     /**< The operation is not allowed at the current task phase. */
    MU_REQUEST_MISMATCH,  /**< A result ID differs from the outstanding request ID. */
    MU_NO_REQUEST,        /**< Initial input or an external result is still awaited. */
    MU_STORAGE_TOO_SMALL, /**< The supplied length cannot contain the required arena. */
    MU_SIZE_OVERFLOW      /**< Checked size arithmetic cannot be represented by size_t. */
} mu_result_t;

/** Coarse status for inspection, not a substitute for retrieving requests. */
typedef enum {
    MU_READY,   /**< An external request or immutable FINISH notification is pending. */
    MU_WAITING, /**< Waiting for USER_INPUT or the result of a retrieved request. */
    MU_DONE,    /**< COMPLETED, REFUSED or CANCELLED notification has been retrieved. */
    MU_ERROR    /**< A failure notification has been retrieved. */
} mu_status_t;

/** Immutable task outcome delivered by MU_FINISH; never a host failure code. */
typedef enum {
    MU_COMPLETED,          /**< The model declared completion; the user goal is not verified. */
    MU_REFUSED,            /**< The model explicitly refused the task. */
    MU_CANCELLED,          /**< Cancellation was accepted before another terminal decision. */
    MU_MODEL_FAILURE,      /**< The model adapter reported a decision/protocol failure. */
    MU_BUDGET_EXHAUSTED,   /**< Another external request would exceed max_steps. */
    MU_CAPACITY_EXHAUSTED, /**< A proposed action batch exceeds the configured capacity. */
    MU_RUNTIME_ERROR       /**< Reserved kernel failure; no current valid-call path emits it. */
} mu_finish_reason_t;

/** Explicit per-instance budgets; zero values are valid, with no hidden defaults.
 * mu_init() copies these values; the caller need not retain the configuration.
 */
typedef struct mu_config {
    size_t max_steps;    /**< Maximum retrieved model/action requests; FINISH costs no step. */
    size_t max_actions;  /**< Maximum actions in one batch; zero still permits direct completion. */
    size_t action_bytes; /**< Total name/argument bytes in one batch, excluding descriptors. */
} mu_config_t;

/** Opaque tool arguments and a nonempty name. id is nonzero and unique within a
 * decision batch. The pair (originating model request ID, id) identifies an action
 * throughout the host history; it is not a provider's native call identifier.
 */
typedef struct {
    size_t id;            /**< Nonzero batch-local identifier, not a kernel request ID. */
    mu_bytes_t name;       /**< Nonempty tool routing name; no authorization is implied. */
    mu_bytes_t arguments;  /**< Opaque tool input; may be empty. */
} mu_action_t;

/** A model's control decision, independent of any accompanying text. */
typedef enum {
    MU_DECISION_ACTIONS,  /**< Propose a nonempty batch for serial execution. */
    MU_DECISION_COMPLETE, /**< Declare completion without actions. */
    MU_DECISION_REFUSE,   /**< Refuse without actions. */
    MU_DECISION_FAILURE   /**< Report a model/transport/protocol failure without actions. */
} mu_decision_kind_t;

/** Control-only decision. Text and observations belong to the host.
 * ACTIONS requires a nonempty array; other kinds require count == 0 and
 * actions == NULL. The kernel copies a fitting batch before accepting it.
 * An excessive count is handled before accessing the array. Otherwise the entire
 * batch is checked before copying: malformed input rejects the call, byte-length
 * arithmetic overflow returns MU_SIZE_OVERFLOW, and capacity exhaustion finishes
 * the task without issuing any action from that batch.
 */
typedef struct {
    mu_decision_kind_t kind;     /**< Selects a batch or a terminal decision. */
    const mu_action_t *actions;  /**< Input array for ACTIONS; otherwise NULL. */
    size_t count;               /**< Array length for ACTIONS; otherwise zero. */
} mu_decision_t;

/** Observation status; every value permits the kernel to continue the batch. */
typedef enum {
    MU_ACTION_OK,    /**< The tool reported success; not proof of the user goal. */
    MU_ACTION_ERROR, /**< Tool execution or host validation failed. */
    MU_ACTION_DENIED /**< Host authorization was denied; execute was not called. */
} mu_action_status_t;

/** Events accepted through mu_feed(), subject to its phase and ID checks. */
typedef enum {
    MU_USER_INPUT,    /**< Start the single task; its text stays in host storage. */
    MU_MODEL_RESULT,  /**< Report a retrieved model request's control decision. */
    MU_ACTION_RESULT, /**< Report a retrieved action request's status. */
    MU_CANCEL         /**< Invalidate outstanding work without undoing side effects. */
} mu_event_kind_t;

/** Input event. Only the selected union member is read.
 * request_id must match the retrieved request for result events; it must be zero
 * for USER_INPUT and CANCEL. USER_INPUT carries no context into the kernel.
 */
typedef struct mu_event {
    mu_event_kind_t kind; /**< Selects the event payload and legal task phase. */
    size_t request_id;    /**< Retrieved request ID for results; zero for USER_INPUT/CANCEL. */
    union {
        mu_decision_t decision;          /**< Used only by MU_MODEL_RESULT. */
        mu_action_status_t action_status; /**< Used only by MU_ACTION_RESULT. */
    } data; /**< Ignored for USER_INPUT and CANCEL. */
} mu_event_t;

/** Output variants returned by mu_next(). */
typedef enum {
    MU_MODEL_REQUEST,  /**< Ask the host for a decision using its committed context. */
    MU_ACTION_REQUEST, /**< Ask the host to validate, authorize and execute one action. */
    MU_FINISH          /**< Deliver the task outcome once; no response is expected. */
} mu_request_kind_t;

/** Output request. id is nonzero for external requests and zero for FINISH.
 * Action spans borrow storage until the next mu_feed, mu_next, or mu_init call;
 * copy them before retaining them beyond that boundary. Scalars are returned by value.
 * FINISH is a notification of an already immutable result, not an executable action.
 */
typedef struct mu_request {
    mu_request_kind_t kind; /**< Selects the request payload. */
    size_t id;              /**< Nonzero, instance-unique external request ID; zero for FINISH. */
    union {
        struct {
            size_t model_request_id; /**< Model request that produced this action batch. */
            mu_action_t action;      /**< Copied scalar data with arena-borrowed byte spans. */
        } action; /**< Used only by MU_ACTION_REQUEST. */
        mu_finish_reason_t finish; /**< Used only by MU_FINISH. */
    } data; /**< Ignored for MU_MODEL_REQUEST. */
} mu_request_t;

/** @brief Compute arena bytes, including private metadata, without initializing it.
 * @param[in] config Non-NULL budgets used by the subsequent mu_init() call.
 * @param[out] required_size Non-NULL size destination; unchanged on error.
 * @retval MU_OK The required byte count was written.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL.
 * @retval MU_SIZE_OVERFLOW The configured layout cannot be represented by size_t.
 */
mu_result_t mu_storage_size(const mu_config_t *config, size_t *required_size);

/** @brief Initialize one task without requiring extra arena alignment.
 * Before reinitialization, settle old borrows and external resources; request IDs
 * restart for the new instance. Success leaves MU_WAITING for USER_INPUT:
 * mu_next() returns MU_NO_REQUEST and CANCEL is rejected with MU_INVALID_STATE.
 * @param[out] storage Non-NULL caller-owned byte arena; untouched on error.
 * @param[in] storage_size Accessible bytes, at least the size from mu_storage_size().
 * @param[in] config Non-NULL budgets, copied rather than retained.
 * @retval MU_OK The instance was initialized.
 * @retval MU_INVALID_ARGUMENT storage or config is NULL.
 * @retval MU_STORAGE_TOO_SMALL The arena cannot hold the configured layout.
 * @retval MU_SIZE_OVERFLOW The configured layout size is unrepresentable.
 */
mu_result_t mu_init(void *storage, size_t storage_size, const mu_config_t *config);

/** @brief Report an event without retaining its input buffers.
 * USER_INPUT is accepted only once, before any task request. A result is accepted
 * only while waiting for a retrieved request of the corresponding kind. Accepted
 * model decisions queue serial actions or FINISH; action results queue the next
 * action, or a new model request after the batch. Scheduling obeys the budget.
 * CANCEL is accepted after USER_INPUT but only before a terminal decision. That
 * decision rejects all subsequent events, even before FINISH is retrieved.
 * Every non-MU_OK result leaves storage unchanged. Accepted capacity/budget
 * exhaustion generates FINISH instead of an API error; a batch is never partly
 * copied. Batch validation/capacity checks precede the next action's step check.
 * @param[in,out] storage Non-NULL initialized, caller-unmodified byte arena.
 * @param[in] storage_size Actual accessible arena length, checked before region access.
 * @param[in] event Non-NULL event; selected payload and spans are borrowed only for this call.
 * @retval MU_OK The event was accepted; task success is not implied.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL or the selected event data is malformed.
 * @retval MU_INVALID_STATE The event kind is not applicable at the current phase.
 * @retval MU_REQUEST_MISMATCH A result has the expected kind but the wrong request ID.
 * @retval MU_STORAGE_TOO_SMALL The supplied length cannot contain the initialized arena.
 * @retval MU_SIZE_OVERFLOW Action byte-length accumulation overflowed.
 */
mu_result_t mu_feed(void *storage, size_t storage_size, const mu_event_t *event);

/** @brief Retrieve a pending request or FINISH exactly once.
 * External requests receive increasing, nonzero size_t IDs and consume one step.
 * FINISH has ID zero and costs no step. Retrieving FINISH only consumes the
 * notification; its outcome was already immutable. See mu_request_t for borrows.
 * @param[in,out] storage Non-NULL initialized arena, under the mu_feed() storage rules.
 * @param[in] storage_size Actual accessible arena length.
 * @param[out] request Non-NULL destination, separate from storage.
 * @retval MU_OK A request was returned; inspect its kind before reading its payload.
 * @retval MU_NO_REQUEST Initial input or an external result is awaited.
 * @retval MU_INVALID_STATE FINISH has already been retrieved.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL.
 * @retval MU_STORAGE_TOO_SMALL The supplied length cannot contain the initialized arena.
 * @post On any non-MU_OK return, both storage and *request remain unchanged.
 */
mu_result_t mu_next(void *storage, size_t storage_size, mu_request_t *request);

/** @brief Inspect status without consuming a request or changing the instance.
 * The coarse mu_status_t values must not be used to reconstruct scheduling.
 * @param[in] storage Non-NULL initialized arena, under the mu_feed() storage rules.
 * @param[in] storage_size Actual accessible arena length.
 * @param[out] status Non-NULL destination; unchanged on error.
 * @retval MU_OK The status was written, including when a task has terminated.
 * @retval MU_INVALID_ARGUMENT A required pointer is NULL.
 * @retval MU_STORAGE_TOO_SMALL The supplied length cannot contain the initialized arena.
 */
mu_result_t mu_get_status(const void *storage, size_t storage_size, mu_status_t *status);

#endif
