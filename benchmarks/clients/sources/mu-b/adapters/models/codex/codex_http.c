#include "codex_http.h"
#include <openssl/crypto.h>
#include <stdio.h>

mu_http_result_t mu_codex_post_stream(void *context, const char *body, const mu_cancel_t *cancel,
                              char *response, size_t capacity, size_t *size, long *status,
                              const mu_http_receiver_t *receiver)
{
    mu_codex_http_t *config = context;
    char authorization[MU_AUTH_TOKEN_CAP + 32u], account[MU_AUTH_ACCOUNT_CAP + 32u];
    const char *headers[] = { authorization, account, "Content-Type: application/json",
        "Accept: text/event-stream", "OpenAI-Beta: responses=experimental", "originator: mu-harness" };
    mu_http_result_t rc;
    config->http.status = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (config->http.calls >= config->http.limit) return MU_HTTP_BUDGET;
    if (config->credential == NULL ||
        !mu_http_header_value(config->credential->access, sizeof(config->credential->access)) ||
        !mu_http_header_value(config->credential->account_id, sizeof(config->credential->account_id))) return MU_HTTP_ERROR;
    (void)snprintf(authorization, sizeof(authorization), "Authorization: Bearer %s", config->credential->access);
    (void)snprintf(account, sizeof(account), "ChatGPT-Account-ID: %s", config->credential->account_id);
    rc = mu_http_post(&config->http, "https://chatgpt.com/backend-api/codex/responses", headers,
                      sizeof(headers) / sizeof(headers[0]), body, cancel, response, capacity, size, status, receiver);
    OPENSSL_cleanse(authorization, sizeof(authorization));
    OPENSSL_cleanse(account, sizeof(account));
    return rc;
}
mu_http_result_t mu_codex_post(void *context, const char *body, const mu_cancel_t *cancel,
                              char *response, size_t capacity, size_t *size, long *status)
{
    return mu_codex_post_stream(context, body, cancel, response, capacity, size, status, NULL);
}
