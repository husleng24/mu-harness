#ifndef MU_GEMINI_H
#define MU_GEMINI_H
#include "shared/http.h"
#include <stdint.h>
/** @file gemini.h
 * @brief Native non-streaming Gemini Developer API generateContent projection.
 */
/** Text history and request byte limit, excluding terminator and image
 * Base64 data. Image wrappers count toward the request limit. */
#define MU_GEMINI_JSON_CAP 262144u
/** Complete response byte limit. */
#define MU_GEMINI_WIRE_CAP 1048576u
/** Total normalized text, names and arguments per decision. */
#define MU_GEMINI_OUTPUT_CAP 65536u
/** Maximum client function calls per complete decision. */
#define MU_GEMINI_ACTIONS 8u
/** Immutable task configuration, borrowed until all instances close. */
typedef struct {
    const char *instructions; /**< System text, at most 16384 bytes; not authorization. */
    uint32_t max_tokens; /**< Positive generationConfig.maxOutputTokens; model-specific accounting. */
    void *transport; /**< Caller-owned transport binding model path and service identity. */
    mu_http_post_fn post; /**< Required synchronous, single-attempt transport. */
} mu_gemini_config_t;
/** Construct the common adapter with no allocation or I/O.
 * A nonempty session user_attachment must be one caller-validated static PNG
 * within shared/image_limits.h. Only submit to a model supporting PNG.
 * Subsequent requests replay committed images until the adapter closes.
 * Model selection belongs to the generateContent transport URL, not request JSON.
 * Supports text/client functionCall/functionResponse and lossless ordered replay
 * of recognized thought/signature parts. Optional native IDs are echoed; absent
 * IDs correlate by call position and name, never by invented provider IDs.
 * Schemas use parametersJsonSchema unchanged. No media output, server tools, Interactions,
 * streaming, automatic continuation or thinking override. Unknown parts, unsafe
 * stop reasons, malformed output and exhausted bounds fail without partial calls.
 * @param[in,out] configuration Non-NULL immutable config, validated by open.
 * @return Descriptor borrowing configuration. Prepared output lives through
 * commit/discard; commit publishes prebuilt history without allocation/I/O.
 */
mu_model_adapter_t mu_gemini_model(mu_gemini_config_t *configuration);
#endif
