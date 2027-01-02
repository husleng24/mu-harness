/* Benchmark transport only. One private Unix stream per production CLI Run.
 * No resolver, credential forwarding, protocol translation or automatic retry. */
#define _POSIX_C_SOURCE 200809L
#include "models/deepseek/deepseek_http.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>

/* Fixed at link time. The guest and peer must both select the new wire;
 * no request can negotiate a larger limit on a historical study channel. */
#ifdef MU_STUDY_NATIVE
#define TAG UINT32_C(0x6d757332) /* mus2 */
#define REQUEST_BYTES 1048576u
#else
#define TAG UINT32_C(0x6d757331) /* mus1 */
#define REQUEST_BYTES 262144u
#endif

static int endpoint(void)
{
    const char *text = getenv("MU_R67_MODEL_FD");
    struct sockaddr_storage peer;
    socklen_t length = sizeof(peer);
    int fd = 0, type;
    if (!text || *text < '1' || *text > '9') return -1;
    while (*text) {
        int digit = *text++ - '0';
        if (digit < 0 || digit > 9 || fd > (INT_MAX-digit)/10) return -1;
        fd = fd*10+digit;
    }
    if (fd < 3 || fcntl(fd, F_SETFD, FD_CLOEXEC) != 0 ||
        getpeername(fd, (struct sockaddr *)&peer, &length) || peer.ss_family != AF_UNIX) return -1;
    length = sizeof(type);
    if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &length) || type != SOCK_STREAM) return -1;
    return fd;
}

static int64_t millis(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) || t.tv_sec < 0 || t.tv_sec > (INT64_MAX-1000)/1000) return -1;
    return (int64_t)t.tv_sec*1000+t.tv_nsec/1000000;
}

/* Use nonblocking transfers so a stalled peer cannot mask a deadline or
 * cancellation. A short transfer advances the same frame, never a new call. */
static mu_http_result_t transfer(int fd, const void *src, void *dst, size_t size, int64_t end,
                                 const mu_cancel_t *cancel)
{
    struct pollfd p = {fd, src ? POLLOUT : POLLIN, 0};
    size_t done = 0;
    while (done < size) {
        int64_t now = millis();
        ssize_t n;
        int ready;
        if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
        if (now < 0) return MU_HTTP_ERROR;
        if (now >= end) return MU_HTTP_TIMEOUT;
        ready = poll(&p, 1, end-now < 100 ? (int)(end-now) : 100);
        if (!ready || (ready < 0 && errno == EINTR)) continue;
        if (ready < 0 || p.revents != p.events) return MU_HTTP_INCOMPLETE;
        if (src)
            n = send(fd, (const unsigned char *)src+done, size-done, MSG_DONTWAIT|MSG_NOSIGNAL);
        else
            n = recv(fd, (unsigned char *)dst+done, size-done, MSG_DONTWAIT);
        if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
        if (n <= 0) return MU_HTTP_INCOMPLETE;
        done += (size_t)n;
    }
    return MU_HTTP_OK;
}

mu_http_result_t mu_deepseek_post(void *context, const char *body, const mu_cancel_t *cancel,
                                   char *response, size_t capacity, size_t *size, long *status)
{
    mu_deepseek_http_t *service = context;
    mu_http_state_t *state = &service->http;
    mu_http_result_t rc;
    struct pollfd p;
    uint32_t header[4], seq, code, bytes;
    size_t length = strlen(body);
    int64_t now = millis(), end;
    state->status = 0;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (state->calls >= state->limit || state->calls >= 70) return MU_HTTP_BUDGET;
    if (now < 0 || state->timeout_ms <= 0 || state->timeout_ms > INT64_MAX-now ||
        strcmp(service->api_key, "mu-r67-synthetic") || !length || length > REQUEST_BYTES)
        return MU_HTTP_ERROR;
    end = now+state->timeout_ms;
    p = (struct pollfd){endpoint(), POLLIN, 0};
    if (p.fd < 0 || poll(&p, 1, 0)) return MU_HTTP_ERROR;
    seq = (uint32_t)++state->calls;
    header[0] = htonl(TAG);
    header[1] = htonl(seq);
    header[2] = 0;
    header[3] = htonl((uint32_t)length);
    rc = transfer(p.fd, header, NULL, sizeof(header), end, cancel);
    if (rc == MU_HTTP_OK) rc = transfer(p.fd, body, NULL, length, end, cancel);
    if (rc == MU_HTTP_OK) rc = transfer(p.fd, NULL, header, sizeof(header), end, cancel);
    if (rc != MU_HTTP_OK) return rc;
    code = ntohl(header[2]);
    bytes = ntohl(header[3]);
    if (ntohl(header[0]) != TAG || ntohl(header[1]) != seq || code < 200 || code > 599)
        return MU_HTTP_ERROR;
    state->status = (long)code;
    if (bytes > capacity || bytes > MU_CHAT_WIRE_CAP) return MU_HTTP_CAPACITY;
    rc = transfer(p.fd, NULL, response, (size_t)bytes, end, cancel);
    if (rc != MU_HTTP_OK) return rc;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (poll(&p, 1, 0)) return MU_HTTP_ERROR;
    *size = bytes;
    *status = state->status;
    return MU_HTTP_OK;
}
