#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "internal.h"
#include "execution/layout.h"
#include "evidence/collector.h"
#include "platform/clock.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#ifdef __APPLE__
#include <spawn.h>
#include <sys/sysctl.h>
#include <util.h>
#else
#include <sys/syscall.h>
#endif
#include <sys/wait.h>
#include <unistd.h>

#define TERM_GRACE_MS 200u
#define CLEANUP_MS 1000u
#define POLL_MS 20

static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
static int release(int *fd)
{
    /* A pipe may reach EOF well before the launch result or final status.
     * Preserve close failures through the common cleanup pass. */
    if (*fd >= 0) *fd = close(*fd) == 0 ? -1 : MU_FD_CLOSE_FAILED;
    return *fd == MU_FD_CLOSE_FAILED;
}
static int above_standard(int fd)
{
    int copy;
    if (fd < 0 || fd >= 3) return fd;
    copy = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (close(fd) != 0) { if (copy >= 0) (void)close(copy); return MU_FD_CLOSE_FAILED; }
    return copy;
}
static int make_pipe(int pair[2])
{
#ifdef __APPLE__
    if (pipe(pair) != 0 || fcntl(pair[0], F_SETFD, FD_CLOEXEC) != 0 ||
        fcntl(pair[1], F_SETFD, FD_CLOEXEC) != 0) return 0;
#else
    if (pipe2(pair, O_CLOEXEC) != 0) return 0;
#endif
    pair[0] = above_standard(pair[0]);
    pair[1] = above_standard(pair[1]);
    return pair[0] >= 0 && pair[1] >= 0 && fcntl(pair[0], F_SETFL, O_NONBLOCK) == 0;
}
/* All endpoints are owned by the common cleanup path, even on partial
 * setup. Keep the child's stdin blocking and the collector nonblocking. */
static int streams(const mu_process_t *p, int *input, int *writer, int output[2], int errors[2])
{
    if (p->pty) {
        struct winsize size = {24, 80, 0, 0};
#ifdef __APPLE__
        if (openpty(&output[0], &output[1], NULL, NULL, &size)) return 0;
        output[0] = above_standard(output[0]); output[1] = above_standard(output[1]);
        if (output[0] < 0 || output[1] < 0 || fcntl(output[0], F_SETFD, FD_CLOEXEC) ||
            fcntl(output[1], F_SETFD, FD_CLOEXEC)) return 0;
#else
        output[0] = above_standard(posix_openpt(O_RDWR | O_NOCTTY | O_CLOEXEC));
        if (output[0] < 0 || grantpt(output[0]) || unlockpt(output[0])) return 0;
        output[1] = above_standard(ioctl(output[0], TIOCGPTPEER, O_RDWR | O_NOCTTY | O_CLOEXEC));
        if (output[1] < 0 || ioctl(output[1], TIOCSWINSZ, &size)) return 0;
#endif
        *input = fcntl(output[1], F_DUPFD_CLOEXEC, 3);
        *writer = fcntl(output[0], F_DUPFD_CLOEXEC, 3);
        errors[1] = fcntl(output[1], F_DUPFD_CLOEXEC, 3);
        return *input >= 0 && *writer >= 0 && errors[1] >= 0 && !fcntl(output[0], F_SETFL, O_NONBLOCK);
    }
    if (p->interactive) {
        int pair[2] = {-1, -1};
        int ok = make_pipe(pair);
        *input = pair[0]; *writer = pair[1];
        if (!ok || fcntl(*input, F_SETFL, 0) || fcntl(*writer, F_SETFL, O_NONBLOCK)) return 0;
#ifdef __APPLE__
        /* Darwin can deliver a broken pipe signal to a different thread.
         * Keep EPIPE on this writer without changing the embedder's policy. */
        if (fcntl(*writer, F_SETNOSIGPIPE, 1)) return 0;
#endif
    } else *input = above_standard(open("/dev/null", O_RDONLY | O_CLOEXEC));
    return *input >= 0 && make_pipe(output) && make_pipe(errors);
}
#ifdef __APPLE__
/* Darwin may return EPERM when only exiting members remain. After KILL,
 * confirm that the group contains exactly our unreaped zombie. An exiting
 * descendant can briefly make the one-member query fail with ENOMEM. Wait
 * only within the existing cleanup budget, keeping the group ID pinned. */
static int only_zombie(pid_t pid, uint64_t deadline)
{
    int query[] = {CTL_KERN, KERN_PROC, KERN_PROC_PGRP, pid};
    struct kinfo_proc leader;
    for (;;) {
        size_t size = sizeof(leader);
        if (sysctl(query, 4, &leader, &size, NULL, 0) == 0)
            return size == sizeof(leader) && leader.kp_proc.p_pid == pid && leader.kp_proc.p_stat == SZOMB;
        if (errno != ENOMEM || mu_posix_now_ms() >= deadline) return 0;
        (void)poll(NULL, 0, 10);
    }
}
#endif
typedef enum { GROUP_SIGNALLED, GROUP_UNCONFIRMED, GROUP_FAILED } group_result_t;
static group_result_t terminate_group(pid_t pid, int signal_number)
{
    group_result_t result = GROUP_SIGNALLED;
    /* The leader remains unreaped while its numeric group ID is used. Also
     * signal the owned leader in case cancellation precedes child setpgid. */
    if (kill(-pid, signal_number) != 0 && errno != ESRCH) {
#ifdef __APPLE__
        result = errno == EPERM ? GROUP_UNCONFIRMED : GROUP_FAILED;
#else
        result = GROUP_FAILED;
#endif
    }
    if (kill(pid, signal_number) != 0 && errno != ESRCH) result = GROUP_FAILED;
    return result;
}
static int reap_until(mu_process_t *process, uint64_t deadline, int *status)
{
    int value;
    pid_t found;
    group_result_t group;
    if (process->pid < 0) return 0;
    group = terminate_group(process->pid, SIGKILL);
#ifdef __APPLE__
    if (group == GROUP_UNCONFIRMED && only_zombie(process->pid, deadline)) group = GROUP_SIGNALLED;
#endif
    if (group != GROUP_SIGNALLED) return 1;
    for (;;) {
        found = waitpid(process->pid, &value, WNOHANG);
        if (found == process->pid) {
            process->pid = -1;
            if (status != NULL) *status = value;
            return 0;
        }
        if (found < 0 && errno != EINTR) {
            /* An external reaper violated ownership. Never signal a possibly
             * reused PID during a later cleanup attempt. */
            if (errno == ECHILD) process->pid = -1;
            return 1;
        }
        if (mu_posix_now_ms() >= deadline) return 1;
        (void)poll(NULL, 0, 10);
    }
}
int mu_process_close(mu_process_t *process)
{
    uint64_t now;
    if (process->pid < 0) return 0;
    now = mu_posix_now_ms();
    return reap_until(process, now < UINT64_MAX - CLEANUP_MS ? now + CLEANUP_MS : 0, NULL);
}

#ifdef __APPLE__
/* Spawn with an explicit descriptor allowlist. A parent may have inherited
 * descriptors above its current soft limit, so walking to that limit leaks.
 * The working directory is the descriptor already checked by the caller. */
static int spawn_child(pid_t *pid, const mu_command_t *command, int directory, int input, int output,
                       int error, const char *first, const char *second)
{
    posix_spawnattr_t attributes;
    posix_spawn_file_actions_t actions;
    char *envp[] = {"PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL};
    sigset_t mask, defaults;
    pid_t child_pid;
    int rc, closed;
    if (sigemptyset(&mask) || sigemptyset(&defaults) || sigaddset(&defaults, SIGINT) ||
        sigaddset(&defaults, SIGTERM) || sigaddset(&defaults, SIGPIPE)) return errno;
    rc = posix_spawnattr_init(&attributes);
    if (rc) return rc;
    rc = posix_spawn_file_actions_init(&actions);
    if (rc) { (void)posix_spawnattr_destroy(&attributes); return rc; }
    rc = posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETPGROUP |
                                  POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK);
    if (!rc) rc = posix_spawnattr_setpgroup(&attributes, 0);
    if (!rc) rc = posix_spawnattr_setsigmask(&attributes, &mask);
    if (!rc) rc = posix_spawnattr_setsigdefault(&attributes, &defaults);
#if __MAC_OS_X_VERSION_MIN_REQUIRED >= 260000
    if (!rc) rc = posix_spawn_file_actions_addfchdir(&actions, directory);
#else
    if (!rc) rc = posix_spawn_file_actions_addfchdir_np(&actions, directory);
#endif
    if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, input, 0);
    if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, output, 1);
    if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, error, 2);
    if (!rc) {
        rc = posix_spawn(&child_pid, first, &actions, &attributes, command->argv, envp);
        if (second && (rc == ENOENT || rc == ENOTDIR))
            rc = posix_spawn(&child_pid, second, &actions, &attributes, command->argv, envp);
        if (!rc) *pid = child_pid;
    }
    closed = posix_spawn_file_actions_destroy(&actions);
    if (!rc) rc = closed;
    closed = posix_spawnattr_destroy(&attributes);
    return rc ? rc : closed;
}
#else
/* Only async-signal-safe Linux operations occur between fork and exec.
 * Argument storage and paths are prepared first: no allocation, stdio or
 * inherited-environment lookup is needed in the child. */
static void child(const mu_runtime_t *runtime, const mu_command_t *command, int directory, int input, int output,
                  int error, int report, const char *first, const char *second, int pty)
{
    char *envp[] = { "PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL };
    struct sigaction action = {0};
    sigset_t mask;
    int saved;
    ssize_t reported;
    if (runtime && mu_runtime_join(runtime)) goto failed;
    if (pty ? (setsid() < 0 || ioctl(input, TIOCSCTTY, 0)) : setpgid(0, 0) != 0) goto failed;
    if (fchdir(directory) != 0 || dup2(input, 0) < 0 ||
        dup2(output, 1) < 0 || dup2(error, 2) < 0) goto failed;
    if (report != 3) { if (dup2(report, 3) < 0) goto failed; report = 3; }
    if (fcntl(report, F_SETFD, FD_CLOEXEC) != 0) goto failed;
    /* A soft fd limit cannot prove there are no older, higher descriptors.
     * Require close_range rather than leaking them through a partial fallback. */
#ifdef SYS_close_range
    if (command->evidence && dup2(command->evidence, 4) < 0) goto failed;
    if (syscall(SYS_close_range, command->evidence ? 5u : 4u, ~0u, 0u) != 0) goto failed;
#else
    errno = ENOSYS; goto failed;
#endif
    action.sa_handler = SIG_DFL;
    action.sa_flags = 0;
    if (sigemptyset(&action.sa_mask) != 0 || sigemptyset(&mask) != 0 ||
        sigaction(SIGINT, &action, NULL) != 0 || sigaction(SIGTERM, &action, NULL) != 0 ||
        sigaction(SIGPIPE, &action, NULL) != 0 || sigprocmask(SIG_SETMASK, &mask, NULL) != 0) goto failed;
    execve(first, command->argv, envp);
    if (second != NULL && (errno == ENOENT || errno == ENOTDIR)) execve(second, command->argv, envp);
failed:
    saved = errno;
    do { reported = write(report, &saved, sizeof(saved)); } while (reported < 0 && errno == EINTR);
    _exit(reported == (ssize_t)sizeof(saved) ? 127 : 126);
}
#endif
static int drain(int *fd, mu_stream_t *capture, mu_process_t *process, int stream)
{
    unsigned char buffer[4096];
    ssize_t count = read(*fd, buffer, sizeof(buffer));
    if (count < 0 && errno == EIO && process->pty) count = 0;
    if (count < 0) return errno == EINTR || errno == EAGAIN ? 0 : 1;
    if (count == 0) return release(fd);
    return mu_process_capture(capture, process, stream, buffer, (size_t)count);
}
int mu_process_capture(mu_stream_t *capture, mu_process_t *process, int stream,
    const unsigned char *buffer, size_t count)
{
    size_t keep, extra, tail = (size_t)CAPTURE_BYTES - HEAD_BYTES;
    if (process->job) mu_job_append(process->job, stream, buffer, count);
    if (!stream && process->capture) {
        mu_capture_t *sink = process->capture;
        if ((size_t)count > sink->capacity - sink->size) sink->overflow = 1;
        if (!sink->overflow) {
            memcpy(sink->data + sink->size, buffer, (size_t)count);
            sink->size += (size_t)count;
        }
    }
    keep = (size_t)CAPTURE_BYTES - capture->size;
    if (keep > (size_t)count) keep = (size_t)count;
    memcpy(capture->bytes + capture->size, buffer, keep);
    capture->size += keep;
    extra = (size_t)count - keep;
    if (!extra) return 0;
    if (UINT64_MAX - capture->omitted < extra) return 1;
    capture->omitted += extra;
    /* Until the first overflow the entire stream fits. Afterwards only the
     * suffix moves, and each extra byte displaces exactly one previous byte. */
    if (tail) {
        unsigned char *suffix = capture->bytes + HEAD_BYTES;
        if (extra >= tail) memcpy(suffix, buffer + (size_t)count - tail, tail);
        else {
            memmove(suffix, suffix + extra, tail - extra);
            memcpy(suffix + tail - extra, buffer + keep, extra);
        }
    }
    return 0;
}
int mu_process_run(mu_env_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                   mu_execution_t *result)
{
    mu_process_t *process = &env->process;
    int stdout_pipe[2] = {-1, -1}, stderr_pipe[2] = {-1, -1}, report_pipe[2] = {-1, -1};
    int directory = -1, input = -1, writer = -1, started = 0, timed_out = 0, cancelled = 0, incomplete = 0;
    int status = -1, launch_errno = 0, stopping = 0, killed = 0, cleanup_failed = 0;
    int eof_wait_ms = 1;
    unsigned char launch_bytes[sizeof(int)];
    size_t launch_size = 0;
    char first[1040], second[1040];
    const char *program, *fallback = NULL, *error = "cancelled";
    uint64_t now, deadline = 0, stop_at = 0, cleanup_deadline = 0;
    struct sigaction disposition;
    if (process->pid >= 0) return 1;
    if (env->check_fd) return mu_check_run(env, command, cancel, result);
    if (stopped(cancel)) { cancelled = 1; goto done; }
    /* A restricted owner must never reach the common launcher with a raw
     * script or an unrestricted internal/background command. */
    if (env->stage) {
        error = "isolated_launch_unavailable";
        if (process->interactive || process->capture || strcmp(command->cwd, ".") ||
            mu_stage_command(env->stage, command->argv, sizeof(command->argv)/sizeof(*command->argv))) goto done;
    }
    if (env->runtime) {
        error = "repository_launch_unavailable";
        if (process->interactive || process->capture || strcmp(command->cwd, ".")) goto done;
        error = mu_runtime_prepare(env->runtime, command);
        if (error) goto done;
    }
    error = "clock";
    now = mu_posix_now_ms();
    if (now > UINT64_MAX - process->timeout_ms - TERM_GRACE_MS - CLEANUP_MS) goto done;
    deadline = now + process->timeout_ms;
    if (env->work_deadline_ms && *env->work_deadline_ms < deadline)
        deadline = *env->work_deadline_ms;
    result->setup = 1;
    error = "process_setup";
    if (sigaction(SIGCHLD, NULL, &disposition) != 0 || disposition.sa_handler == SIG_IGN ||
        (disposition.sa_flags & SA_NOCLDWAIT) != 0) goto done;
    directory = mu_workspace_directory(env, command->cwd);
    if (directory < 0) {
        /* Report a path problem only when lookup established one. Resource
         * exhaustion can also fail lookup, and release owns close errors. */
        if (errno == ENOENT || errno == ENOTDIR || errno == ELOOP || errno == ENAMETOOLONG ||
            errno == EACCES || errno == EPERM) error = "cwd_unavailable";
        goto done;
    }
    directory = above_standard(directory);
    if (directory < 0 || !streams(process, &input, &writer, stdout_pipe, stderr_pipe)) goto done;
#ifndef __APPLE__
    if (!make_pipe(report_pipe)) goto done;
#endif
    program = command->argv[0];
    if (strchr(program, '/') == NULL) {
        int a = snprintf(first, sizeof(first), "/usr/bin/%s", program);
        int b = snprintf(second, sizeof(second), "/bin/%s", program);
        if (a < 0 || b < 0 || (size_t)a >= sizeof(first) || (size_t)b >= sizeof(second)) goto done;
        program = first; fallback = second;
    }
    error = "cancelled";
    if (stopped(cancel)) { cancelled = 1; goto done; }
    now = mu_posix_now_ms();
    if (now == UINT64_MAX) { error = "clock"; goto done; }
    if (now >= deadline) { error = "timeout_before_fork"; timed_out = 1; goto done; }
#ifdef __APPLE__
    /* posix_spawn reports launch failure synchronously without a child.
     * A cleanup failure after launch still requires the normal reap path. */
    launch_errno = spawn_child(&process->pid, command, directory, input, stdout_pipe[1], stderr_pipe[1], program, fallback);
    if (process->pid < 0) { error = "launch"; goto done; }
    error = launch_errno ? "spawn_cleanup" : NULL;
    launch_errno = 0;
#else
    error = "fork";
    process->pid = fork();
    if (process->pid < 0) { launch_errno = errno; goto done; }
    if (process->pid == 0) child(env->runtime, command, directory, input, stdout_pipe[1], stderr_pipe[1], report_pipe[1], program, fallback, process->pty);
    error = NULL;
#endif
    started = 1;
    if (process->interactive && release(&input) != 0) error = "input_close";
    if (release(&stdout_pipe[1]) != 0) error = "descriptor_close";
    if (release(&stderr_pipe[1]) != 0) error = "descriptor_close";
    if (release(&report_pipe[1]) != 0) error = "descriptor_close";
#ifdef __APPLE__
    if (process->job && !error) mu_job_launched(process->job, deadline);
#endif
    for (;;) {
        struct pollfd watch[3];
        siginfo_t information;
        int ended, queried, wait_ms = POLL_MS;
        memset(&information, 0, sizeof(information));
        queried = waitid(P_PID, (id_t)process->pid, &information, WEXITED | WNOHANG | WNOWAIT);
        if (queried < 0 && errno != EINTR) {
            error = "wait";
            if (errno == ECHILD) process->pid = -1;
            break;
        }
        ended = information.si_pid != 0;
        now = mu_posix_now_ms();
        if (now > UINT64_MAX - TERM_GRACE_MS - CLEANUP_MS) { error = "clock"; break; }
        if (stopped(cancel)) cancelled = 1;
        if (!stopping && now >= deadline) timed_out = 1;
        if (!stopping && (ended || timed_out || cancelled || error != NULL)) {
            stopping = 1; stop_at = now;
            cleanup_deadline = now + TERM_GRACE_MS + CLEANUP_MS;
            if (terminate_group(process->pid, SIGTERM) == GROUP_FAILED) error = "signal";
        }
        if (stopping && !killed && now - stop_at >= TERM_GRACE_MS) {
            if (terminate_group(process->pid, SIGKILL) == GROUP_FAILED) error = "signal";
            killed = 1;
        }
        if (stdout_pipe[0] < 0 && stderr_pipe[0] < 0 && report_pipe[0] < 0) {
            if (ended) break;
            /* EOF can precede waitable exit by a few instructions. Recheck
             * once after the shortest positive poll, then resume the normal
             * cadence for programs that close their streams and keep running. */
            wait_ms = eof_wait_ms;
            eof_wait_ms = POLL_MS;
        }
        if (stopping && now >= cleanup_deadline) { incomplete = 1; break; }
        if (!stopping && writer >= 0 && mu_job_flush(process->job, &writer)) { error = "stdin_write"; break; }
        watch[0] = (struct pollfd){stdout_pipe[0], POLLIN, 0};
        watch[1] = (struct pollfd){stderr_pipe[0], POLLIN, 0};
        watch[2] = (struct pollfd){report_pipe[0], POLLIN, 0};
        if (!stopping && env->work_deadline_ms && deadline - now < (uint64_t)wait_ms)
            wait_ms = (int)(deadline - now);
        if (poll(watch, 3, wait_ms) < 0 && errno != EINTR) { error = "poll"; break; }
        /* At most one bounded read per stream per iteration: a flooding writer
         * cannot starve the other stream or cancellation/deadline checks. */
        if (watch[0].revents && drain(&stdout_pipe[0], &result->streams[0], process, 0)) { error = "stdout_read"; incomplete = 1; break; }
        if (watch[1].revents && drain(&stderr_pipe[0], &result->streams[1], process, 1)) { error = "stderr_read"; incomplete = 1; break; }
        if (watch[2].revents) {
            ssize_t count = read(report_pipe[0], launch_bytes + launch_size, sizeof(launch_bytes) - launch_size);
            if (count > 0) {
                launch_size += (size_t)count;
                if (launch_size == sizeof(launch_bytes)) {
                    memcpy(&launch_errno, launch_bytes, sizeof(launch_errno));
                    if (release(&report_pipe[0]) != 0) error = "report_close";
                }
            } else if (count == 0) {
                if (launch_size != 0) error = "partial_launch_report";
                if (release(&report_pipe[0]) != 0) error = "report_close";
                if (process->job && !error && !launch_size) mu_job_launched(process->job, deadline);
            } else if (errno != EINTR && errno != EAGAIN) { error = "launch_report"; break; }
        }
    }
    if (stdout_pipe[0] >= 0 || stderr_pipe[0] >= 0) incomplete = 1;
    now = mu_posix_now_ms();
    if (!stopping) cleanup_deadline = now < UINT64_MAX - CLEANUP_MS ? now + CLEANUP_MS : 0;
    cleanup_failed = reap_until(process, cleanup_deadline, &status);
    if (launch_errno != 0) error = "launch";
    else if (cancelled) error = "cancelled";
    else if (timed_out && !error) error = "timeout";
    else if (incomplete && error == NULL) error = "incomplete_output";
    else if (status >= 0 && (!WIFEXITED(status) || WEXITSTATUS(status) != 0) && error == NULL) error = "process_exit";
done:
    if (release(&directory) != 0) error = "directory_close";
    if (release(&input) != 0) error = "input_close";
    if (release(&writer) != 0) error = "stdin_close";
    if (release(&stdout_pipe[0]) != 0) error = "stdout_close";
    if (release(&stdout_pipe[1]) != 0) error = "stdout_close";
    if (release(&stderr_pipe[0]) != 0) error = "stderr_close";
    if (release(&stderr_pipe[1]) != 0) error = "stderr_close";
    if (release(&report_pipe[0]) != 0) error = "report_close";
    if (release(&report_pipe[1]) != 0) error = "report_close";
    /* A descendant can leave its original process group. The dedicated
     * cgroup, not waitpid on the launcher, settles repository authority. */
    if (env->runtime && mu_runtime_settle(env)) {
        error = "repository_cleanup";
        cleanup_failed = 1;
    }
    result->started = started;
    result->code = status >= 0 && WIFEXITED(status) ? WEXITSTATUS(status) : -1;
    result->signal = status >= 0 && WIFSIGNALED(status) ? WTERMSIG(status) : 0;
    result->launch_errno = launch_errno;
    result->cancelled = cancelled;
    result->timed_out = timed_out;
    result->incomplete = incomplete;
    result->error = error;
    if (process->job) mu_job_result(process->job, result, cleanup_failed);
    return cleanup_failed;
}
