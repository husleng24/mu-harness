#ifndef MU_TUI_H
#define MU_TUI_H
#include "models/codex/auth.h"
#include <signal.h>
/** @file tui.h
 * @brief Optional bounded-session interactive frontend.
 */
/** Synchronous Codex sign-in on the foreground thread with hidden canonical
 * stdin and terminal stdout. Save only mu's credential; return NULL on success
 * or a static, non-secret diagnostic. Never submit work or reenter the UI. */
typedef const char *(*mu_tui_login_fn)(mu_auth_method_t method);
/** One optional startup check, owned by the executable. The UI polls on its
 * own thread only after drawing. A NULL stop asks to abandon a pending check.
 * Return nonzero when finished (always on abandonment), releasing context.
 * The two display lines must remain valid ASCII until the UI exits. */
typedef struct mu_tui_updates {
    int (*poll)(struct mu_tui_updates *self, const volatile sig_atomic_t *stop);
    void *context;
    char status[320];
    char notice[144];
} mu_tui_updates_t;
/** Run the foreground UI. Only this thread reads the signal flag and owns the
 * terminal. Returns 0 on normal UI exit, 130 on process cancellation, 2 on usage
 * error, 1 on frontend/cleanup failure; task outcomes are displayed separately.
 * A NULL login disables interactive sign-in. Otherwise the executable owns
 * Ctrl-C handling during login; process cancellation still uses cancel.
 * Updates is borrowed through return, with NULL poll disabling discovery.
 * No credential/model/update I/O occurs in --demo mode. */
int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel, mu_tui_login_fn login,
                   mu_tui_updates_t *updates);
#endif
