#ifndef MU_DEEPSEEK_HTTP_H
#define MU_DEEPSEEK_HTTP_H
#include "models/protocols/chat_completions/chat.h"
/** @file deepseek_http.h
 * @brief Official DeepSeek Chat Completions binding, not a reseller endpoint.
 */
/** Caller-owned serialized transport; keep immutable inputs alive through close. */
typedef struct {
    const char *api_key; /**< Borrowed DeepSeek API key; safe ASCII below MU_HTTP_KEY_CAP bytes. */
    mu_http_state_t http; /**< Initialized attempt budget and diagnostics. */
} mu_deepseek_http_t;
/** POST once to https://api.deepseek.com/chat/completions.
 * Requires curl_global_init. No discovery, redirects, retries or service fallback.
 * All borrows end on return; input/output storage must be disjoint.
 * @param[in,out] context Non-NULL initialized mu_deepseek_http_t.
 * @param[in] body Terminated JSON request.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable bytes; unspecified on failure.
 * @param[in] capacity Positive response capacity.
 * @param[out] size Received bytes; unchanged on failure.
 * @param[out] status HTTP status; unchanged on failure, not necessarily 200.
 * @return Transfer result, separate from HTTP/model success.
 */
mu_http_result_t mu_deepseek_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status);
#endif
