#ifndef MU_CODEX_HTTP_H
#define MU_CODEX_HTTP_H
#include "codex.h"
#include "auth.h"
/** @file codex_http.h
 * @brief Fixed-endpoint libcurl transport for Codex; no auth refresh or retries.
 */
/** Caller-owned serialized transport; initialize counters to zero.
 * curl_global_init must precede use. Credential remains live and immutable until
 * all requests return; it is never placed in the body, tool context or diagnostics.
 */
typedef struct {
    const mu_auth_credential_t *credential; /**< Borrowed mu credential, not another client's cache. */
    mu_http_state_t http; /**< Shared inference budget and diagnostics, initialized by caller. */
} mu_codex_http_t;
/** Transmit once to the fixed HTTPS Codex Responses endpoint.
 * @param[in,out] context Non-NULL mu_codex_http_t with initialized counters.
 * @param[in] body Valid terminated JSON, borrowed until return.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable response buffer; unspecified on failure.
 * @param[in] capacity Buffer bytes; zero is invalid, overflow fails without truncation.
 * @param[out] size Received bytes, valid on MU_HTTP_OK.
 * @param[out] status HTTP status, valid on MU_HTTP_OK (not necessarily 200).
 * @return Transfer result. TLS verification is required; no redirects/retries.
 */
mu_http_result_t mu_codex_post(void *context, const char *body, const mu_cancel_t *cancel,
                                  char *response, size_t capacity, size_t *size, long *status);
/** Same request and ownership as mu_codex_post with optional HTTP 200
 * prefix delivery to a synchronous protocol observer during this call.
 * @param[in,out] context Serialized mu_codex_http_t.
 * @param[in] body Borrowed NUL-terminated request JSON.
 * @param[in] cancel Cooperative cancellation descriptor.
 * @param[out] response Complete response storage on success.
 * @param[in] capacity Positive buffer size in bytes.
 * @param[out] size Received byte count on MU_HTTP_OK.
 * @param[out] status HTTP status on MU_HTTP_OK.
 * @param[in] receiver Optional observer, borrowed only until return.
 * @return Transfer result. A prefix alone never establishes completion.
 */
mu_http_result_t mu_codex_post_stream(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status, const mu_http_receiver_t *receiver);
#endif
