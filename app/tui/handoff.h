#ifndef MU_TUI_HANDOFF_H
#define MU_TUI_HANDOFF_H
#include "setup.h"
#include "worker.h"
/** @file handoff.h
 * @brief Explicit transfer of one committed observation across a session reset.
 */
/** UI-owned selection. No borrows into a session or store survive selection. */
typedef struct {
    char *json; /**< Exact preview and payload, or NULL. */
    int preview; /**< Clear on leaving the panel, including any settings change. */
} mu_tui_handoff_t;
/** Interpret /handoff arguments on the UI thread. Failed selection discards
 * stale data. Only explicit save may write a note, only send may return a
 * task draft, and neither starts a model. Keep the draft on rejection. Only
 * MU_INPUT_HANDOFF requests submission, after a fresh session and
 * the displayed preview. The command buffer is mutable. Returned input borrows
 * the buffer and selection until worker start copies it. Other borrows end
 * on return. Returns a static message or NULL for preview or submission.
 */
const char *mu_tui_handoff_command(mu_tui_handoff_t *selection, char *args,
    const mu_tui_setup_t *setup, const mu_tui_snapshot_t *snapshot, int fresh, mu_turn_input_t *input);
/** Release any selection. Safe on a zero-initialized or cleared owner. */
void mu_tui_handoff_clear(mu_tui_handoff_t *selection);
#endif
