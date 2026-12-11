#ifndef MU_TUI_SETUP_H
#define MU_TUI_SETUP_H
#include "task.h"
#include "settings.h"
/** @file setup.h
 * @brief Interactive startup policy, separate from starting a Host run.
 */
/** UI-owned configuration; do not move/copy after successful initialization.
 * Options borrow this object's strings or argv. Keep both immutable/live while
 * a worker/provider exists, including retained cleanup owners.
 */
typedef struct {
    mu_task_options_t options; /**< Effective task configuration, not an active Run. */
    mu_settings_t selection; /**< Owned provider/model and saved-limit values. */
    char workspace[MU_SETTINGS_PATH]; /**< Resolved working directory. */
    char directory[MU_SETTINGS_PATH]; /**< Settings location, empty if unavailable. */
    int demo; /**< Explicit offline decision maker; no production settings I/O. */
    int loaded; /**< User settings were loaded; CLI overrides may differ. */
    int panel; /**< Private presentation selection, not authorization. */
} mu_tui_setup_t;
/** Initialize from defaults, user settings and explicit arguments, in that order.
 * Resolves cwd but never loads rules, credentials, provider instances or tools.
 * Missing model/read permission is valid. Demo must be the first argument.
 * @return NULL on success; static diagnostic on invalid arguments/settings/I/O.
 */
const char *mu_tui_setup_init(mu_tui_setup_t *setup, int argc, char **argv);
/** Validate submission prerequisites without I/O; does not check credentials.
 * @return NULL when ready, or static actionable guidance. Never grants permission.
 */
const char *mu_tui_setup_ready(const mu_tui_setup_t *setup);
/** Handle a known setup command. Unknown names set handled=0 without mutation.
 * can_change must be false until every old worker/provider owner is closed.
 * Read-only panels remain available then. Saving is explicit user-settings I/O;
 * no command submits a task, authenticates, or approves a proposed action.
 * @return Static user-facing result. Arguments and settings remain caller-owned.
 */
const char *mu_tui_setup_command(mu_tui_setup_t *setup, const char *command,
                                int can_change, int *handled);
/** Format bounded informational text; the caller must apply safe terminal text
 * projection. Output contains no credentials. No I/O or retained output borrow.
 * @return Nonzero on success; zero if the complete description does not fit.
 */
int mu_tui_setup_describe(const mu_tui_setup_t *setup, char *text, size_t capacity);
#endif
