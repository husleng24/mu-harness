#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "local_internal.h"
#include "jobs_internal.h"
#include "shell.h"
#include "shared/json.h"
#include "shared/posix_output.h"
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

#define RESULT_POOL 131072u
#define TERM_GRACE_MS 200u
#define CLEANUP_MS 1000u
#define POLL_MS 20

/* The offline comparison fixes capacity and varies only the retained range.
 * The ordinary build keeps the original prefix and string-valued streams. */
#ifdef MU_EXPERIMENT_HEAD_BYTES
#if MU_EXPERIMENT_HEAD_BYTES != 0 && MU_EXPERIMENT_HEAD_BYTES != 1024 && MU_EXPERIMENT_HEAD_BYTES != 2048
#error "Use one of the three fixed 2048-byte capture layouts"
#endif
enum { HEAD_BYTES = MU_EXPERIMENT_HEAD_BYTES, CAPTURE_BYTES = MU_PROCESS_CAPTURE_CAP, SEGMENTED = 1 };
#else
enum { HEAD_BYTES = MU_PROCESS_CAPTURE_CAP, CAPTURE_BYTES = HEAD_BYTES + MU_PROCESS_FAILURE_TAIL_CAP, SEGMENTED = 0 };
#endif

typedef struct {
    mu_json_t json;
    char *argv[65];
    const char *cwd;
} command_t;
typedef struct {
    unsigned char bytes[CAPTURE_BYTES];
    size_t size;
    uint64_t omitted;
} capture_t;

static int parse_command(const mu_action_t *action, command_t *command, int *pty)
{
    yyjson_val *root, *argv;
    size_t i, count;
    if (!mu_json_read(&command->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(command->json.doc);
    argv = yyjson_obj_get(root, "argv");
    command->cwd = mu_json_string(yyjson_obj_get(root, "cwd"));
    if (pty) {
        yyjson_val *terminal = yyjson_obj_get(root, "pty");
        if (!yyjson_is_bool(terminal)) return 0;
        *pty = yyjson_get_bool(terminal);
    }
    if (!mu_json_object(root) || yyjson_obj_size(root) != (pty ? 3u : 2u) ||
        command->cwd == NULL || strlen(command->cwd) >= 1024 ||
        (strcmp(command->cwd, ".") != 0 && !mu_local_path(command->cwd))) return 0;
    if (!pty) {
        const char *script = mu_json_string(yyjson_obj_get(root, "command"));
        /* Keep the reviewed bytes in a single argument, including newlines
         * and leading dashes. Only this foreground declaration selects Bash. */
        char *args[] = {"/bin/bash", "--noprofile", "--norc", "-o", "pipefail", "-c", "--", (char *)script, NULL};
        if (!script || !*script) return 0;
        memcpy(command->argv, args, sizeof(args));
        return 1;
    }
    if (!yyjson_is_arr(argv)) return 0;
    count = yyjson_arr_size(argv);
    if (count == 0 || count > 64) return 0;
    for (i = 0; i < count; ++i) {
        command->argv[i] = (char *)mu_json_string(yyjson_arr_get(argv, i));
        if (command->argv[i] == NULL) return 0;
    }
    command->argv[count] = NULL;
    return command->argv[0][0] != 0 && strlen(command->argv[0]) < 1024;
}
int mu_process_validate(const mu_action_t *action)
{
    command_t command = {0};
    int ok = parse_command(action, &command, NULL);
    mu_json_close(&command.json);
    return ok ? 0 : 1;
}
int mu_process_validate_start(const mu_action_t *action, int *pty)
{
    command_t command = {0};
    int ok = pty && parse_command(action, &command, pty);
    mu_json_close(&command.json);
    return ok ? 0 : 1;
}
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
static int spawn_child(pid_t *pid, const command_t *command, int directory, int input, int output,
                       int error, const char *first, const char *second)
{
    posix_spawnattr_t attributes;
    posix_spawn_file_actions_t actions;
    char *environment[] = {"PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL};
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
        rc = posix_spawn(&child_pid, first, &actions, &attributes, command->argv, environment);
        if (second && (rc == ENOENT || rc == ENOTDIR))
            rc = posix_spawn(&child_pid, second, &actions, &attributes, command->argv, environment);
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
static void child(const command_t *command, int directory, int input, int output,
                  int error, int report, const char *first, const char *second, int pty)
{
    char *environment[] = { "PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL };
    struct sigaction action = {0};
    sigset_t mask;
    int saved;
    ssize_t reported;
    if (pty ? (setsid() < 0 || ioctl(input, TIOCSCTTY, 0)) : setpgid(0, 0) != 0) goto failed;
    if (fchdir(directory) != 0 || dup2(input, 0) < 0 ||
        dup2(output, 1) < 0 || dup2(error, 2) < 0) goto failed;
    if (report != 3) { if (dup2(report, 3) < 0) goto failed; report = 3; }
    if (fcntl(report, F_SETFD, FD_CLOEXEC) != 0) goto failed;
    /* A soft fd limit cannot prove there are no older, higher descriptors.
     * Require close_range rather than leaking them through a partial fallback. */
#ifdef SYS_close_range
    if (syscall(SYS_close_range, 4u, ~0u, 0u) != 0) goto failed;
#else
    errno = ENOSYS; goto failed;
#endif
    action.sa_handler = SIG_DFL;
    action.sa_flags = 0;
    if (sigemptyset(&action.sa_mask) != 0 || sigemptyset(&mask) != 0 ||
        sigaction(SIGINT, &action, NULL) != 0 || sigaction(SIGTERM, &action, NULL) != 0 ||
        sigaction(SIGPIPE, &action, NULL) != 0 || sigprocmask(SIG_SETMASK, &mask, NULL) != 0) goto failed;
    execve(first, command->argv, environment);
    if (second != NULL && (errno == ENOENT || errno == ENOTDIR)) execve(second, command->argv, environment);
failed:
    saved = errno;
    do { reported = write(report, &saved, sizeof(saved)); } while (reported < 0 && errno == EINTR);
    _exit(reported == (ssize_t)sizeof(saved) ? 127 : 126);
}
#endif
static int drain(int *fd, capture_t *capture, mu_process_t *process, int stream)
{
    unsigned char buffer[4096];
    size_t keep, extra, tail = sizeof(capture->bytes) - HEAD_BYTES;
    ssize_t count = read(*fd, buffer, sizeof(buffer));
    if (count < 0 && errno == EIO && process->pty) count = 0;
    if (count < 0) return errno == EINTR || errno == EAGAIN ? 0 : 1;
    if (count == 0) { (void)release(fd); return 0; }
    if (process->job) mu_job_append(process->job, stream, buffer, (size_t)count);
    if (!stream && process->capture) {
        mu_capture_t *sink = process->capture;
        if ((size_t)count > sink->capacity - sink->size) sink->overflow = 1;
        if (!sink->overflow) {
            memcpy(sink->data + sink->size, buffer, (size_t)count);
            sink->size += (size_t)count;
        }
    }
    keep = sizeof(capture->bytes) - capture->size;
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
static size_t escaped(const unsigned char *bytes, size_t size, char *text)
{
    static const char hex[] = "0123456789abcdef";
    size_t i, n = 0;
    for (i = 0; i < size; ++i) {
        unsigned char ch = bytes[i];
        if (ch == '\\') { text[n++] = '\\'; text[n++] = '\\'; }
        else if ((ch >= 32 && ch < 127) || ch == '\n' || ch == '\r' || ch == '\t') text[n++] = (char)ch;
        else { text[n++] = '\\'; text[n++] = 'x'; text[n++] = hex[ch >> 4]; text[n++] = hex[ch & 15]; }
    }
    text[n] = 0;
    return n;
}
/* Text is an alternative representation, not a larger capture allowance.
 * Both streams must qualify; partial or binary output keeps byte coordinates
 * and the existing reversible escapes. JSON quoting alone handles text. */
static int complete_text(const capture_t *capture)
{
    size_t i;
    if (capture->omitted || capture->size > MU_PROCESS_CAPTURE_CAP ||
        !mu_local_text(capture->bytes, capture->size)) return 0;
    for (i = 0; i < capture->size; ++i) {
        unsigned char ch = capture->bytes[i];
        if (ch == 127 || (ch < 32 && ch != '\n' && ch != '\r' && ch != '\t')) return 0;
    }
    return 1;
}
static int reserve_stream(yyjson_mut_doc *doc, yyjson_mut_val *root, const char *key, const char *suffix, char *text)
{
    size_t i;
    yyjson_mut_val *stream;
    for (i = 0; i < CAPTURE_BYTES; ++i) memcpy(text + 4 * i, "\\x01", 4);
    text[4u * CAPTURE_BYTES] = 0;
    if (SEGMENTED) {
        stream = yyjson_mut_obj_add_obj(doc, root, key);
        if (!stream || !yyjson_mut_obj_add_strn(doc, stream, "head", text, 4u * HEAD_BYTES)) return 0;
    } else {
        if (!yyjson_mut_obj_add_strn(doc, root, key, text, 4u * HEAD_BYTES)) return 0;
        stream = yyjson_mut_obj_add_obj(doc, root, suffix);
    }
    return stream &&
        yyjson_mut_obj_add_uint(doc, stream, "omitted_bytes", UINT64_MAX) &&
        yyjson_mut_obj_add_str(doc, stream, SEGMENTED ? "tail" : "text", text + 4u * HEAD_BYTES);
}
static void publish_stream(yyjson_mut_val *root, const char *key, const char *suffix,
                           const capture_t *capture, char *text, int failure)
{
    yyjson_mut_val *stream = yyjson_mut_obj_get(root, key);
    size_t head, tail, prefix = HEAD_BYTES;
    if (SEGMENTED && !capture->omitted) {
        (void)yyjson_mut_set_strn(stream, text, escaped(capture->bytes, capture->size, text));
        return;
    }
    /* Escape separately, so a gap cannot splice two unrelated lines or
     * bisect a byte escape. Both strings share the preflighted scratch area. */
    if (prefix > capture->size) prefix = capture->size;
    head = escaped(capture->bytes, prefix, text);
    if (SEGMENTED) (void)yyjson_mut_set_strn(yyjson_mut_obj_get(stream, "head"), text, head);
    else {
        (void)yyjson_mut_set_strn(stream, text, head);
        if (!failure || capture->size <= HEAD_BYTES) {
            (void)yyjson_mut_obj_remove_key(root, suffix);
            return;
        }
        stream = yyjson_mut_obj_get(root, suffix);
    }
    tail = escaped(capture->bytes + HEAD_BYTES, capture->size - HEAD_BYTES, text + head);
    (void)yyjson_mut_set_uint(yyjson_mut_obj_get(stream, "omitted_bytes"), capture->omitted);
    (void)yyjson_mut_set_strn(yyjson_mut_obj_get(stream, SEGMENTED ? "tail" : "text"), text + head, tail);
}

/* The execution boundary has no model or request identity. An external
 * failure can still publish complete evidence; a cleanup fault cannot. */
typedef struct {
    mu_bytes_t payload;
    const char *error;
    int structured;
} report_t;
static int run(mu_process_t *process, mu_files_t *files, const command_t *command,
               const mu_cancel_t *cancel, report_t *report, int foreground_tool)
{
    capture_t stdout_capture = {{0}, 0, 0}, stderr_capture = {{0}, 0, 0};
    int stdout_pipe[2] = {-1, -1}, stderr_pipe[2] = {-1, -1}, report_pipe[2] = {-1, -1};
    int directory = -1, input = -1, writer = -1, started = 0, timed_out = 0, cancelled = 0, incomplete = 0;
    int status = -1, launch_errno = 0, stopping = 0, killed = 0, cleanup_failed = 0;
    int eof_wait_ms = 1;
    unsigned char launch_bytes[sizeof(int)];
    size_t launch_size = 0, n = 0;
    char first[1040], second[1040], stdout_text[CAPTURE_BYTES * 4u + 1u], stderr_text[CAPTURE_BYTES * 4u + 1u];
    const char *program, *fallback = NULL, *error = "cancelled";
    uint64_t now, deadline = 0, stop_at = 0, cleanup_deadline = 0;
    void *memory = NULL;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root = NULL;
    char *encoded;
    struct sigaction disposition;
    if (process->pid >= 0) return 1;
    if (stopped(cancel)) { cancelled = 1; goto done; }
    error = "clock";
    now = mu_posix_now_ms();
    if (now > UINT64_MAX - process->timeout_ms - TERM_GRACE_MS - CLEANUP_MS) goto done;
    deadline = now + process->timeout_ms;
    error = "result_allocation";
    memory = malloc(RESULT_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, RESULT_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    /* Preflight the largest escaped payload before spawning. All later fields
     * reuse these nodes and bounded stack arrays; no heap allocation follows. */
    if ((process->job && !yyjson_mut_obj_add_str(doc, root, "log_job", mu_job_handle(process->job))) ||
        !yyjson_mut_obj_add_bool(doc, root, "started", 0) ||
        !yyjson_mut_obj_add_int(doc, root, "exit_code", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "signal", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "launch_errno", -2147483647) ||
        !yyjson_mut_obj_add_bool(doc, root, "timed_out", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "cancelled", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "output_incomplete", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stdout_truncated", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stderr_truncated", 0) ||
        !yyjson_mut_obj_add_str(doc, root, "encoding", "escaped-bytes") ||
        !reserve_stream(doc, root, "stdout", "stdout_tail", stdout_text) ||
        !reserve_stream(doc, root, "stderr", "stderr_tail", stderr_text) ||
        !yyjson_mut_obj_add_str(doc, root, "error", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
    if (encoded == NULL || n >= sizeof(process->output)) goto done;
    allocator.free(allocator.ctx, encoded);
    error = "process_setup";
    if (sigaction(SIGCHLD, NULL, &disposition) != 0 || disposition.sa_handler == SIG_IGN ||
        (disposition.sa_flags & SA_NOCLDWAIT) != 0) goto done;
    directory = mu_files_directory(files, command->cwd);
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
    if (process->pid == 0) child(command, directory, input, stdout_pipe[1], stderr_pipe[1], report_pipe[1], program, fallback, process->pty);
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
        if (poll(watch, 3, wait_ms) < 0 && errno != EINTR) { error = "poll"; break; }
        /* At most one bounded read per stream per iteration: a flooding writer
         * cannot starve the other stream or cancellation/deadline checks. */
        if (watch[0].revents && drain(&stdout_pipe[0], &stdout_capture, process, 0)) { error = "stdout_read"; incomplete = 1; break; }
        if (watch[1].revents && drain(&stderr_pipe[0], &stderr_capture, process, 1)) { error = "stderr_read"; incomplete = 1; break; }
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
    else if (timed_out) error = "timeout";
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
    /* The last reserved field proves both streams and all diagnostics exist.
     * A shell transcript or an internal capture keeps its original byte scope. */
    if (root != NULL && yyjson_mut_obj_get(root, "error")) {
        int normal = started && !timed_out && !cancelled && !incomplete && !launch_errno &&
            status >= 0 && WIFEXITED(status) && (!error || !strcmp(error, "process_exit"));
        int failure = foreground_tool && normal && WEXITSTATUS(status) && error;
        int text = foreground_tool && !SEGMENTED && normal &&
            complete_text(&stdout_capture) && complete_text(&stderr_capture);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "started"), started != 0);
        if (status >= 0 && WIFEXITED(status)) (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "exit_code"), WEXITSTATUS(status));
        else (void)yyjson_mut_set_null(yyjson_mut_obj_get(root, "exit_code"));
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "signal"), status >= 0 && WIFSIGNALED(status) ? WTERMSIG(status) : 0);
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "launch_errno"), launch_errno);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "timed_out"), timed_out != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "cancelled"), cancelled != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "output_incomplete"), incomplete != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stdout_truncated"),
                                  stdout_capture.omitted || stdout_capture.size > MU_PROCESS_CAPTURE_CAP);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stderr_truncated"),
                                  stderr_capture.omitted || stderr_capture.size > MU_PROCESS_CAPTURE_CAP);
        if (text) {
            /* The escaped-byte preflight bounds this smaller encoding too.
             * Capture arrays remain live through the final JSON write. */
            (void)yyjson_mut_set_str(yyjson_mut_obj_get(root, "encoding"), "utf-8");
            (void)yyjson_mut_set_strn(yyjson_mut_obj_get(root, "stdout"),
                                    (const char *)stdout_capture.bytes, stdout_capture.size);
            (void)yyjson_mut_set_strn(yyjson_mut_obj_get(root, "stderr"),
                                    (const char *)stderr_capture.bytes, stderr_capture.size);
            (void)yyjson_mut_obj_remove_key(root, "stdout_tail");
            (void)yyjson_mut_obj_remove_key(root, "stderr_tail");
        } else {
            publish_stream(root, "stdout", "stdout_tail", &stdout_capture, stdout_text, failure);
            publish_stream(root, "stderr", "stderr_tail", &stderr_capture, stderr_text, failure);
        }
        /* Short commands already returned every captured byte. A random
         * handle would change the next model request without adding evidence. */
        if (foreground_tool && process->job && !mu_job_exceeds_prefix(process->job))
            (void)yyjson_mut_obj_remove_key(root, "log_job");
        (void)yyjson_mut_set_str(yyjson_mut_obj_get(root, "error"), error == NULL ? "none" : error);
        encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
        if (encoded == NULL || n > sizeof(process->output)) cleanup_failed = 1;
        else { memcpy(process->output, encoded, n); report->structured = 1; }
    } else {
        n = strlen(error);
        memcpy(process->output, error, n);
    }
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    if (process->job) mu_job_result(process->job, status, cancelled, timed_out, incomplete, cleanup_failed, error);
    if (cleanup_failed) return 1;
    report->error = error;
    report->payload = (mu_bytes_t){(const unsigned char *)process->output, n};
    return 0;
}

const char *mu_process_collect(mu_process_t *process, mu_files_t *files, const char *const *argv,
                               const mu_cancel_t *cancel, mu_capture_t *capture)
{
    command_t command = {.cwd="."};
    report_t report = {0};
    size_t i, remaining = MU_LOCAL_ARGUMENT_CAP;
    int rc;
    if (!argv[0] || !*argv[0] || strlen(argv[0]) >= 1024 || process->job || process->interactive)
        return "Invalid internal command";
    for (i=0; argv[i]; ++i) {
        size_t length = strlen(argv[i]);
        if (i >= 64 || length >= remaining) return "Internal command exceeds capacity";
        command.argv[i] = (char *)argv[i];
        remaining -= length+1;
    }
    capture->size = 0; capture->overflow = 0;
    process->capture = capture;
    rc = run(process, files, &command, cancel, &report, 0);
    process->capture = NULL;
    if (rc) return "Command cleanup incomplete";
    if (capture->overflow) return "Command output exceeds capacity";
    return report.error;
}

int mu_process_execute(mu_process_t *process, mu_files_t *files, const mu_request_t *request,
                       const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    command_t command = {0};
    static const unsigned char invalid[] = "invalid_arguments";
    report_t report = {{invalid, sizeof(invalid) - 1}, (const char *)invalid, 0};
    int rc = 0;
    *out = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {NULL, 0}};
    if (process->pid >= 0) return 1;
    if (parse_command(&request->data.action.action, &command, process->interactive ? &process->pty : NULL))
        rc = run(process, files, &command, cancel, &report, !process->interactive);
    mu_json_close(&command.json);
    if (rc) return 1;
    out->status = report.error ? MU_ACTION_ERROR : MU_ACTION_OK;
    out->output = report.payload;
    return 0;
}

struct mu_shell {
    mu_process_t process;
    mu_files_t *files;
};

const char *mu_shell_run(const mu_shell_config_t *config, const char *script,
    const mu_cancel_t *cancel, mu_shell_t **owner, mu_bytes_t *report)
{
    command_t command = {.cwd = ".", .argv = {"/bin/sh", "-c", "--", (char *)script, NULL}};
    size_t n = strlen(script);
    mu_shell_t *shell;
    report_t result = {0};
    *owner = NULL; *report = (mu_bytes_t){0};
    if (!n || n > MU_LOCAL_ARGUMENT_CAP || !mu_local_text((const unsigned char *)script, n) ||
        !config->process_timeout_ms || config->process_timeout_ms > 3600000) return "Invalid shell command or timeout";
    shell = calloc(1, sizeof(*shell));
    if (!shell) return "Cannot allocate shell process";
    *owner = shell;
    shell->process.pid = -1;
    shell->process.timeout_ms = config->process_timeout_ms;
    if (mu_files_open(config->workspace, &config->identity, &shell->files)) return "Shell workspace changed or inaccessible";
    if (run(&shell->process, shell->files, &command, cancel, &result, 0))
        return "Shell cleanup or result failed; effects may remain";
    if (!result.structured) return result.error;
    *report = result.payload;
    return NULL;
}

int mu_shell_close(mu_shell_t *owner)
{
    if (!owner) return 0;
    if (mu_process_close(&owner->process) || (owner->files && mu_files_close(owner->files))) return 1;
    free(owner);
    return 0;
}
