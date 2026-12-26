#ifndef MU_TUI_RESTRICTED_H
#define MU_TUI_RESTRICTED_H
#include <signal.h>
#include <stddef.h>

/** Edit a single UTF-8 task on the foreground terminal, without approval
 * or execution. Borrow optional initial text and a required signal flag
 * until return. On success (1), write a nonempty NUL-terminated task into
 * text, capacity in bytes including NUL. Leave text unchanged on cancel
 * (0) or failure (-1), including failed terminal restoration. No other
 * terminal owner may be active during the call. Supply a non-NULL error
 * slot for a static diagnostic on failure or NULL otherwise. */
int mu_tui_restricted_draft(const char *initial, char *text, size_t capacity,
                            const volatile sig_atomic_t *cancel, const char **error);
#endif
