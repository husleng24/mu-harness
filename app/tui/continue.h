#ifndef MU_TUI_CONTINUE_H
#define MU_TUI_CONTINUE_H
#include "worker.h"

/** @file continue.h
 * @brief Deterministic local selection for a new instance of a volatile task.
 */
typedef struct {
    char *json; /**< Owned handoff, NULL while no preview is selected. */
    size_t run, extra; /**< UI Run and proposed budget increment. */
} mu_tui_continue_t;
/** Replace the preview with public evidence from a stopped, joined-or-idle
 * worker. Includes all user instructions and only complete ranges of records.
 * USER and STEERING retain only task text. Tool results can carry old
 * guidance. No PNG attachments or private model state. A new allowance
 * requires separate confirmation. Returns a static
 * diagnostic on failure and leaves no eligible selection. */
const char *mu_tui_continue_preview(mu_tui_continue_t *selection, const mu_tui_snapshot_t *view,
    const mu_receipt_t *receipt, const char *args, char *text, size_t capacity);
/** Release a preview and invalidate its confirmation. */
void mu_tui_continue_clear(mu_tui_continue_t *selection);
#endif
