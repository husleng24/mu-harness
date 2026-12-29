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
int mu_check_connected(int fd)
{
    int type, flags;
    struct sockaddr_storage peer;
    socklen_t n = sizeof(type), size = sizeof(peer);
    return fd >= 3 && !getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &n) &&
        type == SOCK_SEQPACKET && !getpeername(fd, (struct sockaddr *)&peer, &size) &&
        peer.ss_family == AF_UNIX && (flags = fcntl(fd, F_GETFD)) >= 0 &&
        !fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

enum { TOKEN = 16, HEADER = TOKEN + 5 + 1 + 4 + 4, CAP = MU_PROGRAM_BYTES + MU_WORKSPACE_PATH_CAP + 128 };

static int ready(int fd, short events, const mu_cancel_t *cancel, uint64_t deadline, mu_execution_t *r)
{
    struct pollfd p = {.fd=fd, .events=events};
    for (;;) {
        uint64_t now = mu_posix_now_ms();
        int rc;
        if (cancel->requested && cancel->requested(cancel->context)) {
            r->cancelled = 1;
            r->error = "cancelled";
            return 0;
        }
        if (now >= deadline) {
            r->timed_out = 1;
            r->error = "check_timeout";
            return 0;
        }
        if (!events || (p.revents & events)) return 1;
        if (p.revents) return 0;
        rc = poll(&p, 1, deadline - now > 20 ? 20 : (int)(deadline - now));
        if (rc < 0 && errno != EINTR) return 0;
    }
}

static size_t request(const mu_env_t *env, const mu_command_t *command,
    const uint64_t token[2], unsigned char *packet)
{
    struct stat st;
    int n;
    size_t i, used;
    if (fstat(env->root, &st)) return 0;
    memcpy(packet, token, TOKEN);
    n = snprintf((char *)packet + TOKEN, CAP - TOKEN,
        "mu-check-1%c%ju%c%ju%c%" PRIu64 "%c%s", 0, (uintmax_t)st.st_dev,
        0, (uintmax_t)st.st_ino, 0, env->process.timeout_ms, 0, command->cwd);
    if (n < 0 || (size_t)n >= CAP - TOKEN) return 0;
    used = TOKEN + (size_t)n + 1;
    for (i = 0; command->argv[i]; ++i) {
        size_t len = strlen(command->argv[i]) + 1;
        if (len > CAP - used) return 0;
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
    r->code = packet[TOKEN + 5];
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
        !mu_nonce(token) || !mu_nonce(token + 1) || !(packet = malloc(CAP))) return 1;
    deadline = now + p->timeout_ms;
    size = request(env, command, token, packet);
    r->error = "check_unconfirmed";
    /* One send only. A failed exchange poisons this owner, even if a valid
     * response arrives later. It never switches to a local shell. */
    if (!size || !ready(fd, POLLOUT, cancel, deadline, r)) goto done;
    r->setup = r->incomplete = 1;
    if (send(fd, packet, size, MSG_NOSIGNAL | MSG_DONTWAIT) != (ssize_t)size ||
        !ready(fd, POLLIN, cancel, deadline, r)) goto done;
    n = recv(fd, packet, HEADER + MU_JOB_LOG, MSG_TRUNC | MSG_DONTWAIT);
    if (n < HEADER || (size_t)n > HEADER + MU_JOB_LOG || memcmp(packet, token, TOKEN) ||
        memcmp(packet + TOKEN, "CLEAN", 5) || !ready(fd, 0, cancel, deadline, r)) goto done;
    if (receive_result(p, packet, (size_t)n, r) && p->job) {
        mu_job_launched(p->job, deadline);
        mu_job_result(p->job, r, 0);
    }
done:
    free(packet);
    if (!r->checked) env->check_failed = 1;
    return 0;
}
#else
int mu_check_connected(int fd) { (void)fd; return 0; }
int mu_check_run(mu_env_t *env, const mu_command_t *command, const mu_cancel_t *cancel, mu_execution_t *r)
{
    (void)env; (void)command; (void)cancel; (void)r;
    return 1;
}
#endif
