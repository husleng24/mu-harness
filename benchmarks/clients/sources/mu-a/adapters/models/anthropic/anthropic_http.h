#ifndef MU_ANTHROPIC_HTTP_H
#define MU_ANTHROPIC_HTTP_H
#include "anthropic.h"
/** @file anthropic_http.h
 * @brief Fixed-service Anthropic transport; no OAuth/cache discovery or fallback.
 */
/** Maximum API-key storage bytes including terminator. */
#define MU_ANTHROPIC_KEY_CAP 16384u
/** Maximum workspace-ID storage bytes including terminator. */
#define MU_ANTHROPIC_WORKSPACE_CAP 256u
/** API version explicitly selected by this implementation. */
#define MU_ANTHROPIC_VERSION "2026-10-21"
/** Serialized caller-owned transport, valid throughout model instances. */
typedef struct {
    const char *api_key; /**< Borrowed Developer API key; nonempty ASCII, no spaces/control bytes. */
    const char *workspace; /**< Optional workspace ID for organization-scoped keys; NULL omits header. */
    mu_http_state_t http; /**< Initialized per-run attempt budget and diagnostics. */
} mu_anthropic_http_t;
/** POST once to https://api.anthropic.com/v1/messages with the pinned version.
 * curl_global_init must precede use. No redirects, retries or authentication
 * discovery. Borrowed key/workspace remain immutable until return; never logged.
 * @param[in,out] context Non-NULL initialized mu_anthropic_http_t.
 * @param[in] body Terminated JSON, borrowed until return.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable response bytes; unspecified on failure.
 * @param[in] capacity Buffer bytes; must be positive.
 * @param[out] size Received bytes, valid only on MU_HTTP_OK.
 * @param[out] status HTTP status, valid only on MU_HTTP_OK, not necessarily 200.
 * @return Transfer result, independent of HTTP and model success.
 */
mu_http_result_t mu_anthropic_post(void *context, const char *body, const mu_cancel_t *cancel,
                                  char *response, size_t capacity, size_t *size, long *status);
#endif
