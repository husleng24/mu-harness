#ifndef MU_TUI_QUEUE_H
#define MU_TUI_QUEUE_H
#include "editor.h"
/** @file queue.h
 * @brief UI-owned plain text drafts and pending follow-ups.
 */
#define MU_TUI_QUEUE_COUNT 4u /**< Small explicit FIFO; never evict to admit another task. */
/** Zero-initialize; fields are private. All calls are synchronous on the UI thread
 * with non-NULL owners and the editor's fixed UTF-8 locale. No allocation or I/O.
 * The caller separately verifies session readiness and execution authorization. */
typedef struct {
    char entries[MU_TUI_QUEUE_COUNT][MU_CONTEXT_TASK_CAP + 1u]; /**< Private task copies. */
    size_t first; /**< Private ring head. */
    size_t count; /**< Private pending count. */
    int armed; /**< Private automatic-dispatch intent, never execution permission. */
} mu_tui_queue_t;
/** Byte count of a NUL-terminated task safe to restore to the editor, or
 * zero on invalid, empty, whitespace-only or command input. Both pending
 * instructions and queued follow-ups use this rule before retaining text. */
size_t mu_tui_plain_task(const char *text);
/** Copy a separate NUL-terminated, nonempty, editor-compatible task of at most
 * MU_CONTEXT_TASK_CAP bytes. The first non-whitespace scalar must exist and must
 * not introduce a slash/Shell command. Reject full or paused nonempty queues.
 * An empty queue accepts fresh intent and becomes armed.
 * Returns NULL on success, otherwise a static diagnostic; failure changes nothing.
 * Call only after verifying an active/continuable session, outside approval. */
const char *mu_tui_queue_add(mu_tui_queue_t *queue, const char *text);
/** Number of pending inputs; executing tasks are not included. */
size_t mu_tui_queue_count(const mu_tui_queue_t *queue);
/** Nonzero only for a nonempty queue still eligible for automatic dispatch.
 * The caller must also check cancellation, successful completion and input idle. */
int mu_tui_queue_armed(const mu_tui_queue_t *queue);
/** Borrow a pending task by FIFO index, or NULL out of range. The borrow ends at
 * the next queue mutation. A worker must synchronously copy the text on start. */
const char *mu_tui_queue_get(const mu_tui_queue_t *queue, size_t index);
/** Move the head into a separate editor and remove it atomically, either for
 * recall after a worker accepted its own copy, or for explicit draft recovery.
 * Returns zero on empty or invalid input, changing neither object. Remaining
 * entries keep their dispatch state; an exhausted queue becomes unarmed. */
int mu_tui_queue_take(mu_tui_queue_t *queue, mu_tui_editor_t *editor);
/** Stop automatic dispatch without losing any task. No implicit resume exists. */
void mu_tui_queue_pause(mu_tui_queue_t *queue);
/** Explicitly discard pending tasks; does not cancel an already accepted Run. */
void mu_tui_queue_clear(mu_tui_queue_t *queue);
#endif
