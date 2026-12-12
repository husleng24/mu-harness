#ifndef MU_TUI_H
#define MU_TUI_H
#include "models/codex/auth.h"
#include <signal.h>
/** @file tui.h
 * @brief Optional Linux bounded-session interactive frontend.
 */
/** Synchronous Codex sign-in on the foreground thread with hidden canonical
 * stdin and terminal stdout. Save only mu's credential; return NULL on success
 * or a static, non-secret diagnostic. Never submit work or reenter the UI. */
typedef const char *(*mu_tui_login_fn)(mu_auth_method_t method);
/** Run the foreground UI. Only this thread reads the signal flag and owns the
 * terminal. Returns 0 on normal UI exit, 130 on process cancellation, 2 on usage
 * error, 1 on frontend/cleanup failure; task outcomes are displayed separately.
 * A NULL login disables interactive sign-in. Otherwise the executable owns
 * Ctrl-C handling during login; process cancellation still uses cancel.
 * No credential/model I/O occurs in --demo mode. */
int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel, mu_tui_login_fn login);
#endif
