#ifndef MU_AUTH_POSIX_H
#define MU_AUTH_POSIX_H
#include "auth.h"
#include <signal.h>
#include <stdio.h>

/** @file auth_posix.h
 * @brief Private Linux backend for the synchronous authentication boundary.
 */

/** Linux/POSIX login I/O. Streams and the optional signal flag remain caller-owned.
 * Signal handlers only set the flag. Once set, do not clear it until the call ends.
 * curl_global_init must succeed before use; clean it up after all I/O returns.
 * The executable must ignore/handle SIGPIPE so closed output pipes report errors.
 */
typedef struct {
    const volatile sig_atomic_t *cancel; /**< Optional caller flag; never cleared by this module. */
    FILE *input;  /**< Open stream for manual redirect input; no pending stdio read buffer. */
    FILE *output; /**< Open stream for login instructions, never token bodies. */
    long http_status; /**< Last completed POST's HTTP status, or zero when unavailable. */
    int fullscreen; /**< No scrollback: require a complete prompt on the current TTY. */
} mu_auth_posix_t;

/** Construct callbacks borrowing platform until all authentication calls return.
 * Does not initialize curl, open files/sockets, or install signal handlers.
 * @param[in,out] platform Non-NULL caller state; streams must remain open during use.
 * @return Callback table borrowing platform; no independent resource ownership.
 */
mu_auth_io_t mu_auth_posix_io(mu_auth_posix_t *platform);

/** Write a bounded UI/diagnostic message without blocking forever on a full pipe.
 * @param[in,out] platform Non-NULL state with an open output stream; input is unused.
 * @param[in] text NUL-terminated message, not a secret token or redirect code.
 * @param[in] deadline Absolute monotonic milliseconds.
 * @return OK or an explicit error. In fullscreen mode output must be a TTY
 * with normal CR/LF output processing. Check printable ASCII lines against
 * the current window before writing (WINDOW if too small); cap each prompt
 * write at 500 ms. A transport failure can still leave a partial write.
 * Temporarily changes O_NONBLOCK and restores flags; serialize use of the stream
 * and descriptors sharing its open-file description. Caller handles SIGPIPE.
 * Failure to restore flags returns IO even after cancellation/timeout.
 */
mu_auth_result_t mu_auth_posix_notice(mu_auth_posix_t *platform, const char *text, uint64_t deadline);

/** Wait for a bounded HTTP redirect or a full manually pasted redirect URL.
 * Private socket/UI operation, also tested with an ephemeral loopback listener.
 * listener is a caller-owned nonblocking listening fd, or -1 for manual input.
 * deadline uses the same monotonic milliseconds as mu_auth_posix_io().
 * Input is consumed, terminal echo is temporarily disabled when available, all
 * accepted sockets are closed. The listener is never closed here. Output is a
 * complete NUL-terminated URL only on OK. No credential exchange occurs here.
 * Failure to restore terminal attributes returns IO even after cancellation.
 * @param[in,out] platform Non-NULL UI state with valid streams.
 * @param[in] listener Listening fd or -1, owned by the caller.
 * @param[in] deadline Absolute monotonic milliseconds.
 * @param[out] redirect Writable output, unspecified on error.
 * @param[in] capacity Output bytes including NUL; zero is invalid.
 * @return OK or an explicit timeout/cancellation/capacity/protocol/I/O error.
 */
mu_auth_result_t mu_auth_receive_redirect(mu_auth_posix_t *platform, int listener,
                                          uint64_t deadline, char *redirect, size_t capacity);
#endif
