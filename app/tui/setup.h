#ifndef MU_TUI_SETUP_H
#define MU_TUI_SETUP_H
#include "options.h"
#include "settings.h"
/** @file setup.h
 * @brief Interactive startup policy, separate from starting a Host run.
 */
/** Setup information visible above the conversation. */
typedef enum {
    MU_TUI_WELCOME, MU_TUI_MODELS_PANEL, MU_TUI_ACCESS_PANEL, MU_TUI_STATUS_PANEL, MU_TUI_LOGIN_PANEL
} mu_tui_panel_t;
/** UI-owned configuration; do not move/copy after successful initialization.
 * Options borrow this object's identity, strings or argv. Keep them immutable/live while
 * a worker/provider exists, including retained cleanup owners.
 */
typedef struct {
    mu_task_options_t options; /**< Effective task configuration, not an active Run. */
    mu_task_start_t start; /**< Local preview request, separate from task options. */
    mu_settings_t selection; /**< Owned provider/model and saved-limit values. */
    char workspace[MU_SETTINGS_PATH]; /**< Resolved working directory. */
    mu_workspace_id_t identity; /**< Workspace identity at selection. */
    char directory[MU_SETTINGS_PATH]; /**< Settings location, empty if unavailable. */
    int demo; /**< Explicit offline decision maker; no production settings I/O. */
    int loaded; /**< User settings were loaded; CLI overrides may differ. */
    mu_tui_panel_t panel; /**< Presentation selection, not authorization. */
    const char *login_error; /**< Static, non-secret diagnostic for the sign-in panel. */
} mu_tui_setup_t;
/** Initialize from defaults, user settings and explicit arguments, in that order.
 * Resolves cwd but never loads rules, credentials, provider instances or tools.
 * Missing model is valid. Read/send defaults on for submitted tasks; writes
 * and commands still require approval. Demo must be the first argument.
 * @return NULL on success; static diagnostic on invalid arguments/settings/I/O.
 */
const char *mu_tui_setup_init(mu_tui_setup_t *setup, int argc, char **argv);
/** Validate submission prerequisites without I/O; does not check credentials.
 * @return NULL when ready, or static actionable guidance. Never grants permission.
 */
const char *mu_tui_setup_ready(const mu_tui_setup_t *setup);
/** Check whether the resolved path still names the directory selected at
 * startup. Performs metadata I/O. This is a point check, not a path lock.
 */
int mu_tui_workspace_current(const mu_tui_setup_t *setup);
/** Atomically apply a model and optional native effort (NULL for default).
 * Requires an idle setup with no session owner. Arguments may borrow the old
 * selection. The first model keeps current permissions. Switching an existing
 * model to another provider revokes read/send. No I/O, execution or save.
 * Return a static user-facing confirmation or rejection; rejected selections
 * leave options and storage untouched. */
const char *mu_tui_setup_select(mu_tui_setup_t *setup, const char *provider, const char *model, const char *effort);
/** Result of command parsing; picker requests are not yet applied. */
typedef enum {
    MU_SETUP_UNKNOWN, MU_SETUP_FEEDBACK, MU_SETUP_MODELS, MU_SETUP_THINKING, MU_SETUP_LOGIN
} mu_tui_setup_action_t;
/** Handle a known setup command. Unknown names report MU_SETUP_UNKNOWN without mutation.
 * can_change must be false until every old worker/provider owner is closed.
 * Read-only panels remain available then. Saving is explicit user-settings I/O;
 * no command submits a task, authenticates, or approves a proposed action.
 * @return Static user-facing result. Arguments and settings remain caller-owned.
 */
const char *mu_tui_setup_command(mu_tui_setup_t *setup, const char *command,
                                int can_change, mu_tui_setup_action_t *action);
/** Format bounded informational text; the caller must apply safe terminal text
 * projection. Output contains no credentials. No I/O or retained output borrow.
 * @return Nonzero on success; zero if the complete description does not fit.
 */
int mu_tui_setup_describe(const mu_tui_setup_t *setup, char *text, size_t capacity);
#endif
