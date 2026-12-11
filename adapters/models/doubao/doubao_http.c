#include "doubao_http.h"
mu_http_result_t mu_doubao_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_doubao_http_t *c = context;
    return mu_http_key_post(&c->http, "https://ark.cn-beijing.volces.com/api/v3/chat/completions", "Authorization: Bearer ",
        c->api_key, body, cancel, response, capacity, size, status);
}
