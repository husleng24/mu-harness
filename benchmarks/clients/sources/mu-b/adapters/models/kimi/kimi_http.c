#include "kimi_http.h"
mu_http_result_t mu_kimi_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_kimi_http_t *c = context;
    return mu_http_key_post(&c->http, "https://api.moonshot.cn/v1/chat/completions", "Authorization: Bearer ",
        c->api_key, body, cancel, response, capacity, size, status);
}
