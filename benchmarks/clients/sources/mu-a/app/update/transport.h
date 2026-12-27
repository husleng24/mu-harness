#ifndef MU_UPDATE_TRANSPORT_H
#define MU_UPDATE_TRANSPORT_H
#include <stddef.h>
#include <stdint.h>
#include <signal.h>
/** @file transport.h
 * @brief One bounded anonymous GET against the project's release assets.
 */
typedef struct mu_update_transfer mu_update_transfer_t;
/** A binary may redirect only to the release CDN. A manifest may also
 * redirect to this repository's stable tagged manifest. */
int mu_update_redirect(const char *url, int binary);
/** Return 1 only if the complete block was consumed. */
typedef int (*mu_update_sink_fn)(void *context, const void *bytes, size_t size);
/** Start fetching the stable manifest (version == NULL) or a versioned
 * executable. Target and numeric version are trusted application values.
 * Context and stop are borrowed until close. Caller initializes libcurl.
 * On failure *out is NULL. Errors are static, content-free diagnostics. */
const char *mu_update_start(mu_update_transfer_t **out, const char *target, const char *version,
    long timeout_ms, mu_update_sink_fn sink, void *context, const volatile sig_atomic_t *stop);
/** Advance once. With wait=0 never wait for network readiness. On success
 * done is 1 only after a complete HTTP 200. An error ends this transfer.
 * retry_after reports any requested delay in seconds, zero otherwise. */
const char *mu_update_poll(mu_update_transfer_t *transfer, int wait, int *done, uint64_t *retry_after);
/** Cancel any unfinished GET and free the transfer. NULL is permitted. */
void mu_update_close(mu_update_transfer_t *transfer);
#endif
