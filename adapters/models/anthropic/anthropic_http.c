#include "anthropic_http.h"
#include <openssl/crypto.h>
#include <stdio.h>

mu_http_result_t mu_anthropic_post(void *context, const char *body, const mu_cancel_t *cancel,
                                  char *response, size_t capacity, size_t *size, long *status)
{
    mu_anthropic_http_t *config = context;
    char authorization[MU_ANTHROPIC_KEY_CAP + 32u], workspace[MU_ANTHROPIC_WORKSPACE_CAP + 32u];
    const char *headers[] = { authorization, "anthropic-version: " MU_ANTHROPIC_VERSION,
        "Content-Type: application/json", "Accept: application/json", workspace };
    mu_http_result_t rc;
    config->http.status = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (config->http.calls >= config->http.limit) return MU_HTTP_BUDGET;
    if (!mu_http_header_value(config->api_key, MU_ANTHROPIC_KEY_CAP) ||
        (config->workspace != NULL && !mu_http_header_value(config->workspace, MU_ANTHROPIC_WORKSPACE_CAP))) return MU_HTTP_ERROR;
    (void)snprintf(authorization, sizeof(authorization), "Authorization: Bearer %s", config->api_key);
    if (config->workspace != NULL)
        (void)snprintf(workspace, sizeof(workspace), "anthropic-workspace-id: %s", config->workspace);
    rc = mu_http_post(&config->http, "https://api.anthropic.com/v1/messages", headers,
                      config->workspace == NULL ? 4u : 5u, body, cancel, response, capacity, size, status, NULL);
    OPENSSL_cleanse(authorization, sizeof(authorization));
    OPENSSL_cleanse(workspace, sizeof(workspace));
    return rc;
}
