#ifndef MU_AUTH_H
#define MU_AUTH_H

#include <stddef.h>
#include <stdint.h>

/** @file auth.h
 * @brief Private Codex authentication boundary; not part of mukernel's API.
 * Operations are synchronous, serialized, and never execute model requests.
 * Inputs and outputs must be valid objects; aliasing requires explicit permission
 * from the operation's contract. Call-specific views
 * are borrowed only for the callback. No callback may retain them or reenter.
 */

/** Token-buffer bytes including NUL; local bound, not a provider guarantee. */
#define MU_AUTH_TOKEN_CAP 16384u
/** Account-ID buffer bytes including NUL. */
#define MU_AUTH_ACCOUNT_CAP 256u
/** Maximum response/credential JSON bytes, excluding the optional NUL. */
#define MU_AUTH_JSON_CAP 65536u
/** Browser URL/redirect buffer bytes including NUL. */
#define MU_AUTH_URL_CAP 8192u
/** Total login deadline in milliseconds, including UI, polling and exchange. */
#define MU_AUTH_LOGIN_MS UINT64_C(900000)
/** Total refresh deadline in milliseconds; a refresh is never replayed. */
#define MU_AUTH_REFRESH_MS UINT64_C(30000)

/** Authentication outcomes; errors never include remote response bodies/secrets. */
typedef enum {
    MU_AUTH_OK,         /**< Operation completed; not proof of model access. */
    MU_AUTH_INVALID,    /**< Invalid local arguments. */
    MU_AUTH_MEMORY,     /**< Bounded allocation could not be fulfilled. */
    MU_AUTH_CAPACITY,   /**< Buffer or document size exceeds a local bound. */
    MU_AUTH_PROTOCOL,   /**< Malformed/unsupported bounded response or cache data. */
    MU_AUTH_HTTP,       /**< Authentication service rejected a request. */
    MU_AUTH_IO,         /**< Transport, entropy, clock or local I/O failed. */
    MU_AUTH_CANCELLED,  /**< Caller cancellation was observed. */
    MU_AUTH_TIMEOUT,    /**< I/O or overall authentication deadline elapsed. */
    MU_AUTH_DENIED,     /**< Provider explicitly denied authorization. */
    MU_AUTH_NOT_FOUND,  /**< Private credential directory/file is absent. */
    MU_AUTH_UNSAFE,     /**< File path, ownership or permissions violate the store contract. */
    MU_AUTH_BUSY,       /**< Another authentication operation holds the store lock. */
    MU_AUTH_DURABILITY, /**< File changed, but persistence could not be confirmed. */
    MU_AUTH_WINDOW      /**< Authorization prompt would not fit on the screen. */
} mu_auth_result_t;

/** Two explicit login choices; neither silently falls back to the other. */
typedef enum {
    MU_AUTH_BROWSER, /**< PKCE authorization with a loopback or manually pasted redirect. */
    MU_AUTH_DEVICE   /**< User code confirmation on another browser, followed by bounded polling. */
} mu_auth_method_t;

/** Caller-owned secret material. Every array is NUL-terminated on success.
 * account_id is a routing hint decoded from the access token, not proof of
 * authorization. The remote service, not this decoder, validates the JWT.
 */
typedef struct {
    char access[MU_AUTH_TOKEN_CAP];       /**< Access JWT, never a public API key. */
    char refresh[MU_AUTH_TOKEN_CAP];      /**< Refresh secret; save rotation before further use. */
    char account_id[MU_AUTH_ACCOUNT_CAP]; /**< Decoded account-routing hint. */
    uint64_t expires_at; /**< Unix seconds; independent of monotonic login deadlines. */
} mu_auth_credential_t;

/** Private synchronous platform seam for real I/O and deterministic tests.
 * All callbacks are required except cancelled. Nonzero random returns indicate
 * local I/O failure. now_ms/unix_seconds return UINT64_MAX on failure.
 * HTTP returns a complete bounded body and status on OK (including non-2xx).
 * browser returns a complete redirect URL, not a bare authorization code.
 * wait/browser/post must honor cancellation and the supplied time bounds.
 * post/browser leave their outputs unspecified on failure; no output is retained.
 */
typedef struct {
    void *context; /**< Caller-owned platform/test state, borrowed for the full operation. */
    /** Repeated cancellation query; once nonzero, remain nonzero until return.
     * @param[in,out] context Platform state.
     * @return Nonzero to cancel. NULL callback disables cancellation.
     */
    int (*cancelled)(void *context);
    /** Read a nondecreasing clock, unrelated to token expiry timestamps.
     * @param[in,out] context Platform state.
     * @return Monotonic milliseconds, or UINT64_MAX on clock failure.
     */
    uint64_t (*now_ms)(void *context);
    /** Read wall time for the credential expiry calculation.
     * @param[in,out] context Platform state.
     * @return Unix seconds, or UINT64_MAX on clock failure.
     */
    uint64_t (*unix_seconds)(void *context);
    /** Fill all requested bytes from a cryptographically secure source.
     * @param[in,out] context Platform state.
     * @param[out] bytes Non-NULL writable buffer, ignored on failure.
     * @param[in] size Buffer bytes to fill.
     * @return Zero on complete success; nonzero on entropy failure.
     */
    int (*random)(void *context, unsigned char *bytes, size_t size);
    /** Wait without busy-polling or ignoring cancellation.
     * @param[in,out] context Platform state.
     * @param[in] milliseconds Requested delay in milliseconds.
     * @return OK only after the interval, otherwise an explicit error/cancellation.
     */
    mu_auth_result_t (*wait)(void *context, unsigned milliseconds);
    /** Display a fresh device code; it is not an authentication credential.
     * @param[in,out] context UI state.
     * @param[in] url Fixed provider verification URL.
     * @param[in] code Bounded NUL-terminated code, borrowed only for this call.
     * @param[in] deadline Absolute monotonic milliseconds, including UI output time.
     * @return OK on complete display, or an explicit I/O/cancellation/timeout error.
     */
    mu_auth_result_t (*device)(void *context, const char *url, const char *code, uint64_t deadline);
    /** Display the authorization URL and collect a redirect, without token exchange.
     * @param[in,out] context UI state.
     * @param[in] url Authorization URL containing state and a PKCE challenge.
     * @param[in] deadline Absolute monotonic milliseconds, using now_ms.
     * @param[out] redirect Complete NUL-terminated URL on OK, not a bare code.
     * @param[in] capacity Output bytes including NUL; never truncate.
     * @return OK or an I/O/capacity/cancellation/timeout error. Auth validates state.
     */
    mu_auth_result_t (*browser)(void *context, const char *url, uint64_t deadline,
                               char *redirect, size_t capacity);
    /** Perform one bounded POST, without following redirects or retrying.
     * @param[in,out] context Transport state.
     * @param[in] url Fixed HTTPS authentication endpoint, not caller-configurable.
     * @param[in] content_type Request content type.
     * @param[in] body NUL-terminated body, borrowed only until return.
     * @param[in] deadline Absolute monotonic milliseconds; honor cancellation too.
     * @param[out] response Complete body on OK, including HTTP error responses.
     * @param[in] capacity Response-buffer bytes including room for a NUL.
     * @param[out] size Received bytes excluding NUL, strictly less than capacity.
     * @param[out] status HTTP status on OK; no secret body in diagnostics.
     * @return OK means transfer completion, not HTTP success; otherwise an error.
     */
    mu_auth_result_t (*post)(void *context, const char *url, const char *content_type,
                            const char *body, uint64_t deadline, char *response,
                            size_t capacity, size_t *size, long *status);
} mu_auth_io_t;

/** Run one login, limited to MU_AUTH_LOGIN_MS from entry.
 * @param[in] io Required callbacks; all associated state remains live until return.
 * @param[in] method Explicit browser or device method.
 * @param[out] credential Non-NULL destination, unchanged on failure.
 * @return OK with credentials, or an explicit local/protocol/HTTP/cancellation
 * error. No persistence, model invocation, network retry or implicit fallback.
 * Device polling/slow_down are protocol steps, not retries of failed requests.
 */
mu_auth_result_t mu_auth_login(const mu_auth_io_t *io, mu_auth_method_t method,
                               mu_auth_credential_t *credential);

/** Exchange a refresh token once; outputs may alias the input credential.
 * @param[in] io Platform callbacks as for mu_auth_login().
 * @param[in] previous Valid credential with a refresh token; retained on failure.
 * @param[out] credential Destination, changed only on success.
 * @return Authentication result. A failed request may have rotated server state;
 * never silently replay it. Caller must persist successful rotation before use.
 */
mu_auth_result_t mu_auth_refresh(const mu_auth_io_t *io, const mu_auth_credential_t *previous,
                                 mu_auth_credential_t *credential);

/** Decode the bounded, versioned mu credential-file format (not Pi/Codex files).
 * @param[in] json Readable JSON bytes; not modified, no terminator required.
 * @param[in] size Byte length, at most MU_AUTH_JSON_CAP.
 * @param[out] credential Destination, unchanged on failure; expiry may be in the past.
 * @return OK or a format/capacity/allocation error. Duplicate security fields,
 * embedded NULs, invalid UTF-8 and trailing data are rejected.
 */
mu_auth_result_t mu_auth_decode(char *json, size_t size, mu_auth_credential_t *credential);

/** Encode a credential without exposing secrets through diagnostics.
 * @param[in] credential Valid bounded credential.
 * @param[out] json Writable buffer; unchanged on error.
 * @param[in] capacity Buffer bytes including the terminating NUL.
 * @param[out] size Written byte count excluding NUL; unchanged on error.
 * @return OK or an explicit validation/capacity/allocation error.
 */
mu_auth_result_t mu_auth_encode(const mu_auth_credential_t *credential,
                                char *json, size_t capacity, size_t *size);

/** Describe an outcome without embedding credentials or remote response data.
 * @param[in] result Outcome to describe; unknown values map to an error message.
 * @return Static immutable diagnostic string, never NULL; caller must not free it.
 */
const char *mu_auth_message(mu_auth_result_t result);

#endif
