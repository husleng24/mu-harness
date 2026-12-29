#ifndef MU_CHAT_H
#define MU_CHAT_H
#include "shared/http.h"
#include <stdint.h>
/** @file chat.h
 * @brief Bounded Chat Completions projection shared by four explicit services.
 */
/** Text history and request byte limit, excluding terminator and image
 * Base64 data. Image wrappers count toward the request limit. */
#define MU_CHAT_JSON_CAP 262144u
/** Complete non-streaming response byte limit. */
#define MU_CHAT_WIRE_CAP 1048576u
/** Total normalized text, names and arguments per decision. */
#define MU_CHAT_OUTPUT_CAP 65536u
/** Maximum function calls per complete decision. */
#define MU_CHAT_ACTIONS 8u
/** Immutable task configuration; all borrows last until successful close. */
typedef struct {
    const char *model; /**< Explicit nonempty ID, at most 127 bytes; no substitution. */
    const char *instructions; /**< System text, at most 16384 bytes; not authorization. */
    uint32_t max_tokens; /**< Positive max_tokens value; accounting/limits depend on model. */
    void *transport; /**< Caller-owned state binding one service and its identity. */
    mu_http_post_fn post; /**< Required synchronous one-attempt transport. */
    const char *reasoning_effort; /**< NULL omits the native field; otherwise 1..127 non-space ASCII bytes. Caller must select a service-supported value; CLI currently allows DeepSeek only. */
} mu_chat_config_t;
/** Construct a common adapter without allocation or I/O.
 * A nonempty session user_attachment must be one caller-validated static PNG
 * within shared/image_limits.h. Only submit to a model supporting PNG.
 * Subsequent requests replay committed images until the adapter closes.
 * Non-streaming text and client function tools. Schemas are copied without
 * strict-mode rewriting. Complete assistant messages retain recognized opaque
 * reasoning_content/encrypted_content privately; these are not public output.
 * Explicit reasoning_effort is copied into the native request; NULL preserves
 * the service default. No separate thinking/sampling override, server tools,
 * legacy function_call or media output.
 * Unknown message fields, malformed/truncated output and capacity exhaustion
 * produce FAILURE, never partial actions. Native IDs must be task-unique.
 * This protocol is not a claim that arbitrary OpenAI-compatible services work.
 * @param[in,out] configuration Non-NULL immutable config, validated by open.
 * @return Descriptor borrowing configuration. prepare owns output until
 * commit/discard; commit only publishes prepared history, with no allocation/I/O.
 */
mu_model_adapter_t mu_chat_model(mu_chat_config_t *configuration);
/** Classify a Chat FAILURE without retaining or exporting its text.
 * "request_capacity" means the non-Base64 portion exceeded MU_CHAT_JSON_CAP
 * before post. "request" covers construction errors without a measured size.
 * "unsent" requires an explicit pre-dispatch interruption. "incomplete"
 * indicates a broken transfer. "http" requires a completed transfer with
 * a final status other than 200. No category establishes billable usage.
 * @param[in] diagnostic Borrowed decision text, valid for the call only.
 * @return Static ASCII category, or "unknown" for an unrecognized diagnostic.
 * Only the adapter's fixed messages are recognized. The category is diagnostic
 * evidence only and must never determine acceptance, authorization or retries.
 */
const char *mu_chat_failure_code(mu_bytes_t diagnostic);
#endif
