#include "deepseek_http.h"
mu_http_result_t mu_deepseek_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_deepseek_http_t *c = context;
    return mu_http_key_post(&c->http, "https://api.deepseek.com/chat/completions", "Authorization: Bearer ",
        c->api_key, body, cancel, response, capacity, size, status);
}
