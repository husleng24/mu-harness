#ifndef MU_HTTP_H
#define MU_HTTP_H
#include "mu_adapter.h"
/** @file http.h
 * @brief Bounded synchronous inference HTTP, independent of model protocols.
 */
/** Transfer outcome; HTTP success and model success are separate decisions. */
typedef enum {
    MU_HTTP_OK, /**< Complete transfer, including non-2xx responses. */
    MU_HTTP_ERROR, /**< Setup, DNS, TLS or transport failure. */
    MU_HTTP_TIMEOUT, /**< Request time budget expired. */
    MU_HTTP_CANCELLED, /**< Cooperative cancellation observed. */
    MU_HTTP_CAPACITY, /**< Response exceeds the supplied buffer. */
    MU_HTTP_BUDGET, /**< No attempt allowance remains; no network I/O. */
    MU_HTTP_INCOMPLETE, /**< Response transfer interrupted, even if a status is already known. */
    MU_HTTP_UNSENT /**< Trusted transport stopped before sending. Never infer from missing status. */
} mu_http_result_t;
/** Per-run transport budget and diagnostics; serialize all uses. */
typedef struct {
    size_t limit; /**< Maximum attempts; zero forbids transmission. */
    size_t calls; /**< Initialize to zero; incremented before perform, never retried. */
    long timeout_ms; /**< Positive total timeout in milliseconds; connect is at most 10 seconds. */
    long status; /**< Last received HTTP status, or zero when unavailable. Does not attest completion. */
} mu_http_state_t;
/** Optional synchronous observation of a growing HTTP 200 response. The
 * protocol owns the response buffer. Each notification publishes a strictly
 * longer immutable prefix within that buffer, with no NUL implied. Transfer
 * may still fail. Callbacks must not block, reenter or retain borrowed data. */
typedef struct {
    void (*received)(void *context, size_t bytes); /**< Total prefix bytes. */
    void *context; /**< Borrowed by received during the transfer only. */
} mu_http_receiver_t;
/** Injected single-request transport used by protocol adapters.
 * All pointer arguments except context are required; context follows the implementation.
 * Input and output buffers must not overlap. No borrow survives return.
 * @param[in,out] context Transport-owned state, valid until all calls return.
 * @param[in] body Terminated JSON request, borrowed and immutable until return.
 * @param[in] cancel Non-NULL query descriptor; poll during I/O.
 * @param[out] response Complete response bytes on OK; unspecified on failure.
 * @param[in] capacity Writable response bytes; never truncate to fit.
 * @param[out] size Received bytes, at most capacity, valid only on OK.
 * @param[out] status HTTP status, valid only on OK, not necessarily 200.
 * @return Transfer result. Only return MU_HTTP_UNSENT with positive evidence
 * of interruption before dispatch. Do not retry, redirect or log credentials/bodies.
 */
typedef mu_http_result_t (*mu_http_post_fn)(void *context, const char *body,
    const mu_cancel_t *cancel, char *response, size_t capacity, size_t *size, long *status);
/** Check a nonempty ASCII header value with no spaces or control bytes.
 * @param[in] value Terminated string, or NULL; inspected at most capacity bytes.
 * @param[in] capacity Maximum readable bytes, including the required terminator.
 * @return Nonzero for a valid value; zero for missing, unsafe or oversized values.
 */
int mu_http_header_value(const char *value, size_t capacity);
/** Perform one HTTPS POST with verified TLS, HTTP/1.1 and no redirects/retries.
 * curl_global_init must precede use. The trusted caller binds credentials to url;
 * this low-level function is not an endpoint authorization policy. All pointers
 * are required except the optional receiver and, for count zero, headers. State, response, size and
 * status storage must be disjoint from each other and from borrowed inputs.
 * Headers (at most 8, each at most 32767 bytes) must not contain CR/LF. Copies
 * owned by this function are cleared; erasure of library/OS copies is not promised.
 * @param[in,out] state Initialized serialized budget/diagnostics.
 * @param[in] url Trusted, terminated HTTPS URL; this helper rejects any '@' marker.
 * @param[in] headers Complete terminated header lines, borrowed until return.
 * @param[in] count Number of header lines.
 * @param[in] body Terminated request body, borrowed until return.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable buffer, unspecified on failure.
 * @param[in] capacity Response buffer bytes; zero is invalid.
 * @param[out] size Received bytes, valid only on OK.
 * @param[out] status HTTP status, valid only on OK.
 * @param[in] receiver Optional protocol observer. No non-200 body notifications.
 * @return Transfer result. Failure does not change size/status; state reports any attempt.
 */
mu_http_result_t mu_http_post(mu_http_state_t *state, const char *url,
    const char *const *headers, size_t count, const char *body,
    const mu_cancel_t *cancel, char *response, size_t capacity, size_t *size, long *status,
    const mu_http_receiver_t *receiver);
/** API-key storage limit including terminator for fixed-service key transports. */
#define MU_HTTP_KEY_CAP 16384u
/** POST with one API-key header and JSON content/accept headers.
 * Trusted service code supplies the fixed URL and header prefix. No discovery,
 * credential selection, redirect or retry. The owned key-header copy is cleared;
 * library/OS copies are outside that guarantee. Uses mu_http_post's prerequisites.
 * @param[in,out] state Non-NULL initialized serialized budget/diagnostics.
 * @param[in] url Trusted fixed HTTPS endpoint, including any validated model path.
 * @param[in] prefix Trusted header prefix, at most 64 bytes, e.g. "x-goog-api-key: ".
 * @param[in] key Terminated key; nonempty safe ASCII, below MU_HTTP_KEY_CAP bytes.
 * @param[in] body Terminated JSON, borrowed until return.
 * @param[in] cancel Non-NULL cooperative query descriptor.
 * @param[out] response Writable response bytes, unspecified on failure.
 * @param[in] capacity Positive response capacity.
 * @param[out] size Received bytes; unchanged on failure.
 * @param[out] status HTTP status, not model success; unchanged on failure.
 * @return Transfer result. Pre-cancel/budget/invalid key cause no attempt.
 */
mu_http_result_t mu_http_key_post(mu_http_state_t *state, const char *url, const char *prefix,
    const char *key, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status);
#endif
