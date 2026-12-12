#ifndef MU_CODEX_H
#define MU_CODEX_H
#include "shared/http.h"
/** @file codex.h
 * @brief Task-scoped Codex Responses projection; no tool execution or authentication.
 */
/** Local request/history JSON byte bound, not a provider limit. */
#define MU_CODEX_JSON_CAP 262144u
/** Total received SSE bytes per request, including deltas and terminal output. */
#define MU_CODEX_WIRE_CAP 1048576u
/** Maximum normalized output bytes per decision (text plus names/arguments). */
#define MU_CODEX_OUTPUT_CAP 65536u
/** Maximum proposed calls in one complete response. */
#define MU_CODEX_ACTIONS 8u
/** Immutable per-run configuration, borrowed until model close succeeds. */
typedef struct {
    const char *model; /**< Explicit nonempty model ID, no automatic substitutions. */
    const char *instructions; /**< Task policy, sent as a developer message. */
    void *transport; /**< Caller-owned transport state, valid for the full run. */
    mu_http_post_fn post; /**< Required single-request transport; see mu_http_post_fn. */
    const char *reasoning_effort; /**< Optional native reasoning.effort; NULL omits it. A borrowed lowercase word of 1..127 bytes; caller checks model support. */
} mu_codex_config_t;
/** Construct the common model descriptor; performs no allocation or I/O.
 * @param[in,out] configuration Non-NULL configuration, unchanged throughout a run.
 * @return Descriptor borrowing configuration. open validates strings/callbacks.
 * prepare reports bounded model failures for invalid/unsupported responses;
 * commit only swaps prepared private history, without allocation or I/O.
 */
mu_model_adapter_t mu_codex_model(mu_codex_config_t *configuration);
#endif
