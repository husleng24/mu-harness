/* Test transport only. Each private socket carries one complete JSON request
 * followed by EOF, then the unmodified HTTP 200 body followed by EOF. */
#include "models/deepseek/deepseek_http.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

mu_http_result_t mu_deepseek_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_deepseek_http_t *service = context;
    struct sockaddr_un endpoint = {0};
    size_t sent = 0, length = strlen(body), used = 0;
    const char *home = getenv("HOME");
    int fd, n;
    char extra;
    service->http.status = 0;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (service->http.calls >= service->http.limit) return MU_HTTP_BUDGET;
    if (!home || strcmp(service->api_key, "fixture-only")) return MU_HTTP_ERROR;
    endpoint.sun_family = AF_UNIX;
    n = snprintf(endpoint.sun_path, sizeof(endpoint.sun_path), "%s/peer", home);
    if (n < 0 || (size_t)n >= sizeof(endpoint.sun_path)) return MU_HTTP_ERROR;
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return MU_HTTP_ERROR;
    if (connect(fd, (const struct sockaddr *)&endpoint, sizeof(endpoint))) goto failed;
    ++service->http.calls;
    while (sent < length) {
        ssize_t count = write(fd, body + sent, length - sent);
        if (count <= 0) goto failed;
        sent += (size_t)count;
    }
    if (shutdown(fd, SHUT_WR)) goto failed;
    while (used < capacity) {
        ssize_t count = read(fd, response + used, capacity - used);
        if (count < 0) goto failed;
        if (!count) break;
        used += (size_t)count;
    }
    if (!used || (used == capacity && read(fd, &extra, 1) != 0)) goto failed;
    if (close(fd)) return MU_HTTP_ERROR;
    *size = used;
    *status = service->http.status = 200;
    return MU_HTTP_OK;
failed:
    (void)close(fd);
    return MU_HTTP_ERROR;
}
