#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "local_internal.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#define RESULT_POOL 131072u
#define TERM_GRACE_MS 200u
#define CLEANUP_MS 1000u

typedef struct {
    mu_json_t json;
    char *argv[65];
    const char *cwd;
} command_t;
typedef struct {
    unsigned char bytes[MU_PROCESS_CAPTURE_CAP];
    size_t size;
    int truncated;
} capture_t;

static int parse_command(const mu_action_t *action, command_t *command)
{
    yyjson_val *root, *argv;
    size_t i, count;
    if (!mu_json_read(&command->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(command->json.doc);
    argv = yyjson_obj_get(root, "argv");
    command->cwd = mu_json_string(yyjson_obj_get(root, "cwd"));
    if (!mu_json_object(root) || yyjson_obj_size(root) != 2 || !yyjson_is_arr(argv) ||
        command->cwd == NULL || strlen(command->cwd) >= 1024 ||
        (strcmp(command->cwd, ".") != 0 && !mu_local_path(command->cwd))) return 0;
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
    int ok = parse_command(action, &command);
    mu_json_close(&command.json);
    return ok ? 0 : 1;
}
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
static int release(int *fd)
{
    int result = 0;
    if (*fd >= 0) result = close(*fd);
    *fd = -1;
    return result;
}
static int above_standard(int fd)
{
    int copy;
    if (fd < 0 || fd >= 3) return fd;
    copy = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (close(fd) != 0) { if (copy >= 0) (void)close(copy); return -1; }
    return copy;
}
static int make_pipe(int pair[2])
{
    if (pipe2(pair, O_CLOEXEC) != 0) return 0;
    pair[0] = above_standard(pair[0]);
    pair[1] = above_standard(pair[1]);
    return pair[0] >= 0 && pair[1] >= 0 && fcntl(pair[0], F_SETFL, O_NONBLOCK) == 0;
}
static int terminate_group(pid_t pid, int signal_number)
{
    int failed = 0;
    /* The leader remains unreaped while its numeric group ID is used. Also
     * signal the owned leader in case cancellation precedes child setpgid. */
    if (kill(-pid, signal_number) != 0 && errno != ESRCH) failed = 1;
    if (kill(pid, signal_number) != 0 && errno != ESRCH) failed = 1;
    return failed;
}
static int reap_until(mu_process_t *process, uint64_t deadline, int *status)
{
    int value;
    pid_t found;
    if (process->pid < 0) return 0;
    if (terminate_group(process->pid, SIGKILL)) return 1;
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

/* Only async-signal-safe Linux operations occur between fork and exec.
 * Argument storage and paths are prepared first: no allocation, stdio or
 * inherited-environment lookup is needed in the child. */
static void child(const command_t *command, int directory, int input, int output,
                  int error, int report, const char *first, const char *second)
{
    char *environment[] = { "PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL };
    struct sigaction action = {0};
    sigset_t mask;
    int saved;
    ssize_t reported;
    if (setpgid(0, 0) != 0 || fchdir(directory) != 0 || dup2(input, 0) < 0 ||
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
static int drain(int *fd, capture_t *capture)
{
    unsigned char buffer[4096];
    size_t keep;
    ssize_t count = read(*fd, buffer, sizeof(buffer));
    if (count < 0) return errno == EINTR || errno == EAGAIN ? 0 : 1;
    if (count == 0) return release(fd) != 0;
    keep = (size_t)count;
    if (keep > sizeof(capture->bytes) - capture->size) {
        keep = sizeof(capture->bytes) - capture->size;
        capture->truncated = 1;
    }
    memcpy(capture->bytes + capture->size, buffer, keep);
    capture->size += keep;
    return 0;
}
static size_t escaped(const capture_t *capture, char *text)
{
    static const char hex[] = "0123456789abcdef";
    size_t i, n = 0;
    for (i = 0; i < capture->size; ++i) {
        unsigned char ch = capture->bytes[i];
        if (ch == '\\') { text[n++] = '\\'; text[n++] = '\\'; }
        else if ((ch >= 32 && ch < 127) || ch == '\n' || ch == '\r' || ch == '\t') text[n++] = (char)ch;
        else { text[n++] = '\\'; text[n++] = 'x'; text[n++] = hex[ch >> 4]; text[n++] = hex[ch & 15]; }
    }
    text[n] = 0;
    return n;
}

int mu_process_execute(mu_process_t *process, mu_files_t *files, const mu_request_t *request,
                       const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    command_t command = {0};
    capture_t stdout_capture = {{0}, 0, 0}, stderr_capture = {{0}, 0, 0};
    int stdout_pipe[2] = {-1, -1}, stderr_pipe[2] = {-1, -1}, report_pipe[2] = {-1, -1};
    int directory = -1, input = -1, started = 0, timed_out = 0, cancelled = 0, incomplete = 0;
    int status = -1, launch_errno = 0, stopping = 0, killed = 0, cleanup_failed = 0;
    unsigned char launch_bytes[sizeof(int)];
    size_t launch_size = 0, n = 0;
    char first[1040], second[1040], stdout_text[MU_PROCESS_CAPTURE_CAP * 4u + 1u], stderr_text[MU_PROCESS_CAPTURE_CAP * 4u + 1u];
    const char *program, *fallback = NULL, *error = "invalid_arguments";
    uint64_t now, deadline = 0, stop_at = 0, cleanup_deadline = 0;
    void *memory = NULL;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root = NULL;
    char *encoded;
    struct sigaction disposition;
    *out = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {NULL, 0}};
    if (process->pid >= 0) return 1;
    if (!parse_command(&request->data.action.action, &command)) goto done;
    error = "cancelled";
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
    {
        size_t i;
        for (i = 0; i < MU_PROCESS_CAPTURE_CAP; ++i) {
            memcpy(stdout_text + 4 * i, "\\x01", 4);
            memcpy(stderr_text + 4 * i, "\\x01", 4);
        }
        stdout_text[MU_PROCESS_CAPTURE_CAP * 4u] = 0;
        stderr_text[MU_PROCESS_CAPTURE_CAP * 4u] = 0;
    }
    if (!yyjson_mut_obj_add_bool(doc, root, "started", 0) ||
        !yyjson_mut_obj_add_int(doc, root, "exit_code", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "signal", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "launch_errno", -2147483647) ||
        !yyjson_mut_obj_add_bool(doc, root, "timed_out", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "cancelled", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "output_incomplete", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stdout_truncated", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stderr_truncated", 0) ||
        !yyjson_mut_obj_add_str(doc, root, "encoding", "escaped-bytes") ||
        !yyjson_mut_obj_add_str(doc, root, "stdout", stdout_text) ||
        !yyjson_mut_obj_add_str(doc, root, "stderr", stderr_text) ||
        !yyjson_mut_obj_add_str(doc, root, "error", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
    if (encoded == NULL || n >= sizeof(process->output)) goto done;
    allocator.free(allocator.ctx, encoded);
    error = "process_setup";
    if (sigaction(SIGCHLD, NULL, &disposition) != 0 || disposition.sa_handler == SIG_IGN ||
        (disposition.sa_flags & SA_NOCLDWAIT) != 0) goto done;
    directory = above_standard(mu_files_directory(files, command.cwd));
    input = above_standard(open("/dev/null", O_RDONLY | O_CLOEXEC));
    if (directory < 0 || input < 0 || !make_pipe(stdout_pipe) || !make_pipe(stderr_pipe) || !make_pipe(report_pipe)) goto done;
    program = command.argv[0];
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
    error = "fork";
    process->pid = fork();
    if (process->pid < 0) { launch_errno = errno; goto done; }
    if (process->pid == 0) child(&command, directory, input, stdout_pipe[1], stderr_pipe[1], report_pipe[1], program, fallback);
    started = 1;
    error = NULL;
    if (release(&stdout_pipe[1]) != 0) error = "descriptor_close";
    if (release(&stderr_pipe[1]) != 0) error = "descriptor_close";
    if (release(&report_pipe[1]) != 0) error = "descriptor_close";
    for (;;) {
        struct pollfd watch[3];
        siginfo_t information;
        int ended, queried;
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
            if (terminate_group(process->pid, SIGTERM)) error = "signal";
        }
        if (stopping && !killed && now - stop_at >= TERM_GRACE_MS) {
            if (terminate_group(process->pid, SIGKILL)) error = "signal";
            killed = 1;
        }
        if (ended && stdout_pipe[0] < 0 && stderr_pipe[0] < 0 && report_pipe[0] < 0) break;
        if (stopping && now >= cleanup_deadline) { incomplete = 1; break; }
        watch[0] = (struct pollfd){stdout_pipe[0], POLLIN, 0};
        watch[1] = (struct pollfd){stderr_pipe[0], POLLIN, 0};
        watch[2] = (struct pollfd){report_pipe[0], POLLIN, 0};
        if (poll(watch, 3, 20) < 0 && errno != EINTR) { error = "poll"; break; }
        /* At most one bounded read per stream per iteration: a flooding writer
         * cannot starve the other stream or cancellation/deadline checks. */
        if (watch[0].revents && drain(&stdout_pipe[0], &stdout_capture)) { error = "stdout_read"; incomplete = 1; break; }
        if (watch[1].revents && drain(&stderr_pipe[0], &stderr_capture)) { error = "stderr_read"; incomplete = 1; break; }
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
    if (release(&stdout_pipe[0]) != 0) error = "stdout_close";
    if (release(&stdout_pipe[1]) != 0) error = "stdout_close";
    if (release(&stderr_pipe[0]) != 0) error = "stderr_close";
    if (release(&stderr_pipe[1]) != 0) error = "stderr_close";
    if (release(&report_pipe[0]) != 0) error = "report_close";
    if (release(&report_pipe[1]) != 0) error = "report_close";
    if (root != NULL && yyjson_mut_obj_size(root) == 13) {
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "started"), started != 0);
        if (status >= 0 && WIFEXITED(status)) (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "exit_code"), WEXITSTATUS(status));
        else (void)yyjson_mut_set_null(yyjson_mut_obj_get(root, "exit_code"));
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "signal"), status >= 0 && WIFSIGNALED(status) ? WTERMSIG(status) : 0);
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "launch_errno"), launch_errno);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "timed_out"), timed_out != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "cancelled"), cancelled != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "output_incomplete"), incomplete != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stdout_truncated"), stdout_capture.truncated != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stderr_truncated"), stderr_capture.truncated != 0);
        (void)yyjson_mut_set_strn(yyjson_mut_obj_get(root, "stdout"), stdout_text, escaped(&stdout_capture, stdout_text));
        (void)yyjson_mut_set_strn(yyjson_mut_obj_get(root, "stderr"), stderr_text, escaped(&stderr_capture, stderr_text));
        (void)yyjson_mut_set_str(yyjson_mut_obj_get(root, "error"), error == NULL ? "none" : error);
        encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
        if (encoded == NULL || n > sizeof(process->output)) cleanup_failed = 1;
        else memcpy(process->output, encoded, n);
    } else {
        n = strlen(error);
        memcpy(process->output, error, n);
    }
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    mu_json_close(&command.json);
    if (cleanup_failed) return 1;
    out->status = error == NULL ? MU_ACTION_OK : MU_ACTION_ERROR;
    out->output = (mu_bytes_t){(const unsigned char *)process->output, n};
    return 0;
}
