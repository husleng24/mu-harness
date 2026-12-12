#ifndef MU_TUI_WORKER_H
#define MU_TUI_WORKER_H
#include "task.h"
#include "conversation.h"
/** @file worker.h
 * @brief One synchronous Host on a worker thread with a bounded immutable mirror.
 */
/** Single-use task thread and storage owner; never copy its ownership. */
typedef struct mu_tui_worker mu_tui_worker_t;
/** Snapshot metadata is copied under a mutex. Records/payloads are immutable
 * borrows until worker close. Approval payloads are copied into the snapshot so
 * a timeout followed by a new request cannot overwrite a UI borrow. Do not copy
 * a snapshot without rebasing these pointers. Only the UI thread calls
 * snapshot/respond/cancel/close; a borrowed session outlives the worker.
 */
typedef struct {
    size_t run_id; /**< Nonzero application identity, separate from kernel request IDs. */
    mu_context_t committed; /**< Immutable published prefix, borrowed until close. */
    mu_context_t pending; /**< Diagnostic-only records, available after execution. */
    int done; /**< Execution and the initial cleanup attempt have returned. */
    int continuable; /**< Session accepts another USER after this worker is joined. */
    int waiting; /**< A response is currently requested; respond still checks identity/state. */
    int cancelled; /**< Sticky cancellation request, not a replacement for result.finish. */
    int fault; /**< Frontend/assembly/delivery failure, not ordinary policy denial. */
    mu_request_t approval; /**< Current request when waiting; spans point into this snapshot. */
    unsigned char approval_bytes[MU_TASK_ACTION_BYTES]; /**< Owned approval payload copy. */
    mu_host_result_t result; /**< Metadata/views only; cleanup handles are never exposed. */
    const char *error; /**< Optional static notice; fault/result determine failure, not its presence. */
} mu_tui_snapshot_t;
/** Start one task, copying prompt text and the model descriptor. Other option
 * strings and model configuration must remain valid until successful close.
 * Requires explicit workspace read consent from the application. No terminal I/O.
 * @return Owned worker, or NULL with a static diagnostic and no retained thread.
 */
mu_tui_worker_t *mu_tui_worker_start(const mu_task_options_t *options,
    const mu_model_adapter_t *model, size_t run_id, const char **error);
/** Start a single Run in a live, ready application session. The session and its
 * external configuration outlive worker close. Previous workers must be joined;
 * no other session operation may run concurrently. Initial mirror includes the
 * committed prefix; callbacks publish only new records. Prompt is copied.
 * @return Owned worker, or NULL without starting a Run or losing prior history.
 */
mu_tui_worker_t *mu_tui_worker_start_session(const mu_task_options_t *options,
    mu_conversation_t *session, size_t run_id, const char **error);
/** Copy metadata/approval and publish immutable record borrows; worker and out
 * must be live/non-NULL, out is UI-owned and not concurrently accessed. */
void mu_tui_worker_snapshot(mu_tui_worker_t *worker, mu_tui_snapshot_t *out);
/** Respond to exactly one current request. Stale, duplicate or cancelled replies
 * are rejected without changing state. Acceptance is not execution; a concurrent
 * wait timeout still denies the action. @return Nonzero if accepted. */
int mu_tui_worker_respond(mu_tui_worker_t *worker, size_t run_id, size_t request_id, int allow);
/** Sticky cooperative cancellation, also wakes authorization. fault!=0 records a
 * frontend failure, not merely a user cancellation. Does not undo side effects. */
void mu_tui_worker_cancel(mu_tui_worker_t *worker, int fault);
/** Cancel, join and free; NULL succeeds. Nonzero retains the owner and external
 * model configuration because cleanup is incomplete. Never restart this owner.
 * Successful close invalidates every snapshot borrow. */
int mu_tui_worker_close(mu_tui_worker_t *worker);
#endif
