#include "glm_http.h"
mu_http_result_t mu_glm_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_glm_http_t *c = context;
    return mu_http_key_post(&c->http, "https://open.bigmodel.cn/api/paas/v4/chat/completions", "Authorization: Bearer ",
        c->api_key, body, cancel, response, capacity, size, status);
}
