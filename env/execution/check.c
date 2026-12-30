#define _POSIX_C_SOURCE 200809L
#include "internal.h"
#ifdef __linux__
#include "evidence/collector.h"
#include "platform/clock.h"
#include "platform/nonce.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

/* Only a trusted launcher supplies the private endpoint. Neither task data
 * nor command output selects a peer. A new token binds each response. */
int mu_check_prepare(int fd)
{
    int type, flags;
    struct sockaddr_storage peer;
    socklen_t n = sizeof(type), size = sizeof(peer);
    if (fd < 3 || getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &n) || type != SOCK_SEQPACKET) return 0;
    if (getpeername(fd, (struct sockaddr *)&peer, &size) || peer.ss_family != AF_UNIX) return 0;
    flags = fcntl(fd, F_GETFD);
    return flags >= 0 && !fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

/* The version and three decimal fields fit in 128 bytes. The reply limit
 * belongs to mu-check-1, independent of the log retention policy. */
static const char clean[] = "CLEAN";
enum {
    TOKEN = 2 * sizeof(uint64_t),
    EXIT_OFFSET = TOKEN + sizeof(clean) - 1,
    HEADER = EXIT_OFFSET + 1 + 2 * sizeof(uint32_t),
    REQUEST_CAP = TOKEN + 128 + MU_WORKSPACE_PATH_CAP + MU_PROGRAM_BYTES,
    REPLY_CAP = HEADER + 65536,
    PACKET_CAP = REQUEST_CAP > REPLY_CAP ? REQUEST_CAP : REPLY_CAP
};

static uint64_t time_left(const mu_cancel_t *cancel, uint64_t deadline, mu_execution_t *r)
{
    uint64_t now;
    if (cancel->requested && cancel->requested(cancel->context)) {
        r->cancelled = 1;
        r->error = "cancelled";
        return 0;
    }
    now = mu_posix_now_ms();
    if (now >= deadline) {
        r->timed_out = 1;
        r->error = "check_timeout";
        return 0;
    }
    return deadline - now;
}

static int wait_ready(int fd, short events, const mu_cancel_t *cancel, uint64_t deadline, mu_execution_t *r)
{
    struct pollfd p = {.fd=fd, .events=events};
    uint64_t left;
    while ((left = time_left(cancel, deadline, r)) != 0) {
        if (p.revents) return (p.revents & events) != 0;
        if (poll(&p, 1, left > 20 ? 20 : (int)left) < 0 && errno != EINTR) return 0;
    }
    return 0;
}

static size_t request(const mu_env_t *env, const mu_command_t *command,
    const uint64_t token[2], unsigned char *packet)
{
    struct stat st;
    int n;
    size_t i, used;
    if (fstat(env->root, &st)) return 0;
    memcpy(packet, token, TOKEN);
    n = snprintf((char *)packet + TOKEN, REQUEST_CAP - TOKEN,
        "mu-check-1%c%ju%c%ju%c%" PRIu64 "%c%s", 0, (uintmax_t)st.st_dev,
        0, (uintmax_t)st.st_ino, 0, env->process.timeout_ms, 0, command->cwd);
    if (n < 0 || (size_t)n >= REQUEST_CAP - TOKEN) return 0;
    used = TOKEN + (size_t)n + 1;
    for (i = 0; command->argv[i]; ++i) {
        size_t len = strlen(command->argv[i]) + 1;
        if (len > REQUEST_CAP - used) return 0;
        memcpy(packet + used, command->argv[i], len);
        used += len;
    }
    return used;
}

static int receive_result(mu_process_t *p, unsigned char *packet, size_t size, mu_execution_t *r)
{
    uint32_t lengths[2];
    size_t out, err;
    memcpy(lengths, packet + HEADER - sizeof(lengths), sizeof(lengths));
    out = ntohl(lengths[0]);
    err = ntohl(lengths[1]);
    if (out > size - HEADER || err != size - HEADER - out) return 0;
    if (mu_process_capture(&r->streams[0], p, 0, packet + HEADER, out) ||
        mu_process_capture(&r->streams[1], p, 1, packet + HEADER + out, err)) return 0;
    r->started = r->checked = 1;
    r->code = packet[EXIT_OFFSET];
    r->error = r->code ? "process_exit" : NULL;
    r->incomplete = 0;
    return 1;
}

int mu_check_run(mu_env_t *env, const mu_command_t *command, const mu_cancel_t *cancel, mu_execution_t *r)
{
    int fd = env->check_fd;
    mu_process_t *p = &env->process;
    uint64_t token[2], now = mu_posix_now_ms(), deadline;
    unsigned char *packet;
    size_t size;
    ssize_t n;
    if (env->check_failed || p->interactive || p->capture || now >= UINT64_MAX - p->timeout_ms ||
        !mu_nonce(token) || !mu_nonce(token + 1)) return 1;
    packet = malloc(PACKET_CAP);
    if (!packet) return 1;
    deadline = now + p->timeout_ms;
    size = request(env, command, token, packet);
    r->error = "check_unconfirmed";
    /* One send only. A failed exchange poisons this owner, even if a valid
     * response arrives later. It never switches to a local shell. */
    if (!size || !wait_ready(fd, POLLOUT, cancel, deadline, r)) goto done;
    r->setup = r->incomplete = 1;
    if (send(fd, packet, size, MSG_NOSIGNAL | MSG_DONTWAIT) != (ssize_t)size ||
        !wait_ready(fd, POLLIN, cancel, deadline, r)) goto done;
    n = recv(fd, packet, REPLY_CAP, MSG_TRUNC | MSG_DONTWAIT);
    if (n < HEADER || (size_t)n > REPLY_CAP || memcmp(packet, token, TOKEN) ||
        memcmp(packet + TOKEN, clean, sizeof(clean) - 1)) goto done;
    if (!time_left(cancel, deadline, r) || !receive_result(p, packet, (size_t)n, r)) goto done;
    if (p->job) {
        mu_job_launched(p->job, deadline);
        mu_job_result(p->job, r, 0);
    }
done:
    free(packet);
    if (!r->checked) env->check_failed = 1;
    return 0;
}
#else
int mu_check_prepare(int fd) { (void)fd; return 0; }
int mu_check_run(mu_env_t *env, const mu_command_t *command, const mu_cancel_t *cancel, mu_execution_t *r)
{
    (void)env; (void)command; (void)cancel; (void)r;
    return 1;
}
#endif
