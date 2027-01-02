#include "provider.h"
#include "catalog.h"
#include "shared/http.h"
#ifdef MU_WITH_CODEX
#include "models/codex/codex_http.h"
#include "auth_store.h"
#include <stdio.h>
#include <time.h>
#endif
#ifdef MU_WITH_ANTHROPIC
#include "models/anthropic/anthropic_http.h"
#endif
#ifdef MU_WITH_KIMI
#include "models/kimi/kimi_http.h"
#endif
#ifdef MU_WITH_GLM
#include "models/glm/glm_http.h"
#endif
#ifdef MU_WITH_DEEPSEEK
#include "models/deepseek/deepseek_http.h"
#endif
#ifdef MU_WITH_DOUBAO
#include "models/doubao/doubao_http.h"
#endif
#ifdef MU_WITH_GEMINI
#include "models/gemini/gemini_http.h"
#endif
#include <openssl/crypto.h>
#include <stdlib.h>
#include <string.h>

const mu_provider_choice_t *mu_provider_choices(size_t *count)
{
    static const mu_provider_choice_t choices[] = {
#ifdef MU_WITH_CODEX
        {"codex", "Use /login before starting a session, or mu auth login device|browser in your shell. Check with mu auth status; refresh explicitly with mu auth refresh."},
#endif
#ifdef MU_WITH_ANTHROPIC
        {"anthropic", "Set MU_ANTHROPIC_API_KEY in your shell before starting mu; optional MU_ANTHROPIC_WORKSPACE_ID. Do not paste credentials into the editor."},
#endif
#ifdef MU_WITH_KIMI
        {"kimi", "Set MU_KIMI_API_KEY in your shell before starting mu. Do not paste credentials into the editor."},
#endif
#ifdef MU_WITH_GLM
        {"glm", "Set MU_GLM_API_KEY in your shell before starting mu. Do not paste credentials into the editor."},
#endif
#ifdef MU_WITH_DEEPSEEK
        {"deepseek", "Set MU_DEEPSEEK_API_KEY in your shell before starting mu. Do not paste credentials into the editor."},
#endif
#ifdef MU_WITH_DOUBAO
        {"doubao", "Set MU_DOUBAO_API_KEY in your shell before starting mu. Do not paste credentials into the editor."},
#endif
#ifdef MU_WITH_GEMINI
        {"gemini", "Set MU_GEMINI_API_KEY in your shell before starting mu. Do not paste credentials into the editor."},
#endif
        {NULL, NULL}
    };
    *count = sizeof(choices) / sizeof(choices[0]) - 1u;
    return choices;
}

struct mu_provider {
    mu_http_state_t *http;
#if defined(MU_WITH_CHAT) || defined(MU_WITH_GEMINI)
    char api_key[MU_HTTP_KEY_CAP];
#endif
#ifdef MU_WITH_CHAT
    mu_chat_config_t chat;
#endif
#ifdef MU_WITH_KIMI
    mu_kimi_http_t kimi_http;
#endif
#ifdef MU_WITH_GLM
    mu_glm_http_t glm_http;
#endif
#ifdef MU_WITH_DEEPSEEK
    mu_deepseek_http_t deepseek_http;
#endif
#ifdef MU_WITH_DOUBAO
    mu_doubao_http_t doubao_http;
#endif
#ifdef MU_WITH_GEMINI
    mu_gemini_config_t gemini;
    mu_gemini_http_t gemini_http;
#endif
#ifdef MU_WITH_CODEX
    mu_auth_credential_t credential;
    mu_codex_config_t codex;
    mu_codex_stream_t stream;
    mu_codex_http_t codex_http;
#endif
#ifdef MU_WITH_ANTHROPIC
    char key[MU_ANTHROPIC_KEY_CAP], workspace[MU_ANTHROPIC_WORKSPACE_CAP];
    mu_anthropic_config_t anthropic;
    mu_anthropic_http_t anthropic_http;
#endif
};
#ifdef MU_WITH_CODEX
static const char *load_codex(mu_provider_t *p)
{
    const char *override = getenv("MU_AUTH_DIR"), *home = getenv("HOME");
    char path[4096];
    int length;
    mu_auth_store_t store = { -1, -1 };
    mu_auth_result_t rc, closed;
    time_t now;
    if (override != NULL && *override) length = snprintf(path, sizeof(path), "%s", override);
    else if (home != NULL && *home) length = snprintf(path, sizeof(path), "%s/.mu", home);
    else return "HOME or MU_AUTH_DIR is required for Codex";
    if (length < 0 || (size_t)length >= sizeof(path)) return "Codex credential path is too long";
    rc = mu_auth_store_open(path, 0, &store);
    if (rc == MU_AUTH_OK) {
        rc = mu_auth_store_load(&store, &p->credential);
        closed = mu_auth_store_close(&store);
        if (rc == MU_AUTH_OK) rc = closed;
    }
    if (rc != MU_AUTH_OK) return mu_auth_message(rc);
    now = time(NULL);
    if (now < 0 || p->credential.expires_at <= (uint64_t)now)
        return "Codex credential expired or clock unavailable. Run mu auth refresh explicitly; no inference was sent";
    return NULL;
}
#endif
#if defined(MU_WITH_CHAT) || defined(MU_WITH_GEMINI)
static int load_key(mu_provider_t *p, const char *variable)
{
    const char *key = getenv(variable);
    if (!mu_http_header_value(key, sizeof(p->api_key))) return 0;
    strcpy(p->api_key, key);
    return 1;
}
#endif
mu_provider_t *mu_provider_open(const mu_provider_options_t *o, mu_model_adapter_t *adapter, const char **error)
{
    mu_provider_t *p;
    mu_http_state_t http = {.limit = o->requests, .timeout_ms = 120000};
    uint32_t max_tokens = o->max_tokens;
    *error = "Invalid provider/model configuration";
    if (o->name == NULL || o->model == NULL || !*o->model || strlen(o->model) >= 128 ||
        (o->native && (strcmp(o->name, "deepseek") || strcmp(o->model, "deepseek-flash"))) ||
        o->instructions == NULL || strlen(o->instructions) > 16384 || o->requests == 0) return NULL;
    /* This option belongs to a documented service parameter, not a universal
     * model capability. Reject unsupported selections before loading identity.
     */
    if (!mu_catalog_accepts(o->name, o->model, o->reasoning_effort)) {
        *error = "Unsupported --reasoning-effort for this provider/model; no inference was sent";
        return NULL;
    }
    p = calloc(1, sizeof(*p));
    if (p == NULL) { *error = "Provider configuration allocation failed"; return NULL; }
    *error = "Unknown provider or provider not enabled in this build; no fallback";
#ifdef MU_WITH_CODEX
    if (strcmp(o->name, "codex") == 0) {
        if (max_tokens != 0) { *error = "--max-tokens is not a Codex parameter"; goto fail; }
        *error = load_codex(p);
        if (*error != NULL) goto fail;
        p->codex_http = (mu_codex_http_t){ &p->credential, http };
        p->codex = (mu_codex_config_t){ o->model, o->instructions, &p->codex_http, mu_codex_post, o->reasoning_effort, NULL };
        if (o->preview) {
            p->stream = (mu_codex_stream_t){mu_codex_post_stream, o->preview, o->preview_context};
            p->codex.post = NULL;
            p->codex.stream = &p->stream;
        }
        p->http = &p->codex_http.http;
        *adapter = mu_codex_model(&p->codex);
        return p;
    }
#endif
    if (!max_tokens) max_tokens = 4096u;
#ifdef MU_WITH_ANTHROPIC
    if (strcmp(o->name, "anthropic") == 0) {
        const char *key = getenv("MU_ANTHROPIC_API_KEY"), *workspace = getenv("MU_ANTHROPIC_WORKSPACE_ID");
        *error = "MU_ANTHROPIC_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!mu_http_header_value(key, sizeof(p->key))) goto fail;
        *error = "MU_ANTHROPIC_WORKSPACE_ID is oversized or invalid; no inference was sent";
        if (workspace != NULL && !mu_http_header_value(workspace, sizeof(p->workspace))) goto fail;
        strcpy(p->key, key);
        if (workspace != NULL) strcpy(p->workspace, workspace);
        p->anthropic_http = (mu_anthropic_http_t){ p->key, workspace == NULL ? NULL : p->workspace, http };
        p->anthropic = (mu_anthropic_config_t){ o->model, o->instructions, max_tokens, &p->anthropic_http, mu_anthropic_post };
        p->http = &p->anthropic_http.http;
        *adapter = mu_anthropic_model(&p->anthropic); *error = NULL;
        return p;
    }
#endif
#ifdef MU_WITH_CHAT
    p->chat = (mu_chat_config_t){.model = o->model, .instructions = o->instructions, .max_tokens = max_tokens};
#ifdef MU_WITH_KIMI
    if (strcmp(o->name, "kimi") == 0) {
        *error = "MU_KIMI_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!load_key(p, "MU_KIMI_API_KEY")) goto fail;
        p->kimi_http = (mu_kimi_http_t){p->api_key, http};
        p->chat.transport = &p->kimi_http;
        p->chat.post = mu_kimi_post;
        p->http = &p->kimi_http.http;
    }
#endif
#ifdef MU_WITH_GLM
    if (strcmp(o->name, "glm") == 0) {
        *error = "MU_GLM_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!load_key(p, "MU_GLM_API_KEY")) goto fail;
        p->glm_http = (mu_glm_http_t){p->api_key, http};
        p->chat.transport = &p->glm_http;
        p->chat.post = mu_glm_post;
        p->http = &p->glm_http.http;
    }
#endif
#ifdef MU_WITH_DEEPSEEK
    if (strcmp(o->name, "deepseek") == 0) {
        *error = "MU_DEEPSEEK_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!load_key(p, "MU_DEEPSEEK_API_KEY")) goto fail;
        p->deepseek_http = (mu_deepseek_http_t){p->api_key, http};
        p->chat.transport = &p->deepseek_http;
        p->chat.post = mu_deepseek_post;
        p->http = &p->deepseek_http.http;
        p->chat.reasoning_effort = o->reasoning_effort;
    }
#endif
#ifdef MU_WITH_DOUBAO
    if (strcmp(o->name, "doubao") == 0) {
        *error = "MU_DOUBAO_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!load_key(p, "MU_DOUBAO_API_KEY")) goto fail;
        p->doubao_http = (mu_doubao_http_t){p->api_key, http};
        p->chat.transport = &p->doubao_http;
        p->chat.post = mu_doubao_post;
        p->http = &p->doubao_http.http;
    }
#endif
    if (p->chat.post != NULL) {
        *adapter = o->native ? mu_chat_native(&p->chat) : mu_chat_model(&p->chat);
        *error = NULL;
        return p;
    }
#endif
#ifdef MU_WITH_GEMINI
    if (strcmp(o->name, "gemini") == 0) {
        *error = "Gemini requires a bare alphanumeric/dash/underscore/dot model ID; no inference was sent";
        if (!mu_gemini_model_id(o->model)) goto fail;
        *error = "MU_GEMINI_API_KEY is missing, oversized or invalid; no inference was sent";
        if (!load_key(p, "MU_GEMINI_API_KEY")) goto fail;
        p->gemini_http = (mu_gemini_http_t){p->api_key, o->model, http};
        p->gemini = (mu_gemini_config_t){o->instructions, max_tokens, &p->gemini_http, mu_gemini_post};
        p->http = &p->gemini_http.http; *adapter = mu_gemini_model(&p->gemini); *error = NULL; return p;
    }
#endif
fail:
    mu_provider_close(p);
    return NULL;
}
mu_provider_report_t mu_provider_report(const mu_provider_t *provider)
{
    mu_provider_report_t report = { provider->http->calls, provider->http->status, NULL };
#ifdef MU_WITH_CHAT
    if (provider->chat.post) report.failure_code = mu_chat_failure_code;
#endif
    return report;
}
void mu_provider_close(mu_provider_t *provider)
{
    if (provider != NULL) { OPENSSL_cleanse(provider, sizeof(*provider)); free(provider); }
}
