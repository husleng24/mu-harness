#ifndef MU_TUI_H
#define MU_TUI_H
#include <signal.h>
/** @file tui.h
 * @brief Optional Linux bounded-session interactive frontend.
 */
/** Run the foreground UI. Only this thread reads the signal flag and owns the
 * terminal. Returns 0 on normal UI exit, 130 on process cancellation, 2 on usage
 * error, 1 on frontend/cleanup failure; task outcomes are displayed separately.
 * No credential/model I/O occurs in --demo mode. */
int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel);
#endif
