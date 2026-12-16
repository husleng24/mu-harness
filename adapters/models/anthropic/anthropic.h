#ifndef MU_ANTHROPIC_H
#define MU_ANTHROPIC_H
#include "shared/http.h"
#include <stdint.h>
/** @file anthropic.h
 * @brief Task-scoped Anthropic Messages projection, not an agent loop.
 */
/** Text history and request byte limit, excluding terminator and image
 * Base64 data. Image wrappers count toward the request limit. */
#define MU_ANTHROPIC_JSON_CAP 262144u
/** Complete non-streaming HTTP response byte limit. */
#define MU_ANTHROPIC_WIRE_CAP 1048576u
/** Normalized text, action names and argument bytes per decision. */
#define MU_ANTHROPIC_OUTPUT_CAP 65536u
/** Maximum client tool calls in one complete decision. */
#define MU_ANTHROPIC_ACTIONS 8u
/** Immutable configuration, borrowed until all model instances close. */
typedef struct {
    const char *model; /**< Explicit nonempty model ID, at most 127 bytes; never substituted. */
    const char *instructions; /**< System text, at most 16384 bytes; not an authorization policy. */
    uint32_t max_tokens; /**< Required positive output-token allowance; model limits remain service-specific. */
    void *transport; /**< Caller-owned synchronous transport state. */
    mu_http_post_fn post; /**< Required one-attempt transport; no retained request/input borrows. */
} mu_anthropic_config_t;
/** Construct the existing common adapter descriptor without allocation or I/O.
 * A nonempty session user_attachment must be one caller-validated static PNG
 * within shared/image_limits.h. Only submit to a model supporting PNG.
 * Subsequent requests replay committed images until the adapter closes.
 * Supports non-streaming text/client tools, and lossless replay of recognized
 * thinking/signature and redacted-thinking blocks. Does not enable thinking,
 * server tools, media output, custom stops or automatic pause continuation. Unknown
 * content, truncation, malformed output or capacity exhaustion produce a bounded
 * FAILURE, never partial actions. Tool schemas are copied, not made Codex-strict.
 * @param[in,out] configuration Non-NULL immutable configuration; validated by open.
 * @return Descriptor borrowing configuration. prepare owns its output until
 * commit/discard; commit swaps prepared native history without allocation/I/O.
 */
mu_model_adapter_t mu_anthropic_model(mu_anthropic_config_t *configuration);
#endif
