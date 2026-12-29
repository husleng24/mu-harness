#ifndef MU_TUI_PATHS_H
#define MU_TUI_PATHS_H
#include "editor.h"
#include "view.h"
#include "workspace/discovery.h"
#include <signal.h>
/** @file paths.h
 * @brief Local-only completion for an explicit @ prefix at the end of a draft.
 */
typedef struct {
    mu_workspace_paths_t names; /**< UI-owned directory snapshot. */
    mu_tui_choice_t choices[MU_WORKSPACE_MATCH_LIMIT]; /**< Borrow names while the menu is open. */
} mu_tui_paths_t;
/** Tab lists one directory or fills a unique, complete match. With a visible
 * path menu, Tab or Enter fills only the selection. Caller closes the menu on
 * any edit. Owner stays at a fixed address through dismissal. Requires read
 * consent. Never submits, changes permissions or reads file contents.
 * @return A static status message, or NULL while selecting. No partial edits.
 */
const char *mu_tui_complete_path(mu_tui_paths_t *paths, mu_tui_menu_t *menu,
    mu_tui_editor_t *editor, const mu_tui_setup_t *setup, const volatile sig_atomic_t *stop);
#endif
