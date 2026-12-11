#include "gemini_http.h"
#include <stdio.h>
static int alphanumeric(unsigned char c)
{ return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'); }
int mu_gemini_model_id(const char *model)
{
    size_t i;
    if (model == NULL || !alphanumeric((unsigned char)model[0])) return 0;
    for (i = 0; i < 128 && model[i]; ++i)
        if (!alphanumeric((unsigned char)model[i]) && model[i] != '-' && model[i] != '_' && model[i] != '.') return 0;
    return i < 128;
}
mu_http_result_t mu_gemini_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_gemini_http_t *c = context;
    char url[256];
    int n;
    c->http.status = 0;
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (c->http.calls >= c->http.limit) return MU_HTTP_BUDGET;
    if (!mu_gemini_model_id(c->model)) return MU_HTTP_ERROR;
    n = snprintf(url, sizeof(url), "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent", c->model);
    if (n < 0 || (size_t)n >= sizeof(url)) return MU_HTTP_ERROR;
    return mu_http_key_post(&c->http, url, "x-goog-api-key: ", c->api_key, body, cancel, response, capacity, size, status);
}
