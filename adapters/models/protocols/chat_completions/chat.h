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
/** Local byte ceiling for the single-task Flash request, excluding NUL.
 * Committed private history can additionally hold one complete response. */
#define MU_CHAT_NATIVE_REQUEST_CAP (8u * 1024u * 1024u)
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
    /** Optional native-only, borrowed NUL-terminated JSON object up to
     * MU_CHAT_JSON_CAP bytes. The buffer may be refreshed between decisions.
     * Keep it fixed from first measure through prepare and commit or discard.
     * With this set, supply nonempty JSON object envelopes for user inputs
     * and steering, without a top-level "budget" key. Only the latest user
     * or tool envelope in the request receives the snapshot. Its optional
     * max_tokens member must be an integer in 1..configuration.max_tokens.
     * It sets both the measured reserve and the wire limit for this decision
     * only. Invalid data fails projection before dispatch. The adapter grants
     * no permissions. */
    const char *budget_json;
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
/** Single-task text descriptor with measured context planning for deepseek-flash.
 * The same ownership, publication, tool and output limits as mu_chat_model
 * apply. No images. Its measure callback has no side effects. It encodes
 * the exact request and estimates input tokens, including an error margin,
 * against the model window after reserving max_tokens for the reply.
 * Successful measurement does not guarantee provider acceptance.
 * @param[in] configuration Immutable, borrowed through close. open validates
 * the model, output reserve and ordinary Chat configuration.
 * @return Descriptor borrowing configuration, without allocation or I/O.
 */
mu_model_adapter_t mu_chat_native(mu_chat_config_t *configuration);
/** Return the local preflight for a Chat descriptor, or NULL for any other
 * descriptor. Pass only its own open state. Ordinary text Chat checks
 * MU_CHAT_JSON_CAP, Native also estimates the model window. No HTTP attempts,
 * retained messages or quota charges. Images and encoding failures return
 * MU_MODEL_UNMEASURED, never a measured excess. */
mu_model_measure_fn mu_chat_measurement(const mu_model_adapter_t *model);
/** Classify a Chat FAILURE without retaining or exporting its text.
 * "request_capacity" means the non-Base64 portion exceeded the selected byte limit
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
