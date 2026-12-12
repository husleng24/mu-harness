#ifndef MU_TUI_PICKER_H
#define MU_TUI_PICKER_H
#include "view.h"
#include "input.h"
/** @file picker.h
 * @brief Pending model selection, separate from the committed setup.
 */
/** UI-owned storage, borrowed by the modal until closed. Keep the underlying
 * setup stationary. Capacity covers 12 presets, a custom current ID and entry. */
typedef struct {
    mu_tui_choice_t items[14]; /**< Borrowed labels and descriptions. */
    char tabs[128]; /**< Compiled services with the candidate marked, empty for a single service. */
    const char *provider; /**< Candidate compiled service. */
    const char *model; /**< Candidate ID while selecting a thinking level. */
} mu_tui_picker_t;
/** Open an idle MU_SETUP_MODELS or MU_SETUP_THINKING picker without changing
 * setup. Returns NULL on success or a static diagnostic if unavailable. */
const char *mu_tui_picker_open(mu_tui_picker_t *picker, mu_tui_menu_t *menu,
    const mu_tui_setup_t *setup, mu_tui_setup_action_t action);
/** Handle provider navigation and Enter in a visible model or effort picker. Only a
 * final Enter may apply the selection or fill a custom ID prefix. The caller
 * owns cancellation, up/down navigation and ensuring no session exists.
 * Returns optional static UI feedback. A zeroed menu ends the borrow. */
const char *mu_tui_picker_key(mu_tui_picker_t *picker, mu_tui_menu_t *menu,
    mu_tui_setup_t *setup, mu_tui_editor_t *input, mu_tui_input_t key);
#endif
