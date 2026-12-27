#ifndef MU_TUI_RECALL_H
#define MU_TUI_RECALL_H
#include "editor.h"
/** @file recall.h
 * @brief UI-only recent submitted inputs, never model history or authorization.
 */
#define MU_TUI_RECALL_COUNT 16u /**< Explicit rolling window; oldest copies expire. */
/** Zero-initialize/clear; other fields are private. Calls are synchronous on the
 * UI thread with non-NULL owners; the editor must be separate from recall.
 * No allocation, I/O or borrowed storage survives a call. */
typedef struct {
    char entries[MU_TUI_RECALL_COUNT][MU_CONTEXT_TASK_CAP + 1u]; /**< Private UTF-8 copies. */
    mu_tui_editor_t draft; /**< Private original draft, including its cursor. */
    size_t count; /**< Private number of retained entries. */
    size_t next; /**< Private ring insertion position. */
    size_t position; /**< Private navigation distance from the saved draft. */
} mu_tui_recall_t;
/** Copy a nonempty valid editor after a worker accepts its submission. Evict only
 * the oldest recall copy when full; never alter Host history. Ends navigation.
 * Failure leaves recall unchanged. Never call for commands or approval text. */
int mu_tui_recall_record(mu_tui_recall_t *recall, const mu_tui_editor_t *editor);
/** Copy an older (nonzero) or newer (zero) entry into editor, without submitting.
 * First backward move saves the current draft; moving past the newest entry
 * restores it including its cursor. Entries stay immutable: moving away discards
 * edits to a recalled copy. Return zero at a boundary, with both objects unchanged.
 * The fixed UTF-8 locale used to record entries must remain active. */
int mu_tui_recall_move(mu_tui_recall_t *recall, mu_tui_editor_t *editor, int older);
/** Nonzero while editing a recalled copy, even if it has been erased. The
 * original draft is still restorable, so this is not an idle input boundary. */
int mu_tui_recall_browsing(const mu_tui_recall_t *recall);
/** End navigation after explicitly discarding/submitting input. Keep entries,
 * discard the saved draft; subsequent backward navigation saves the new draft. */
void mu_tui_recall_end(mu_tui_recall_t *recall);
#endif
