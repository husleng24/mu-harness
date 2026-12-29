#ifndef MU_TUI_WORKER_H
#define MU_TUI_WORKER_H
#include "setup.h"
#include "conversation.h"
#include "provider.h"
#include "agents.h"
#include "workspace/worktrees.h"
/** @file worker.h
 * @brief One synchronous Host or user shell on a cancellable worker thread.
 */
/** Single-use task thread and storage owner; never copy its ownership. */
typedef struct mu_tui_worker mu_tui_worker_t;
/** Stable preview address and provider binding for a session. Zero initialize.
 * For a live provider set both provider and report before the first Run.
 * Keep them unchanged through provider close. Only the active worker reads
 * the report between calls. The UI may read it once done is published.
 * Offline sessions leave both NULL and have no HTTP attempt limit. */
typedef struct {
    mu_provider_t *provider; /**< UI-owned, borrowed through the worker's close. */
    mu_provider_report_t (*report)(const mu_provider_t *); /**< Synchronous, as mu_provider_report. */
    mu_tui_worker_t *target; /**< Private, owned by the worker lifecycle. */
} mu_tui_channel_t;
/** Provider callback during preparation. Non-NULL channel, used synchronously
 * by its bound worker only. Copies provisional text, never publishes records or
 * touches the terminal. Without a binding the preview is disabled. */
void mu_tui_stream_append(void *channel, size_t request_id, mu_bytes_t delta);
#define MU_TUI_PREVIEW_CAP 65536u /**< Maximum live public text per model request. */
/** Snapshot metadata is copied under a mutex. Records/payloads are immutable
 * borrows until worker close. Approval payloads are copied into the snapshot so
 * a timeout followed by a new request cannot overwrite a UI borrow. Do not copy
 * a snapshot without rebasing these pointers. Only the UI thread calls
 * snapshot/steer/respond/cancel/close; a borrowed session outlives the worker.
 */
typedef struct {
    size_t run_id; /**< Nonzero application identity, separate from kernel request IDs. */
    size_t steered_request; /**< Target request only after Host publication in this Run, else zero. */
    mu_context_t committed; /**< Immutable published prefix, borrowed until close. */
    size_t committed_bytes; /**< Payload bytes of that prefix, excluding pending diagnostics. */
    mu_context_t pending; /**< Diagnostic-only records, available after execution. */
    int done; /**< Execution and the initial cleanup attempt have returned. */
    int continuable; /**< Session accepts another USER after this worker is joined. */
    int expands; /**< Additional path or unbounded external effects beyond the plan. */
    int waiting; /**< A response is currently requested; respond still checks identity/state. */
    int cancelled; /**< Sticky cancellation request, not a replacement for result.finish. */
    int fault; /**< Frontend/assembly/delivery failure, not ordinary policy denial. */
    size_t ticket; /**< Approval identity within run_id; children have independent Host IDs. */
    char approval_note[MU_AGENT_PREVIEW]; /**< Copied, escaped scope of delegation or child action. */
    mu_request_t approval; /**< Current request when waiting; spans point into this snapshot. */
    unsigned char approval_bytes[MU_TASK_ACTION_BYTES]; /**< Owned approval payload copy. */
    mu_host_result_t result; /**< Metadata/views only; cleanup handles are never exposed. */
    mu_bytes_t shell; /**< Shell workers only, completed process report borrowed until close. */
    const mu_execution_t *execution; /**< Same borrow for local inspection without wire decoding. */
    size_t preview_id, preview_size; /**< Active request and provisional byte count, zero when absent. */
    size_t interrupted; /**< Last incomplete preview's request ID in this Run, zero if none. */
    unsigned char preview[MU_TUI_PREVIEW_CAP]; /**< Snapshot-owned UTF-8, not terminated. */
    const char *error; /**< Optional static notice; fault/result determine failure, not its presence. */
} mu_tui_snapshot_t;
/** Parent-thread prompt for an agent batch or one child action. The worker
 * copies the parameters and note, and waits for a matching ticket. */
mu_host_authorization_t mu_tui_confirm_agent(void *context, const char *note, const mu_request_t *request);
/** Start one task, copying prompt text and the model descriptor. Other option
 * strings, workspace identity and model configuration must remain valid
 * and immutable until successful close.
 * Requires explicit workspace read consent from the application. No terminal I/O.
 * This one-shot entry has no preview or provider budget binding. Use
 * mu_tui_worker_start_session with a provider channel for those features.
 * @return Owned worker, or NULL with a static diagnostic and no retained thread.
 */
mu_tui_worker_t *mu_tui_worker_start(const mu_task_options_t *options,
    const mu_model_adapter_t *model, size_t run_id, const char **error);
/** Start a single Run in a live, ready application session. The session and its
 * external configuration outlive worker close. Previous workers must be joined;
 * no other session operation may run concurrently. Initial mirror includes the
 * committed prefix; callbacks publish only new records. Task and optional JSON
 * or validated PNG bytes are copied before return. A handoff is valid only for a fresh conversation.
 * An optional channel is the address registered as provider preview_context.
 * A provider must have the same attempt limit as the session options.
 * Permissions and step limits come from the session opened by the application.
 * @return Owned worker, or NULL without starting a Run or losing prior history.
 */
mu_tui_worker_t *mu_tui_worker_start_session(mu_turn_input_t input,
    mu_conversation_t *session, size_t run_id, mu_tui_channel_t *channel, const char **error);
/** Start a separately authorized user shell. Script is copied. Options and
 * workspace must remain immutable through close. No concurrent agent work.
 * Uses the same done, cancellation and close contract, without Host records,
 * requests or approval events. NULL returns a static diagnostic in error. */
mu_tui_worker_t *mu_tui_worker_start_shell(const mu_tui_setup_t *setup,
    const char *script, const char **error);
/** A checkout preview and its one optional confirmation share one lease.
 * The calling thread owns all fields, except during a tree worker's run. */
typedef struct {
    mu_trees_t *owner; /**< Directory lease, through review and approval. */
    mu_changes_t *changes; /**< Borrow exclusively while applying. */
    int pending, accepting, uncertain; /**< Review required, action requested, action unconfirmed. */
    char text[MU_CONTEXT_ATTACHMENT_CAP+1u]; /**< Complete escaped review or the local receipt. */
} mu_tui_tree_t;
/** Start Git inspection with copied args. NULL args instead consume a
 * fresh approval. Borrows tree exclusively until worker close. */
mu_tui_worker_t *mu_tui_worker_start_tree(mu_tui_tree_t *tree, const char *args, const char **error);
/** Start a previously approved local MCP service and discover its tools.
 * Borrows the service and report until join. Same cancellation/close contract as shell. */
mu_tui_worker_t *mu_tui_worker_start_mcp(const mu_local_scope_t *scope, const char **error);
/** Copy metadata/approval and publish immutable record borrows; worker and out
 * must be live/non-NULL, out is UI-owned and not concurrently accessed. */
void mu_tui_worker_snapshot(mu_tui_worker_t *worker, mu_tui_snapshot_t *out);
/** Offer one plain task to a live worker with a matching application Run
 * ID and steering-capable model. Copies a NUL-terminated UTF-8 task within
 * MU_CONTEXT_TASK_CAP bytes into a distinct user
 * envelope. Does not authorize, start a request or schedule future Runs.
 * UI keeps the original draft until steered_request is published. An
 * offer can miss the last boundary even if the worker is still active.
 * With a provider channel, the worker returns no input when the HTTP
 * limit is exhausted. Without that binding only Host boundaries apply.
 * @return NULL on staging, a static diagnostic on rejection with no change. */
const char *mu_tui_worker_steer(mu_tui_worker_t *worker, size_t run_id, const char *text);
/** Respond using the displayed Run and current snapshot ticket. Stale, duplicate or cancelled replies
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
