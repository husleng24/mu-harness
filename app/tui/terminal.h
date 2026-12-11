#ifndef MU_TUI_TERMINAL_H
#define MU_TUI_TERMINAL_H
#include "editor.h"
#include "input.h"
#include <signal.h>
/** @file terminal.h
 * @brief Bounded xterm-compatible VT backend; exclusively owned by the UI thread.
 */
/** One live foreground terminal per process; no concurrent backend calls. */
typedef struct mu_terminal mu_terminal_t;
/** Output result; cooperative cancellation is not an I/O failure. */
typedef enum {
    MU_TERMINAL_ERROR, /**< I/O, capacity, encoding or geometry failure. */
    MU_TERMINAL_OK, /**< The operation completed. */
    MU_TERMINAL_CANCELLED /**< Signal cancellation interrupted output. */
} mu_terminal_result_t;
/** Open on one foreground input/output TTY in a UTF-8 locale. Supports TERM
 * xterm, screen, tmux and their -256color variants only. Saves termios/fd flags;
 * enables alternate screen and bracketed paste. cancel is optional and borrowed
 * until close, read only by the calling thread. NULL fails without retaining an
 * owner; error receives a static diagnostic, or NULL for cancellation with
 * successful restoration. Dimensions must be nonzero, at most
 * 256 rows, 512 columns and 32768 cells. No library, thread or hidden I/O owner. */
mu_terminal_t *mu_terminal_open(const volatile sig_atomic_t *cancel, const char **error);
/** Read one event; input polling is at most 50 ms. Partial UTF-8/CSI input has a
 * one-second deadline; lone ESC has 25 ms. ERROR means a broken/overlong stream,
 * disconnect, I/O or unsupported dimensions. Stop using the terminal on ERROR. */
mu_tui_input_t mu_terminal_read(mu_terminal_t *terminal);
/** Render safe Unicode scalars, editor, and trusted ASCII status/footer. Reports
 * a small window via small, allowing cancellation/exit only. scroll/page count
 * wrapped transcript rows. Writes have a 500 ms deadline and check cancel;
 * keyboard cancellation is handled after this bounded operation returns.
 * Non-OK requires cleanup, not silent retry. CANCELLED is distinct from failure. */
mu_terminal_result_t mu_terminal_draw(mu_terminal_t *terminal, const wchar_t *body, size_t length,
    const mu_tui_editor_t *editor, const char *status, const char *footer,
    int follow, size_t *scroll, size_t *page, int *small);
/** Discard buffered and driver input after a new authorization prompt is drawn. */
int mu_terminal_fresh_input(mu_terminal_t *terminal);
/** Attempt mode restoration for 250 ms, then restore termios and flags regardless
 * of write success and release the owner. NULL succeeds. Returns nonzero only if
 * every restoration succeeded. A blocked/disconnected terminal can prevent mode
 * restoration, but not local cleanup; SIGKILL cannot guarantee any restoration. */
int mu_terminal_close(mu_terminal_t *terminal);
#endif
