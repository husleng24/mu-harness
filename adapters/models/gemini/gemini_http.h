#ifndef MU_GEMINI_HTTP_H
#define MU_GEMINI_HTTP_H
#include "gemini.h"
/** @file gemini_http.h
 * @brief Fixed Google Developer API v1beta binding, not Vertex AI or Interactions.
 */
/** Caller-owned serialized transport; keep immutable inputs alive through close. */
typedef struct {
    const char *api_key; /**< Borrowed API key; safe ASCII below MU_HTTP_KEY_CAP bytes. */
    const char *model; /**< Bare model ID accepted by mu_gemini_model_id, not a URL or models/ path. */
    mu_http_state_t http; /**< Initialized attempt budget and diagnostics. */
} mu_gemini_http_t;
/** Check a model ID before inserting it into the fixed URL path.
 * Allows 1..127 ASCII alphanumeric/dash/underscore/dot bytes; first is alphanumeric.
 * @param[in] model Terminated string, or NULL; no retained borrow or I/O.
 * @return Nonzero when valid; zero rejects path/query/fragment/authority injection.
 */
int mu_gemini_model_id(const char *model);
/** POST once to the fixed generativelanguage.googleapis.com v1beta model method.
 * The key is sent only in x-goog-api-key, never in URL/body. Requires
 * curl_global_init. No discovery, redirects, retries or endpoint substitution.
 * All borrows end on return; input/output storage must be disjoint.
 * @param[in,out] context Non-NULL initialized mu_gemini_http_t.
 * @param[in] body Terminated JSON request.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable bytes; unspecified on failure.
 * @param[in] capacity Positive response capacity.
 * @param[out] size Received bytes; unchanged on failure.
 * @param[out] status HTTP status; unchanged on failure, not necessarily 200.
 * @return Transfer result, separate from HTTP/model success.
 */
mu_http_result_t mu_gemini_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status);
#endif
