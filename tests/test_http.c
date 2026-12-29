#define _POSIX_C_SOURCE 200809L
#include "shared/http.h"
#include "models/anthropic/anthropic_http.h"
#include "models/codex/codex_http.h"
#include "models/kimi/kimi_http.h"
#include "models/glm/glm_http.h"
#include "models/deepseek/deepseek_http.h"
#include "models/doubao/doubao_http.h"
#include "models/gemini/gemini_http.h"
#include "provider.h"
#include "shared/json.h"
#include "check.h"
#include <curl/curl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Intercept only the libcurl boundary. Production setup, buffers, progress,
 * budgets and provider headers run unchanged; perform cannot reach a network.
 */
typedef size_t (*write_fn)(char *, size_t, size_t, void *);
typedef int (*progress_fn)(void *, curl_off_t, curl_off_t, curl_off_t, curl_off_t);
static struct {
    write_fn write;
    progress_fn progress;
    void *write_data, *progress_data;
    int cancel, cancel_during, overflow, performs, peer, host, redirects, version, auth, account, api_version, workspace;
    CURLoption fail_option;
    CURLcode result, info_result;
    long status, timeout, connect;
    int google, offer_action;
    uint32_t expected_tokens;
    const char *effort;
    char url[256], credential[MU_HTTP_KEY_CAP];
} spy;
CURLcode __wrap_curl_easy_setopt(CURL *curl, CURLoption option, ...)
{
    va_list args;
    (void)curl;
    if (option == spy.fail_option) return CURLE_FAILED_INIT;
    va_start(args, option);
    if (option == CURLOPT_WRITEFUNCTION) spy.write = va_arg(args, write_fn);
    else if (option == CURLOPT_XFERINFOFUNCTION) spy.progress = va_arg(args, progress_fn);
    else if (option == CURLOPT_WRITEDATA) spy.write_data = va_arg(args, void *);
    else if (option == CURLOPT_XFERINFODATA) spy.progress_data = va_arg(args, void *);
    else if (option == CURLOPT_URL) {
        const char *url = va_arg(args, const char *);
        CHECK(strlen(url) < sizeof(spy.url)); strcpy(spy.url, url);
    } else if (option == CURLOPT_POSTFIELDS) {
        const char *body = va_arg(args, const char *);
        if (spy.expected_tokens) {
            mu_json_t json = {0}; yyjson_val *root;
            CHECK(mu_json_read(&json, body, strlen(body), 262144)); root = yyjson_doc_get_root(json.doc);
            if (yyjson_obj_get(root, "contents") != NULL)
                CHECK(yyjson_get_uint(yyjson_obj_get(yyjson_obj_get(root, "generationConfig"), "maxOutputTokens")) == spy.expected_tokens);
            else CHECK(yyjson_equals_str(yyjson_obj_get(root, "model"), "test-model") && yyjson_get_uint(yyjson_obj_get(root, "max_tokens")) == spy.expected_tokens);
            CHECK(yyjson_obj_get(root, "thinking") == NULL);
            if (spy.effort != NULL) CHECK(yyjson_equals_str(yyjson_obj_get(root, "reasoning_effort"), spy.effort));
            else CHECK(yyjson_obj_get(root, "reasoning_effort") == NULL);
            mu_json_close(&json);
        } else CHECK(strcmp(body, "{}") == 0);
    } else if (option == CURLOPT_HTTPHEADER) {
        struct curl_slist *node = va_arg(args, struct curl_slist *);
        for (; node != NULL; node = node->next) {
            if (strncmp(node->data, "Authorization: Bearer ", 22) == 0) {
                CHECK(strlen(node->data + 22) < sizeof(spy.credential)); strcpy(spy.credential, node->data + 22);
            }
            if (strncmp(node->data, "x-goog-api-key: ", 16) == 0) {
                spy.google = 1; CHECK(strlen(node->data + 16) < sizeof(spy.credential)); strcpy(spy.credential, node->data + 16);
            }
            if (strcmp(node->data, "Authorization: Bearer synthetic-key") == 0) spy.auth = 1;
            if (strcmp(node->data, "ChatGPT-Account-ID: synthetic-account") == 0) spy.account = 1;
            if (strcmp(node->data, "anthropic-version: " MU_ANTHROPIC_VERSION) == 0) spy.api_version = 1;
            if (strcmp(node->data, "anthropic-workspace-id: synthetic-workspace") == 0) spy.workspace = 1;
        }
    } else if (option < CURLOPTTYPE_OBJECTPOINT) {
        long value = va_arg(args, long);
        if (option == CURLOPT_SSL_VERIFYPEER) spy.peer = value == 1;
        if (option == CURLOPT_SSL_VERIFYHOST) spy.host = value == 2;
        if (option == CURLOPT_FOLLOWLOCATION) spy.redirects = value == 0;
        if (option == CURLOPT_HTTP_VERSION) spy.version = value == CURL_HTTP_VERSION_1_1;
        if (option == CURLOPT_TIMEOUT_MS) spy.timeout = value;
        if (option == CURLOPT_CONNECTTIMEOUT_MS) spy.connect = value;
    }
    va_end(args); return CURLE_OK;
}
CURLcode __wrap_curl_easy_perform(CURL *curl)
{
    char payload[] = "okay";
    (void)curl;
    ++spy.performs;
    CHECK(spy.peer && spy.host && spy.redirects && spy.version && spy.timeout > 0 && spy.connect <= 10000);
    CHECK(spy.write != NULL && spy.progress != NULL);
    if (spy.cancel_during) spy.cancel = 1;
    if (spy.progress(spy.progress_data, 0, 0, 0, 0)) return CURLE_ABORTED_BY_CALLBACK;
    CHECK(spy.write(NULL, 0, 1, spy.write_data) == 0);
    if (spy.overflow) { CHECK(spy.write(NULL, (size_t)-1, 2, spy.write_data) == 0); return CURLE_WRITE_ERROR; }
    if (spy.offer_action) {
        /* An error body or a partial transfer can look like a complete decision. */
        char action[] = "{\"id\":\"private-id\",\"choices\":[{\"index\":0,\"finish_reason\":\"tool_calls\","
            "\"message\":{\"role\":\"assistant\",\"tool_calls\":[{\"id\":\"private-call\",\"type\":\"function\","
            "\"function\":{\"name\":\"probe\",\"arguments\":\"{}\"}}]}}],"
            "\"usage\":{\"prompt_tokens\":1,\"completion_tokens\":1,\"total_tokens\":2}}";
        CHECK(spy.write(action, 1, sizeof(action) - 1, spy.write_data) == sizeof(action) - 1);
        return spy.result;
    }
    if (spy.result != CURLE_OK) return spy.result;
    if (spy.write(payload, 1, 2, spy.write_data) != 2 || spy.write(payload + 2, 1, 2, spy.write_data) != 2) return CURLE_WRITE_ERROR;
    return CURLE_OK;
}
CURLcode __wrap_curl_easy_getinfo(CURL *curl, CURLINFO info, ...)
{
    va_list args;
    long *status;
    (void)curl; CHECK(info == CURLINFO_RESPONSE_CODE);
    va_start(args, info); status = va_arg(args, long *); *status = spy.status; va_end(args);
    return spy.info_result;
}
static int cancelled(void *context) { (void)context; return spy.cancel; }
static void reset(void) { memset(&spy, 0, sizeof(spy)); spy.status = 200; }
static void prefix(void *context, size_t received)
{
    size_t *last = context;
    CHECK(received == *last + 2 && spy.status == 200 && spy.info_result == CURLE_OK);
    *last = received;
}
static void shared_transport(void)
{
    mu_cancel_t cancel = {cancelled, NULL};
    mu_http_state_t state;
    const char *headers[] = {"Authorization: Bearer synthetic-key"};
    char output[4]; size_t size; long status;
    size_t i;
    for (i = 0; i < 9; ++i) {
        size_t notified = 0;
        mu_http_receiver_t receiver = {prefix, &notified};
        mu_http_result_t expected = MU_HTTP_OK;
        reset(); state = (mu_http_state_t){1, 0, 120000, 0}; size = 99; status = 99;
        if (i == 1) { spy.result = CURLE_OPERATION_TIMEDOUT; expected = MU_HTTP_TIMEOUT; }
        if (i == 2) { spy.result = CURLE_SSL_CONNECT_ERROR; expected = MU_HTTP_ERROR; }
        if (i == 3) { spy.cancel_during = 1; expected = MU_HTTP_CANCELLED; }
        if (i == 4) { spy.overflow = 1; expected = MU_HTTP_CAPACITY; }
        if (i == 5) { spy.info_result = CURLE_BAD_FUNCTION_ARGUMENT; expected = MU_HTTP_ERROR; }
        if (i == 6) spy.status = 429;
        if (i == 7) { spy.fail_option = CURLOPT_SSL_VERIFYPEER; expected = MU_HTTP_ERROR; }
        if (i == 8) expected = MU_HTTP_CAPACITY;
        CHECK(mu_http_post(&state, "https://example.invalid/v1", headers, 1, "{}", &cancel,
                           output, i == 8 ? 3u : sizeof(output), &size, &status, &receiver) == expected);
        CHECK(notified == (i == 0 ? 4u : i == 8 ? 2u : 0u));
        CHECK(spy.performs == (i == 7 ? 0 : 1) && state.calls == (size_t)spy.performs);
        if (expected == MU_HTTP_OK) CHECK(size == 4 && status == spy.status && memcmp(output, "okay", 4) == 0);
        else CHECK(size == 99 && status == 99);
        if (i == 5) CHECK(state.status == 0);
    }
    reset(); state = (mu_http_state_t){0, 0, 1000, 0}; size = 99; status = 99;
    CHECK(mu_http_post(&state, "https://example.invalid", headers, 1, "{}", &cancel, output, sizeof(output), &size, &status, NULL) == MU_HTTP_BUDGET);
    state.limit = 1; spy.cancel = 1;
    CHECK(mu_http_post(&state, "https://example.invalid", headers, 1, "{}", &cancel, output, sizeof(output), &size, &status, NULL) == MU_HTTP_CANCELLED);
    spy.cancel = 0;
    CHECK(mu_http_post(&state, "http://example.invalid", headers, 1, "{}", &cancel, output, sizeof(output), &size, &status, NULL) == MU_HTTP_ERROR);
    headers[0] = "Authorization: secret\r\nInjected: yes";
    CHECK(mu_http_post(&state, "https://example.invalid", headers, 1, "{}", &cancel, output, sizeof(output), &size, &status, NULL) == MU_HTTP_ERROR);
    CHECK(spy.performs == 0 && state.calls == 0 && size == 99 && status == 99);
    {
        char *key = malloc(MU_HTTP_KEY_CAP + 1u);
        CHECK(key != NULL);
        for (i = MU_HTTP_KEY_CAP - 1u; i <= MU_HTTP_KEY_CAP; ++i) {
            memset(key, 'k', i); key[i] = 0; reset(); state = (mu_http_state_t){1, 0, 1000, 0}; size = 99; status = 99;
            CHECK(mu_http_key_post(&state, "https://example.invalid", "Authorization: Bearer ", key,
                "{}", &cancel, output, sizeof(output), &size, &status) == (i < MU_HTTP_KEY_CAP ? MU_HTTP_OK : MU_HTTP_ERROR));
            CHECK(spy.performs == (i < MU_HTTP_KEY_CAP ? 1 : 0));
            if (i == MU_HTTP_KEY_CAP) CHECK(size == 99 && status == 99);
        }
        free(key);
    }
}
static void provider_headers(void)
{
#if defined(MU_WITH_CODEX) || defined(MU_WITH_ANTHROPIC)
    mu_cancel_t cancel = {cancelled, NULL};
    char output[4]; size_t size = 99; long status = 99;
#endif
#ifdef MU_WITH_CODEX
    mu_auth_credential_t *credential = calloc(1, sizeof(*credential));
    mu_codex_http_t codex = {credential, {1, 0, 1000, 0}};
    CHECK(credential != NULL); strcpy(credential->access, "synthetic-key"); strcpy(credential->account_id, "synthetic-account");
    reset(); CHECK(mu_codex_post(&codex, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_OK);
    CHECK(strcmp(spy.url, "https://chatgpt.com/backend-api/codex/responses") == 0 && spy.auth && spy.account && !spy.api_version);
    CHECK(codex.http.calls == 1 && codex.http.status == 200 && spy.connect == 1000);
    free(credential);
#endif
#ifdef MU_WITH_ANTHROPIC
    {
        mu_anthropic_http_t anthropic = {"synthetic-key", "synthetic-workspace", {1, 0, 1000, 0}};
        reset(); CHECK(mu_anthropic_post(&anthropic, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_OK);
        CHECK(strcmp(spy.url, "https://api.anthropic.com/v1/messages") == 0 && spy.auth && spy.api_version && spy.workspace && !spy.account);
        CHECK(anthropic.http.calls == 1 && anthropic.http.status == 200);
        CHECK(mu_anthropic_post(&anthropic, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_BUDGET);
        CHECK(spy.performs == 1);
        reset(); anthropic.http.calls = 0; anthropic.api_key = "synthetic\nkey";
        CHECK(mu_anthropic_post(&anthropic, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_ERROR);
        CHECK(spy.performs == 0 && anthropic.http.calls == 0);
        anthropic.api_key = "synthetic-key"; anthropic.workspace = "bad\rworkspace";
        CHECK(mu_anthropic_post(&anthropic, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_ERROR);
        spy.cancel = 1;
        CHECK(mu_anthropic_post(&anthropic, "{}", &cancel, output, sizeof(output), &size, &status) == MU_HTTP_CANCELLED);
    }
#endif
}
#if defined(MU_WITH_KIMI) || defined(MU_WITH_GLM) || defined(MU_WITH_DEEPSEEK) || defined(MU_WITH_DOUBAO) || defined(MU_WITH_GEMINI)
static void key_services(void)
{
    mu_cancel_t cancel = {cancelled, NULL};
    char response[4]; size_t size; long status;
    size_t i, j;
    const struct { uint32_t option, expected; } limits[] = {{321, 321}, {0, 4096}};
#ifdef MU_WITH_KIMI
    mu_kimi_http_t kimi = {"synthetic-key", {1, 0, 1000, 0}};
#endif
#ifdef MU_WITH_GLM
    mu_glm_http_t glm = {"synthetic-key", {1, 0, 1000, 0}};
#endif
#ifdef MU_WITH_DEEPSEEK
    mu_deepseek_http_t deepseek = {"synthetic-key", {1, 0, 1000, 0}};
#endif
#ifdef MU_WITH_DOUBAO
    mu_doubao_http_t doubao = {"synthetic-key", {1, 0, 1000, 0}};
#endif
#ifdef MU_WITH_GEMINI
    mu_gemini_http_t gemini = {"synthetic-key", "test-model", {1, 0, 1000, 0}};
#endif
    struct service_case {
        void *transport; mu_http_post_fn post; mu_http_state_t *http; const char **key;
        const char *url, *name, *variable; int google;
    } cases[] = {
#ifdef MU_WITH_KIMI
        {&kimi, mu_kimi_post, &kimi.http, &kimi.api_key, "https://api.moonshot.cn/v1/chat/completions", "kimi", "MU_KIMI_API_KEY", 0},
#endif
#ifdef MU_WITH_GLM
        {&glm, mu_glm_post, &glm.http, &glm.api_key, "https://open.bigmodel.cn/api/paas/v4/chat/completions", "glm", "MU_GLM_API_KEY", 0},
#endif
#ifdef MU_WITH_DEEPSEEK
        {&deepseek, mu_deepseek_post, &deepseek.http, &deepseek.api_key, "https://api.deepseek.com/chat/completions", "deepseek", "MU_DEEPSEEK_API_KEY", 0},
#endif
#ifdef MU_WITH_DOUBAO
        {&doubao, mu_doubao_post, &doubao.http, &doubao.api_key, "https://ark.cn-beijing.volces.com/api/v3/chat/completions", "doubao", "MU_DOUBAO_API_KEY", 0},
#endif
#ifdef MU_WITH_GEMINI
        {&gemini, mu_gemini_post, &gemini.http, &gemini.api_key, "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent", "gemini", "MU_GEMINI_API_KEY", 1},
#endif
    };
    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        struct service_case *c = &cases[i];
        mu_provider_options_t options = {c->name, "test-model", "policy", 1, 0, NULL, NULL, NULL};
        mu_model_adapter_t adapter = {0}; mu_provider_t *owner; const char *error;
        size = 99; status = 99; reset();
        CHECK(c->post(c->transport, "{}", &cancel, response, sizeof(response), &size, &status) == MU_HTTP_OK);
        CHECK(strcmp(spy.url, c->url) == 0 && spy.google == c->google && spy.auth == !c->google);
        CHECK(!spy.account && !spy.workspace && !spy.api_version && strcmp(spy.credential, "synthetic-key") == 0);
        CHECK(c->http->calls == 1 && c->http->status == 200 && size == 4 && status == 200);
        CHECK(c->post(c->transport, "{}", &cancel, response, sizeof(response), &size, &status) == MU_HTTP_BUDGET && spy.performs == 1);
        reset(); c->http->calls = 0; *c->key = "bad\nkey"; size = 99; status = 99;
        CHECK(c->post(c->transport, "{}", &cancel, response, sizeof(response), &size, &status) == MU_HTTP_ERROR);
        CHECK(spy.performs == 0 && c->http->calls == 0 && size == 99 && status == 99);
        spy.cancel = 1;
        CHECK(c->post(c->transport, "{}", &cancel, response, sizeof(response), &size, &status) == MU_HTTP_CANCELLED);
        reset();
        CHECK(setenv("MU_ANTHROPIC_API_KEY", "other-key", 1) == 0 && setenv("OPENAI_API_KEY", "other-key", 1) == 0);
        CHECK(unsetenv(c->variable) == 0 && mu_provider_open(&options, &adapter, &error) == NULL && error != NULL);
        CHECK(setenv(c->variable, "bad\rkey", 1) == 0 && mu_provider_open(&options, &adapter, &error) == NULL);
        for (j = 0; j < sizeof(limits) / sizeof(limits[0]); ++j) {
            mu_record_t record = {0}; mu_context_t context = {&record, 1}; mu_request_t request = {0}; mu_model_output_t out;
            void *state = NULL;
            reset(); options.max_tokens = limits[j].option;
            CHECK(setenv(c->variable, "synthetic-key", 1) == 0);
            owner = mu_provider_open(&options, &adapter, &error);
            CHECK(owner != NULL && error == NULL && mu_provider_report(owner).attempts == 0);
            CHECK(unsetenv(c->variable) == 0 && adapter.open(adapter.configuration, &state) == 0 && state != NULL);
            record.kind = MU_RECORD_USER; record.data.user = (mu_bytes_t){(const unsigned char *)"task", 4};
            request.kind = MU_MODEL_REQUEST; request.id = 1; spy.expected_tokens = limits[j].expected;
            CHECK(adapter.prepare(state, &(mu_model_input_t){.context = &context}, NULL, 0, &request, &cancel, &out) == 0);
            CHECK(out.decision.kind == MU_DECISION_FAILURE && out.decision.count == 0);
            CHECK(spy.performs == 1 && strcmp(spy.url, c->url) == 0 && strcmp(spy.credential, "synthetic-key") == 0);
            CHECK(spy.google == c->google && spy.auth == !c->google && mu_provider_report(owner).attempts == 1);
            CHECK(spy.timeout == 120000 && spy.connect == 10000);
            adapter.discard(state);
            CHECK(adapter.close(state) == 0); mu_provider_close(owner);
        }
    }
#ifdef MU_WITH_GEMINI
    {
        const char *bad[] = {"", ".", "..", "../escape", "models/test", "test?key=secret", "x#fragment", "x%2f..", "x@host", "x:method", "x\\\\y", "x\n"};
        char maximum[129];
        gemini.api_key = "synthetic-key"; gemini.http.calls = 0;
        for (i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
            reset(); gemini.model = bad[i]; CHECK(!mu_gemini_model_id(bad[i]));
            CHECK(mu_gemini_post(&gemini, "{}", &cancel, response, sizeof(response), &size, &status) == MU_HTTP_ERROR && spy.performs == 0);
        }
        memset(maximum, 'a', 127); maximum[127] = 0; CHECK(mu_gemini_model_id(maximum));
        maximum[127] = 'a'; maximum[128] = 0; CHECK(!mu_gemini_model_id(maximum));
    }
#endif
}
#endif
static void assembly(void)
{
    mu_provider_options_t options = {"unknown", "test-model", "policy", 1, 0, NULL, NULL, NULL};
    mu_model_adapter_t adapter = {0};
    mu_provider_t *provider;
    const char *error;
    char directory[] = "/tmp/mu-provider-store-XXXXXX", lock[128];
    reset(); CHECK(mkdtemp(directory) != NULL && setenv("MU_AUTH_DIR", directory, 1) == 0);
    CHECK(setenv("MU_ANTHROPIC_API_KEY", "synthetic-key", 1) == 0 && unsetenv("MU_ANTHROPIC_WORKSPACE_ID") == 0);
    CHECK(mu_provider_open(&options, &adapter, &error) == NULL && error != NULL && adapter.open == NULL);
    options.name = "codex";
    CHECK(mu_provider_open(&options, &adapter, &error) == NULL && error != NULL);
    options.name = "anthropic";
    provider = mu_provider_open(&options, &adapter, &error);
#ifdef MU_WITH_ANTHROPIC
    {
        void *state = NULL;
        CHECK(provider != NULL && error == NULL && mu_provider_report(provider).attempts == 0);
        CHECK(adapter.open(adapter.configuration, &state) == 0 && state != NULL);
        CHECK(adapter.close(state) == 0); mu_provider_close(provider);
        CHECK(unsetenv("MU_ANTHROPIC_API_KEY") == 0);
        CHECK(mu_provider_open(&options, &adapter, &error) == NULL && error != NULL);
    }
#else
    CHECK(provider == NULL && error != NULL);
#endif
    CHECK(spy.performs == 0);
    CHECK(snprintf(lock, sizeof(lock), "%s/.lock", directory) > 0);
#ifdef MU_WITH_CODEX
    CHECK(unlink(lock) == 0);
#endif
    CHECK(rmdir(directory) == 0);
}
static void deepseek_controls(void)
{
    const char *others[] = {"codex", "anthropic", "kimi", "glm", "doubao", "gemini", "unknown"};
    const char *bad[] = {"", "MAX", "xhigh", "medium", "max ", "arbitrary", "bad\nvalue"};
    mu_provider_options_t options = {"deepseek", "test-model", "policy", 1, 321, "max", NULL, NULL};
    mu_model_adapter_t adapter = {0}; const char *error; size_t i;
    reset(); CHECK(unsetenv("MU_DEEPSEEK_API_KEY") == 0);
    for (i = 0; i < sizeof(others) / sizeof(others[0]); ++i) {
        options.name = others[i];
        CHECK(mu_provider_open(&options, &adapter, &error) == NULL && strstr(error, "Unsupported --reasoning-effort") != NULL);
        CHECK(adapter.open == NULL && spy.performs == 0);
    }
    options.name = "deepseek";
    for (i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
        options.reasoning_effort = bad[i];
        CHECK(mu_provider_open(&options, &adapter, &error) == NULL && strstr(error, "Unsupported --reasoning-effort") != NULL);
        CHECK(adapter.open == NULL && spy.performs == 0);
    }
#ifdef MU_WITH_DEEPSEEK
    {
        enum body { MALFORMED, ACTION, OVERSIZED };
        const struct {
            const char *effort;
            long status;
            CURLcode result;
            enum body body;
            const char *failure;
        } cases[] = {
            {NULL, 200, CURLE_OK, MALFORMED, "protocol"},
            {"none", 200, CURLE_OK, MALFORMED, "protocol"},
            {"low", 200, CURLE_OK, MALFORMED, "protocol"},
            {"high", 200, CURLE_OK, MALFORMED, "protocol"},
            {"max", 200, CURLE_OK, MALFORMED, "protocol"},
            {"high", 200, CURLE_OK, ACTION, NULL},
            {"high", 401, CURLE_OK, ACTION, "http"},
            {"high", 403, CURLE_OK, ACTION, "http"},
            {"high", 500, CURLE_OK, ACTION, "http"},
            {"high", 500, CURLE_PARTIAL_FILE, ACTION, "incomplete"},
            {"high", 500, CURLE_RECV_ERROR, MALFORMED, "incomplete"},
            {"high", 200, CURLE_RECV_ERROR, ACTION, "incomplete"},
            {"high", 500, CURLE_OPERATION_TIMEDOUT, ACTION, "timeout"},
            {"high", 500, CURLE_WRITE_ERROR, OVERSIZED, "wire_capacity"},
            {"high", 0, CURLE_RECV_ERROR, MALFORMED, "transport"},
            {"high", 0, CURLE_OK, ACTION, "transport"},
            {"high", 999, CURLE_OK, ACTION, "transport"}
        };
        for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
            mu_provider_t *owner; void *state = NULL; mu_cancel_t cancel = {cancelled, NULL};
            mu_record_t record = {0}; mu_context_t context = {&record, 1}; mu_request_t request = {0}; mu_model_output_t out;
            reset(); options.reasoning_effort = spy.effort = cases[i].effort;
            spy.status = cases[i].status; spy.result = cases[i].result;
            spy.offer_action = cases[i].body == ACTION; spy.overflow = cases[i].body == OVERSIZED;
            CHECK(setenv("MU_DEEPSEEK_API_KEY", "synthetic-key", 1) == 0);
            owner = mu_provider_open(&options, &adapter, &error); CHECK(owner != NULL && error == NULL);
            CHECK(adapter.open(adapter.configuration, &state) == 0 && state != NULL);
            record.kind = MU_RECORD_USER; record.data.user = (mu_bytes_t){(const unsigned char *)"task", 4};
            request.kind = MU_MODEL_REQUEST; request.id = 1; spy.expected_tokens = 321;
            CHECK(adapter.prepare(state, &(mu_model_input_t){.context = &context}, NULL, 0, &request, &cancel, &out) == 0);
            CHECK(spy.performs == 1 && strcmp(spy.url, "https://api.deepseek.com/chat/completions") == 0);
            CHECK(mu_provider_report(owner).attempts == 1 && mu_provider_report(owner).status == (spy.status == 999 ? 0 : spy.status));
            if (cases[i].failure) {
                const char *actual = mu_chat_failure_code(out.text);
                CHECK(out.decision.kind == MU_DECISION_FAILURE && out.decision.actions == NULL);
                CHECK(out.decision.count == 0 && !out.usage.known);
                if (strcmp(actual, cases[i].failure))
                    fprintf(stderr, "HTTP %ld curl=%d expected=%s got=%s\n", spy.status, (int)spy.result, cases[i].failure, actual);
                CHECK(!strcmp(actual, cases[i].failure));
            } else {
                CHECK(out.decision.kind == MU_DECISION_ACTIONS && out.decision.count == 1 && out.usage.known);
            }
            adapter.discard(state); CHECK(adapter.close(state) == 0); mu_provider_close(owner);
        }
        CHECK(unsetenv("MU_DEEPSEEK_API_KEY") == 0);
    }
#endif
}
int main(void)
{
    CHECK(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK);
    shared_transport(); provider_headers(); assembly();
#if defined(MU_WITH_KIMI) || defined(MU_WITH_GLM) || defined(MU_WITH_DEEPSEEK) || defined(MU_WITH_DOUBAO) || defined(MU_WITH_GEMINI)
    key_services();
#endif
    deepseek_controls(); curl_global_cleanup();
    puts("http: production transport intercepted at libcurl; no network or real credentials"); return 0;
}
