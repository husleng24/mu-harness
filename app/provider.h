#ifndef MU_PROVIDER_H
#define MU_PROVIDER_H
#include "mu_adapter.h"
#include <stdint.h>
/** @file provider.h
 * @brief CLI and TUI provider assembly and credential ownership; not a second model interface.
 */
/** Build-time service metadata, independent of account/model availability. */
typedef struct {
    const char *name; /**< Static service name. */
    const char *login_help; /**< Static instructions; never a credential value. */
} mu_provider_choice_t;
/** List compiled services without reading credentials or doing I/O.
 * @param count Non-NULL output for the borrowed static array length.
 * @return Immutable process-lifetime array; no default/fallback selection.
 */
const mu_provider_choice_t *mu_provider_choices(size_t *count);
/** Opaque owner for one selected service's configuration and credentials. */
typedef struct mu_provider mu_provider_t;
/** Explicit task-start selection; string borrows last until provider close. */
typedef struct {
    const char *name; /**< Required codex/anthropic/kimi/glm/deepseek/doubao/gemini name; no fallback. */
    const char *model; /**< Explicit nonempty model ID. */
    const char *instructions; /**< Application system policy, not authorization. */
    size_t requests; /**< Positive HTTP-attempt budget for this owner. */
    uint32_t max_tokens; /**< Zero selects 4096 for token-limited APIs; Gemini maps to maxOutputTokens. Codex requires zero. */
    const char *reasoning_effort; /**< NULL preserves default. Borrowed until close; values outside mu_catalog_levels for the provider/model fail before credential access. */
    /** Optional synchronous, non-reentrant preview of uncommitted public
     * text. Only supporting adapters call this. Empty means incomplete.
     * Copy the delta before returning. Never use it to authorize work. */
    void (*preview)(void *context, size_t request_id, mu_bytes_t delta);
    void *preview_context; /**< Borrowed until close when preview is set. */
    int native; /**< Use the measured Flash one-shot protocol. */
} mu_provider_options_t;
/** Credential-free transport diagnostics; not task-success evidence. */
typedef struct {
    size_t attempts; /**< Application-layer HTTP attempts started. */
    long status; /**< Last HTTP status, zero if unavailable. */
    /** Optional adapter classifier for a committed FAILURE diagnostic.
     * Returns a static code only. Never grants permission to send again. */
    const char *(*failure_code)(mu_bytes_t diagnostic);
} mu_provider_report_t;
/** Evidence for one committed failure. A status can precede a broken body.
 * Only the last two fields can support an interruption review. */
typedef struct {
    const char *stage, *http; /**< Static diagnostic labels, never provider text. */
    long status; /**< Observed for this dispatch, or zero. */
    int unsent; /**< Positive evidence of interruption before transmission. */
    long rejection; /**< Status of a completely received rejection, otherwise zero. */
} mu_provider_failure_t;

/** Correlate a terminal failure with its provider's run-local counters.
 * Pass the dispatch count for this provider alone and the committed FAILURE
 * text. Borrows the diagnostic only during the call. Does not infer zero
 * cost, retry or grant permission. */
mu_provider_failure_t mu_provider_failure(mu_provider_report_t report,
    size_t dispatch, mu_bytes_t diagnostic);
/** Load only the selected service's credentials and construct its adapter.
 * Codex reads mu's private store without refreshing; Anthropic copies the
 * MU_ANTHROPIC_API_KEY and optional MU_ANTHROPIC_WORKSPACE_ID environment values.
 * The other explicit services copy only their MU_<SERVICE>_API_KEY variable.
 * No web subscriptions, other application caches or generic fallback keys are read.
 * No HTTP/model request is sent. curl_global_init is required before later I/O.
 * @param[in] options Non-NULL selection; borrowed strings remain immutable until close.
 * @param[out] adapter Non-NULL destination, written only on success; borrows returned owner.
 * @param[out] error Non-NULL slot for a static, secret-free diagnostic; NULL on success.
 * @return Owned configuration, or NULL with no retained resources on failure.
 */
mu_provider_t *mu_provider_open(const mu_provider_options_t *options,
                               mu_model_adapter_t *adapter, const char **error);
/** Inspect diagnostics after synchronous calls have returned.
 * @param[in] provider Live non-NULL owner; do not race its transport.
 * @return Metadata only, without credential or protocol content.
 */
mu_provider_report_t mu_provider_report(const mu_provider_t *provider);
/** Clear and free the configuration. Every model instance must already be closed.
 * @param[in,out] provider Owner, or NULL; never use a non-NULL owner after return.
 */
void mu_provider_close(mu_provider_t *provider);
#endif
