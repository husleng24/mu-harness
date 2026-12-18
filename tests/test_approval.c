#define _GNU_SOURCE
#include "approval.h"
#include "shared/posix_output.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static int vote_fd = -1, voted, fail_restore, fail_foreground;
pid_t __real_tcgetpgrp(int fd);
pid_t __wrap_tcgetpgrp(int fd)
{
    if (fail_foreground) { errno = EIO; return -1; }
    return __real_tcgetpgrp(fd);
}
ssize_t __real_read(int fd, void *data, size_t size);
int __real_fcntl(int fd, int command, ...);
ssize_t __wrap_read(int fd, void *data, size_t size)
{
    ssize_t n = __real_read(fd, data, size);
    if (fd == vote_fd && n > 0 && memchr(data, '\n', (size_t)n) != NULL) voted = 1;
    return n;
}
int __wrap_fcntl(int fd, int command, ...)
{
    va_list args; int value;
    if (command == F_GETFL) return __real_fcntl(fd, command);
    CHECK(command == F_SETFL);
    va_start(args, command); value = va_arg(args, int); va_end(args);
    if (fail_restore && voted && fd == vote_fd && !(value & O_NONBLOCK)) { errno = EIO; return -1; }
    return __real_fcntl(fd, command, value);
}
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static mu_host_authorization_t authorize(mu_approval_t *policy, mu_action_t action)
{
    mu_request_t request = {0};
    request.kind = MU_ACTION_REQUEST;
    request.id = 2;
    request.data.action.model_request_id = 1;
    request.data.action.action = action;
    return mu_cli_authorize(policy, &request);
}
static void terminal_case(const char *reply, int stale, int failure, mu_host_authorization_t expected)
{
    int master, go[2], ready[2], status;
    char slave[128], ch, transcript[8192] = {0};
    size_t used = 0;
    pid_t pid;
    uint64_t deadline;
    master = posix_openpt(O_RDWR | O_NOCTTY);
    CHECK(master >= 0 && grantpt(master) == 0 && unlockpt(master) == 0);
    CHECK(ptsname(master) != NULL && strlen(ptsname(master)) < sizeof(slave)); strcpy(slave, ptsname(master));
    CHECK(pipe(go) == 0 && pipe(ready) == 0 && (pid = fork()) >= 0);
    if (pid == 0) {
        mu_approval_t policy = {0};
        mu_action_t action = {1, bytes("write_file"), bytes("{\"path\":\"target\",\"content\":\"\xe2\x80\xae\\u001b\",\"overwrite\":true}")};
        int fd, original;
        CHECK(close(master) == 0 && close(go[1]) == 0 && close(ready[0]) == 0);
        CHECK(setsid() >= 0 && (fd = open(slave, O_RDWR)) >= 0);
        policy.input = fdopen(fd, "r"); policy.output = fdopen(dup(fd), "w");
        CHECK(policy.input != NULL && policy.output != NULL);
        policy.scope.write = 1; policy.timeout_ms = 300;
        original = fcntl(fd, F_GETFL); CHECK(original >= 0);
        CHECK(write(ready[1], "r", 1) == 1 && close(ready[1]) == 0 && read(go[0], &ch, 1) == 1 && close(go[0]) == 0);
        vote_fd = fd; fail_restore = failure == 1; fail_foreground = failure == 2;
        CHECK(authorize(&policy, action) == expected);
        if (fail_restore) CHECK(voted);
        if (!failure) CHECK(fcntl(fd, F_GETFL) == original);
        CHECK(fclose(policy.input) == 0 && fclose(policy.output) == 0);
        _exit(0);
    }
    CHECK(close(go[0]) == 0 && close(ready[1]) == 0 && read(ready[0], &ch, 1) == 1 && close(ready[0]) == 0);
    if (stale) CHECK(write(master, "yes\n", 4) == 4);
    CHECK(write(go[1], "g", 1) == 1 && close(go[1]) == 0);
    if (failure == 2) {
        CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
        CHECK(close(master) == 0); return;
    }
    deadline = mu_posix_now_ms() + 2000;
    while (strstr(transcript, "anything else denies: ") == NULL) {
        struct pollfd watch = {master, POLLIN, 0}; ssize_t n;
        CHECK(mu_posix_now_ms() < deadline && poll(&watch, 1, 100) >= 0);
        if (!watch.revents) continue;
        n = read(master, transcript + used, sizeof(transcript) - used - 1);
        CHECK(n > 0); used += (size_t)n; transcript[used] = 0;
        CHECK(used < sizeof(transcript) - 1);
    }
    CHECK(strstr(transcript, "overwrite") != NULL && memchr(transcript, 27, used) == NULL && memchr(transcript, 0xe2, used) == NULL);
    CHECK(strstr(transcript, "request=2 model=1 action=1"));
    CHECK(strstr(transcript, "\\u202e") != NULL || strstr(transcript, "\\u202E") != NULL);
    if (reply != NULL) CHECK(write(master, reply, strlen(reply)) == (ssize_t)strlen(reply));
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    CHECK(close(master) == 0);
}
int main(void)
{
    mu_approval_t policy = {0};
    mu_action_t action = {1, bytes("write_file"), bytes("{\"path\":\"f\",\"content\":\"x\",\"overwrite\":false}")};
    volatile sig_atomic_t cancel = 0;
    CHECK(signal(SIGPIPE, SIG_IGN) != SIG_ERR);
    policy.input = tmpfile(); policy.output = tmpfile(); policy.timeout_ms = 100;
    policy.scope.write = 1; policy.scope.exec = 1; policy.cancel = &cancel;
    CHECK(policy.input != NULL && policy.output != NULL);
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY);
    action.name = bytes("run_process"); action.arguments = bytes("{\"argv\":[\"true\"],\"cwd\":\".\"}");
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY);
    policy.timeout_ms = 0; CHECK(authorize(&policy, action) == MU_HOST_AUTH_ERROR);
    policy.timeout_ms = 100;
    action.name = bytes("read_file"); action.arguments = bytes("{\"path\":\"f\",\"offset\":0,\"length\":1}");
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_ALLOW);
    cancel = 1; CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY); cancel = 0;
    action.name = bytes("find_paths");
    action.arguments = bytes("{\"directory\":\".\",\"pattern\":\"*\"}");
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY);
    policy.scope.search = 1;
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_ALLOW);
    action.name = bytes("search_text");
    action.arguments = bytes("{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"target\"}");
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_ALLOW);
    policy.scope.search = 0;
    CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY);
    action.name = bytes("unknown"); CHECK(authorize(&policy, action) == MU_HOST_AUTH_DENY);
    CHECK(ftell(policy.output) == 0);
    CHECK(fclose(policy.input) == 0 && fclose(policy.output) == 0);
    terminal_case("yes\n", 0, 0, MU_HOST_AUTH_ALLOW);
    terminal_case("no\n", 0, 0, MU_HOST_AUTH_DENY);
    terminal_case("yes-extra\n", 0, 0, MU_HOST_AUTH_DENY);
    terminal_case(NULL, 0, 0, MU_HOST_AUTH_DENY);
    terminal_case(NULL, 1, 0, MU_HOST_AUTH_DENY);
    terminal_case("yes\n", 0, 1, MU_HOST_AUTH_ERROR);
    terminal_case(NULL, 0, 2, MU_HOST_AUTH_ERROR);
    puts("approval: noninteractive refusal, fresh exact consent, safe display, timeout and restoration failure passed");
    return 0;
}
