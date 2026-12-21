#ifndef MU_CODEX_H
#define MU_CODEX_H
#include "shared/http.h"
/** @file codex.h
 * @brief Task-scoped Codex Responses projection; no tool execution or authentication.
 */
/** Text history and request byte limit, excluding terminator and image
 * Base64 data. Image wrappers count toward the request limit. */
#define MU_CODEX_JSON_CAP 262144u
/** Total received SSE bytes per request, including deltas and terminal output. */
#define MU_CODEX_WIRE_CAP 1048576u
/** Maximum normalized output bytes per decision (text plus names/arguments). */
#define MU_CODEX_OUTPUT_CAP 65536u
/** Maximum proposed calls in one complete response. */
#define MU_CODEX_ACTIONS 8u
/** Optional streaming transport and observer, borrowed for the model lifetime. */
typedef struct {
    /** Same contract as mu_http_post_fn. May call receiver synchronously
     * with growing immutable prefixes on HTTP 200 only. Delivery can stop
     * before the final byte. The full response is still required on success. */
    mu_http_result_t (*post)(void *transport, const char *body, const mu_cancel_t *cancel,
        char *response, size_t capacity, size_t *size, long *status, const mu_http_receiver_t *receiver);
    /** Append one provisional public text delta for the current model
     * request. An empty span flags an incomplete or inconsistent preview.
     * Text arrives only during post. An incomplete indication may also
     * arrive during final validation. Copy before return, never block on UI
     * input. This is neither a commit nor a source of actions. */
    void (*preview)(void *context, size_t request_id, mu_bytes_t delta);
    void *context; /**< Borrowed by preview. */
} mu_codex_stream_t;
/** Immutable per-run configuration, borrowed until model close succeeds. */
typedef struct {
    const char *model; /**< Explicit nonempty model ID, no automatic substitutions. */
    const char *instructions; /**< Task policy, sent as a developer message. */
    void *transport; /**< Caller-owned transport state, valid for the full run. */
    mu_http_post_fn post; /**< Original whole-response transport. Set exactly one of post and stream. */
    const char *reasoning_effort; /**< Optional native reasoning.effort; NULL omits it. A borrowed lowercase word of 1..127 bytes; caller checks model support. */
    const mu_codex_stream_t *stream; /**< Optional alternative with public text preview. */
} mu_codex_config_t;
/** Construct the common model descriptor; performs no allocation or I/O.
 * A nonempty session user_attachment must be one caller-validated static PNG
 * within shared/image_limits.h. Only submit to a model supporting PNG.
 * Subsequent requests replay committed images until the adapter closes.
 * @param[in,out] configuration Non-NULL configuration, unchanged throughout a run.
 * @return Descriptor borrowing configuration. open validates strings/callbacks.
 * prepare reports bounded model failures for invalid/unsupported responses;
 * commit only swaps prepared private history, without allocation or I/O.
 */
mu_model_adapter_t mu_codex_model(mu_codex_config_t *configuration);
/** Opt in to repeating the latest retained batch on a generation change.
 * Same borrow, validation, commit and discard contract as mu_codex_model().
 * A nonempty rebuilt projection gets one additional user text message
 * containing its last complete set of proposals and observations. Local
 * references in the text are data only. They cannot be used as native
 * calls, approvals or proof of a new action. The caller's instructions
 * must treat all tool output as untrusted. This costs request/history
 * space and can fail prepare before transmission at the normal bounds.
 * @param[in,out] configuration Immutable for the lifetime of the model.
 * @return Descriptor borrowing configuration. Does no I/O or allocation.
 */
mu_model_adapter_t mu_codex_model_with_last_batch(mu_codex_config_t *configuration);
#endif
