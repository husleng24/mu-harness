#define _POSIX_C_SOURCE 200809L
#include "posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

uint64_t mu_posix_now_ms(void)
{
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value) != 0 || value.tv_sec < 0 ||
        (uint64_t)value.tv_sec > (UINT64_MAX - 999) / 1000) return UINT64_MAX;
    return (uint64_t)value.tv_sec * 1000 + (uint64_t)value.tv_nsec / 1000000;
}
mu_posix_result_t mu_posix_notice(FILE *output, const char *text, uint64_t deadline,
                                 const volatile sig_atomic_t *cancel)
{
    int fd = fileno(output), flags = fcntl(fd, F_GETFL);
    size_t used = 0, size = strlen(text);
    mu_posix_result_t rc = MU_POSIX_IO;
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) != 0) return rc;
    if (fflush(output) != 0) goto done;
    /* Readiness is not a promise that the entire message fits. Nonblocking
     * writes keep a full output pipe from trapping the CLI inside write().
     */
    while (used < size) {
        struct pollfd event = { fd, POLLOUT, 0 };
        uint64_t now;
        int pause, ready;
        ssize_t count;
        if (cancel != NULL && *cancel) { rc = MU_POSIX_CANCELLED; goto done; }
        now = mu_posix_now_ms();
        if (now == UINT64_MAX) { rc = MU_POSIX_IO; goto done; }
        if (now >= deadline) { rc = MU_POSIX_TIMEOUT; goto done; }
        pause = deadline - now > 100 ? 100 : (int)(deadline - now);
        ready = poll(&event, 1, pause);
        if (ready < 0) { if (errno == EINTR) continue; rc = MU_POSIX_IO; goto done; }
        if (ready == 0) continue;
        count = write(fd, text + used, size - used);
        if (count < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (count <= 0) { rc = MU_POSIX_IO; goto done; }
        used += (size_t)count;
    }
    rc = MU_POSIX_OK;
done:
    if (fcntl(fd, F_SETFL, flags) != 0) rc = MU_POSIX_IO;
    return rc;
}
