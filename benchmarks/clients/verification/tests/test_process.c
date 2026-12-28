#define _GNU_SOURCE
#include "actions/local_tools.h"
#include "actions/shell.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include "check.h"
#include "bash_fixture.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

static int fail_close_range, fail_wait;
static int pipe_unavailable, fail_pipe, fail_fd = -1;
static int directory_errno;
static int idle_waits[2], idle_count;

int __real_poll(struct pollfd *fds, nfds_t count, int timeout);
int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    if (count == 3 && idle_count < 2 && fds[0].fd < 0 && fds[1].fd < 0 && fds[2].fd < 0)
        idle_waits[idle_count++] = timeout;
    return __real_poll(fds, count, timeout);
}
static int cancel_after_eof(void *context) { (void)context; return idle_count == 2; }

static int fail_directory_open(int flags)
{
    CHECK(!(flags & O_CREAT) && (flags & O_TMPFILE) != O_TMPFILE);
    if (!directory_errno || !(flags & O_DIRECTORY)) return 0;
    errno = directory_errno;
    directory_errno = 0;
    return 1;
}
#ifdef MU_TEST_OPENAT
#define __real_openat64 __real_openat
#define __wrap_openat64 __wrap_openat
#endif
int __real_openat64(int fd, const char *path, int flags, ...);
int __wrap_openat64(int fd, const char *path, int flags, ...)
{
    if (fail_directory_open(flags)) return -1;
    return __real_openat64(fd, path, flags);
}
#ifdef MU_TEST_FORTIFIED_OPENAT64
/* With runtime flags, fortified glibc can route a three-argument openat
 * through its checked entry point. Keep that check on the success path. */
int __real___openat64_2(int fd, const char *path, int flags);
int __wrap___openat64_2(int fd, const char *path, int flags)
{
    if (fail_directory_open(flags)) return -1;
    return __real___openat64_2(fd, path, flags);
}
#endif
int __real_pipe2(int pair[2], int flags);
int __real_close(int fd);
int __wrap_pipe2(int pair[2], int flags)
{
    int rc;
    if (pipe_unavailable) { errno = EMFILE; return -1; }
    rc = __real_pipe2(pair, flags);
    if (!rc && fail_pipe && --fail_pipe == 0) fail_fd = pair[0];
    return rc;
}
int __wrap_close(int fd)
{
    int rc = __real_close(fd);
    if (fd == fail_fd && !rc) {
        fail_fd = -1;
        errno = EIO; return -1;
    }
    return rc;
}
static volatile sig_atomic_t got_interrupt;
static void catch_interrupt(int number) { (void)number; got_interrupt = 1; }
static int interrupted(void *context) { (void)context; return got_interrupt != 0; }
long __real_syscall(long number, ...);
pid_t __real_waitpid(pid_t pid, int *status, int options);
long __wrap_syscall(long number, ...)
{
    va_list args;
    unsigned int first, last, flags;
    CHECK(number == SYS_close_range);
    va_start(args, number);
    first = va_arg(args, unsigned int); last = va_arg(args, unsigned int); flags = va_arg(args, unsigned int);
    va_end(args);
    if (fail_close_range) { errno = ENOSYS; return -1; }
    return __real_syscall(number, first, last, flags);
}
pid_t __wrap_waitpid(pid_t pid, int *status, int options)
{
    if (fail_wait) { errno = EIO; return -1; }
    return __real_waitpid(pid, status, options);
}
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void send_bytes(int fd, const void *data, size_t size)
{
    const unsigned char *p = data;
    while (size) {
        ssize_t n = write(fd, p, size);
        if (n < 0 && errno == EINTR) continue;
        CHECK(n > 0); p += (size_t)n; size -= (size_t)n;
    }
}
static int fixture(int argc, char **argv)
{
    const char *mode = argv[2];
    if (strcmp(mode, "flood") == 0) {
        char out[1024], err[1024]; size_t i;
        memset(out, 'O', sizeof(out)); memset(err, 'E', sizeof(err));
        for (i = 0; i < 128; ++i) { send_bytes(1, out, sizeof(out)); send_bytes(2, err, sizeof(err)); }
    } else if (strcmp(mode, "sequence") == 0 || strcmp(mode, "failed-sequence") == 0) {
        unsigned char data[137];
        size_t offset = 0, total;
        CHECK(argc == 4);
        total = (size_t)strtoul(argv[3], NULL, 10);
        while (offset < total) {
            size_t i, n = total - offset < sizeof(data) ? total - offset : sizeof(data);
            for (i = 0; i < n; ++i) data[i] = (unsigned char)('A' + (offset + i) % 23);
            send_bytes(1, data, n);
            memset(data, 1, n); send_bytes(2, data, n);
            offset += n;
        }
        if (!strcmp(mode, "failed-sequence")) return 7;
    } else if (strcmp(mode, "failure") == 0) {
        send_bytes(1, "output\n", 7); send_bytes(2, "error\n", 6); return 7;
    } else if (strcmp(mode, "bytes") == 0) {
        const unsigned char data[] = {0, 255, '\\', '\n', 27};
        send_bytes(1, data, sizeof(data));
    } else if (strcmp(mode, "early-eof") == 0) {
        CHECK(close(STDOUT_FILENO) == 0 && close(STDERR_FILENO) == 0);
        for (;;) pause();
    } else if (strcmp(mode, "signal") == 0) {
        CHECK(raise(SIGTERM) == 0); return 9;
    } else if (strcmp(mode, "literal") == 0) {
        CHECK(argc == 4); send_bytes(1, argv[3], strlen(argv[3]));
    } else if (strcmp(mode, "environment") == 0) {
        char cwd[1024], ch;
        CHECK(argc == 5 && getenv("MU_TOOL_TEST_SECRET") == NULL);
        CHECK(strcmp(getenv("PATH"), "/usr/bin:/bin") == 0 && strcmp(getenv("LANG"), "C") == 0 && strcmp(getenv("LC_ALL"), "C") == 0);
        CHECK(fcntl(atoi(argv[3]), F_GETFD) == -1 && errno == EBADF);
        CHECK(read(0, &ch, 1) == 0 && getpgrp() == getpid());
        CHECK(getcwd(cwd, sizeof(cwd)) != NULL && strcmp(cwd, argv[4]) == 0);
        send_bytes(1, "isolated-inheritance", 20);
    } else if (strcmp(mode, "sleep") == 0 || strcmp(mode, "ready") == 0 || strcmp(mode, "interrupt") == 0) {
        if (strcmp(mode, "interrupt") == 0) CHECK(kill(getppid(), SIGINT) == 0);
        if (strcmp(mode, "ready") == 0) {
            int fd = open("ready", O_CREAT | O_EXCL | O_WRONLY, 0600);
            CHECK(fd >= 0 && close(fd) == 0);
        }
        for (;;) pause();
    } else if (strcmp(mode, "descendant") == 0 || strcmp(mode, "escaped") == 0) {
        int ready[2]; pid_t pid; char ch;
        CHECK(pipe(ready) == 0 && (pid = fork()) >= 0);
        if (pid == 0) {
            char text[32]; int n;
            CHECK(close(ready[0]) == 0);
            if (strcmp(mode, "escaped") == 0) CHECK(setsid() >= 0);
            n = snprintf(text, sizeof(text), "%ld\n", (long)getpid()); CHECK(n > 0 && (size_t)n < sizeof(text));
            send_bytes(1, text, (size_t)n); send_bytes(ready[1], "x", 1);
            CHECK(close(ready[1]) == 0);
            for (;;) pause();
        }
        CHECK(close(ready[1]) == 0 && read(ready[0], &ch, 1) == 1 && close(ready[0]) == 0);
    } else return 99;
    return 0;
}
static int invoke(mu_tool_adapter_t *tools, void *state, const char *cwd, const char *const *argv,
                  mu_cancel_t cancel, mu_tool_output_t *out)
{
    char *args = fixture_command(cwd, argv);
    mu_request_t request = {0}; int rc;
    request.kind = MU_ACTION_REQUEST; request.id = 123;
    request.data.action.action = (mu_action_t){1, bytes("bash"), bytes(args)};
    CHECK(tools->validate(state, &request.data.action.action) == 0);
    rc = tools->execute(state, &request, &cancel, out);
    free(args);
    if (rc == 0) CHECK(out->request_id == 123 && out->output.size <= tools->max_output_bytes);
    return rc;
}
static yyjson_val *decode(mu_json_t *json, mu_tool_output_t out, mu_action_status_t status)
{
    mu_json_close(json);
    CHECK(out.status == status && mu_json_read(json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    return yyjson_doc_get_root(json->doc);
}
static int cancel_ready(void *context) { return access(context, F_OK) == 0; }
static void check_pre_fork_error(mu_tool_adapter_t *tools, void *state, const char *cwd, const char *expected)
{
    const char *const create[] = {"touch", "must-not-run", NULL};
    mu_tool_output_t out;
    mu_json_t json = {0};
    yyjson_val *value;
    CHECK(invoke(tools, state, cwd, create, (mu_cancel_t){0}, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_obj_size(value) == 13 && !yyjson_obj_get(value, "log_job") &&
          yyjson_is_false(yyjson_obj_get(value, "started")));
    CHECK(yyjson_is_null(yyjson_obj_get(value, "exit_code")) &&
          yyjson_is_uint(yyjson_obj_get(value, "launch_errno")) &&
          yyjson_get_uint(yyjson_obj_get(value, "launch_errno")) == 0);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "error"), expected));
    mu_json_close(&json);
}
static void check_piece(yyjson_val *value, size_t offset, size_t length, int binary)
{
    const char *text = mu_json_string(value);
    size_t i;
    CHECK(text && yyjson_get_len(value) == length * (binary ? 4u : 1u));
    for (i = 0; i < length; ++i) {
        if (binary) CHECK(!memcmp(text + i * 4u, "\\x01", 4));
        else CHECK(text[i] == (char)('A' + (offset + i) % 23));
    }
}
static void check_sequence(yyjson_val *value, size_t total, int binary)
{
    const size_t cap = MU_PROCESS_CAPTURE_CAP;
#ifdef MU_EXPERIMENT_HEAD_BYTES
    if (total > cap) {
        size_t head = MU_EXPERIMENT_HEAD_BYTES, tail = cap - head;
        CHECK(yyjson_obj_size(value) == 3);
        CHECK(yyjson_get_uint(yyjson_obj_get(value, "omitted_bytes")) == total - cap);
        check_piece(yyjson_obj_get(value, "head"), 0, head, binary);
        check_piece(yyjson_obj_get(value, "tail"), total - tail, tail, binary);
        return;
    }
#endif
    check_piece(value, 0, total > cap ? cap : total, binary);
}
static void user_shell(const char *workspace)
{
    struct stat root;
    mu_shell_config_t config = {workspace, 2000, {0}};
    const mu_cancel_t none = {0};
    mu_shell_t *owner = NULL;
    mu_bytes_t report;
    char path[1200];
    mu_cancel_t stop = {cancel_ready, path};
    mu_json_t json = {0};
    yyjson_val *value;
    int status;
    CHECK(!stat(workspace, &root));
    config.identity.device = root.st_dev; config.identity.inode = root.st_ino ^ 1u;
    CHECK(mu_shell_run(&config, "touch wrong-root", &none, &owner, &report) && !report.size && !mu_shell_close(owner));
    config.identity.inode = root.st_ino;
    CHECK(mu_shell_run(&config, "", &none, &owner, &report) && !owner && !report.size);
    CHECK(!mu_shell_run(&config, "-x; printf done", &none, &owner, &report));
    CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "stdout"), "done") && !mu_shell_close(owner));
    mu_json_close(&json);
    CHECK(!mu_shell_run(&config, "test -z \"$MU_TOOL_TEST_SECRET\" && ! read line && printf '%s' \"$PWD\"; printf warning >&2; exit 7",
                        &none, &owner, &report));
    CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), workspace));
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stderr"), "warning"));
    CHECK(yyjson_get_sint(yyjson_obj_get(value, "exit_code")) == 7 && !mu_shell_close(owner));
    mu_json_close(&json);
    CHECK(!mu_shell_run(&config, "printf '%3000s' .; exit 1", &none, &owner, &report));
    CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_is_true(yyjson_obj_get(value, "stdout_truncated")) && !yyjson_obj_get(value, "stdout_tail"));
    CHECK(!mu_shell_close(owner));
    mu_json_close(&json);
    CHECK(snprintf(path, sizeof(path), "%s/shell-ready", workspace) > 0);
    /* An external touch can be adopted by this test's subreaper if the
     * shell is cancelled before it reaps the child. Publish in the shell. */
    CHECK(!mu_shell_run(&config, ": > shell-ready; exec sleep 10", &stop, &owner, &report));
    CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_is_true(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cancelled")));
    CHECK(!unlink(path) && !mu_shell_close(owner));
    mu_json_close(&json);
    config.process_timeout_ms = 120;
    CHECK(!mu_shell_run(&config, "exec sleep 10", &none, &owner, &report));
    CHECK(mu_json_read(&json, report.data, report.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_is_true(yyjson_obj_get(yyjson_doc_get_root(json.doc), "timed_out")) && !mu_shell_close(owner));
    mu_json_close(&json);
    fail_wait = 1;
    CHECK(mu_shell_run(&config, "true", &none, &owner, &report) && !report.size && owner && mu_shell_close(owner));
    fail_wait = 0;
    CHECK(!mu_shell_close(owner));
    CHECK(waitpid(-1, &status, WNOHANG) == -1 && errno == ECHILD);
}
static void coding_shell(const char *workspace, const char *nested)
{
    mu_local_selection_t selection = {.workspace = workspace, .process_timeout_ms = 2000};
    mu_local_scope_t scope = {.exec=1};
    mu_tool_adapter_t tools = mu_local_select(&selection, scope);
    const char *invalid[] = {
        "{\"cwd\":\".\",\"command\":\"\"}", "{\"cwd\":\".\",\"command\":\"true\\u0000ignored\"}",
        "{\"cwd\":\".\",\"argv\":[\"true\"]}", "{\"command\":\"true\"}",
        "{\"cwd\":\".\",\"command\":\"true\",\"extra\":1}", "{\"cwd\":\"..\",\"command\":\"true\"}",
        "{\"cwd\":\".\",\"command\":\"true\",\"command\":\"false\"}"
    };
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=10};
    mu_tool_output_t out;
    mu_json_t json = {0};
    mu_cancel_t none = {0};
    char path[1200];
    yyjson_val *v;
    size_t i;
    void *state;
    CHECK(!tools.open(tools.configuration, &state));
    CHECK(mu_local_observed(bytes("bash")) == MU_LOCAL_PROCESS);
    CHECK(mu_local_request(bytes("bash"), scope) == MU_LOCAL_PROCESS);
    CHECK(mu_local_request(bytes("run_process"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_request(bytes("read_job"), scope) == MU_LOCAL_LOG);
    CHECK(mu_local_request(bytes("start_process"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_request(bytes("send_job_input"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_request(bytes("stop_job"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_request(bytes("read_job"), (mu_local_scope_t){.write=1}) == MU_LOCAL_UNAVAILABLE);
    CHECK(tools.validate(state, &(mu_action_t){1,bytes("run_process"),bytes(invalid[2])}));
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i)
        CHECK(tools.validate(state, &(mu_action_t){1,bytes("bash"),bytes(invalid[i])}));
    r.data.action.action = (mu_action_t){1, bytes("bash"),
        bytes("{\"cwd\":\"sub\",\"command\":\"[[ -n $BASH_VERSION && -z $MU_TOOL_TEST_SECRET ]] && "
              "! read line && printf '%s' \\\"$PWD\\\"\\n(exit 17) | cat\"}")};
    CHECK(!tools.validate(state, &r.data.action.action));
    CHECK(!tools.execute(state, &r, &none, &out) && out.request_id == r.id);
    v = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(v, "exit_code")) == 17);
    CHECK(yyjson_equals_str(yyjson_obj_get(v, "stdout"), nested));
    CHECK(yyjson_equals_str(yyjson_obj_get(v, "error"), "process_exit"));
    ++r.id;
    r.data.action.action.arguments = bytes("{\"cwd\":\".\",\"command\":\"-x; printf '%s' 'a; $b'\"}");
    CHECK(!tools.execute(state, &r, &none, &out));
    v = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(v, "stdout"), "a; $b"));
    ++r.id;
    CHECK(snprintf(path, sizeof(path), "%s/bash-ready", workspace) > 0);
    r.data.action.action.arguments = bytes("{\"cwd\":\".\",\"command\":\": > bash-ready; exec sleep 10\"}");
    CHECK(!tools.execute(state, &r, &(mu_cancel_t){cancel_ready,path}, &out));
    v = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_true(yyjson_obj_get(v, "cancelled")) && !unlink(path));
    CHECK(!tools.close(state));
    selection.process_timeout_ms = 120;
    CHECK(!tools.open(tools.configuration, &state));
    r.data.action.action.arguments = bytes("{\"cwd\":\".\",\"command\":\"exec sleep 10\"}");
    CHECK(!tools.execute(state, &r, &none, &out));
    v = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_true(yyjson_obj_get(v, "timed_out")));
    mu_json_close(&json);
    CHECK(!tools.close(state));
}

int main(int argc, char **argv)
{
    char self[1024], root[] = "/tmp/mu-process-XXXXXX", nested[1100], path[1100], fd_text[32];
    char *absolute;
    mu_local_selection_t config = {0};
    mu_tool_adapter_t tools;
    void *state = NULL;
    mu_tool_output_t out;
    mu_cancel_t no_cancel = {0};
    mu_json_t json = {0};
    yyjson_val *value;
    const char *command[7];
    int fd, inherited, status;
    uint64_t before;
    size_t i;
    const char *invalid[] = {"{}", "{\"command\":[],\"cwd\":\".\"}", "{\"command\":null,\"cwd\":\".\"}",
        "{\"command\":1,\"cwd\":\".\"}", "{\"command\":\"echo\",\"cwd\":\"../\"}",
        "{\"command\":\"echo\",\"cwd\":\"/tmp\"}", "{\"command\":\"echo\",\"cwd\":\".\",\"env\":{}}",
        "{\"command\":\"echo a\\u0000b\",\"cwd\":\".\"}", "{\"command\":\"echo\",\"cwd\":false}"};
    if (argc >= 3 && strcmp(argv[1], "--fixture") == 0) return fixture(argc, argv);
    /* realpath has no caller-size parameter. Its allocation form avoids passing
     * a tool-sized buffer where libc requires space for PATH_MAX bytes. */
    absolute = realpath(argv[0], NULL);
    CHECK(absolute != NULL && strlen(absolute) < sizeof(self));
    strcpy(self, absolute); free(absolute);
    CHECK(mkdtemp(root) != NULL);
    CHECK(prctl(PR_SET_CHILD_SUBREAPER, 1) == 0);
    CHECK(snprintf(nested, sizeof(nested), "%s/sub", root) > 0 && mkdir(nested, 0700) == 0);
    CHECK(snprintf(path, sizeof(path), "%s/inherited", root) > 0);
    fd = open(path, O_CREAT | O_RDWR, 0600); CHECK(fd >= 0);
    inherited = fcntl(fd, F_DUPFD, 100); CHECK(inherited >= 100 && close(fd) == 0);
    CHECK(snprintf(fd_text, sizeof(fd_text), "%d", inherited) > 0);
    CHECK(setenv("MU_TOOL_TEST_SECRET", "synthetic-not-a-credential", 1) == 0);
    user_shell(root);
    coding_shell(root, nested);
    config.workspace = root;
    config.process_timeout_ms = 2000;
    tools = mu_local_select(&config, (mu_local_scope_t){.write = 1, .exec = 1});
    CHECK(tools.open(tools.configuration, &state) == 0);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        mu_action_t action = {1, bytes("bash"), bytes(invalid[i])}; CHECK(tools.validate(state, &action) != 0);
    }
    command[0] = self; command[1] = "--fixture"; command[2] = "environment";
    command[3] = fd_text; command[4] = nested; command[5] = NULL;
    CHECK(invoke(&tools, state, "sub", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 0 && yyjson_is_true(yyjson_obj_get(value, "started")));
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "isolated-inheritance"));
    command[2] = "literal"; command[3] = "$HOME; touch SHOULD_NOT_EXIST"; command[4] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), command[3]));
    CHECK(snprintf(path, sizeof(path), "%s/SHOULD_NOT_EXIST", root) > 0 && access(path, F_OK) != 0);
    command[2] = "flood"; command[3] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_is_true(yyjson_obj_get(value, "stdout_truncated")) && yyjson_is_true(yyjson_obj_get(value, "stderr_truncated")));
#ifdef MU_EXPERIMENT_HEAD_BYTES
    for (i = 0; i < 2; ++i) {
        yyjson_val *stream = yyjson_obj_get(value, i ? "stderr" : "stdout");
        CHECK(yyjson_get_len(yyjson_obj_get(stream, "head")) == MU_EXPERIMENT_HEAD_BYTES);
        CHECK(yyjson_get_len(yyjson_obj_get(stream, "tail")) == MU_PROCESS_CAPTURE_CAP - MU_EXPERIMENT_HEAD_BYTES);
        CHECK(yyjson_get_uint(yyjson_obj_get(stream, "omitted_bytes")) == 131072u - MU_PROCESS_CAPTURE_CAP);
    }
#else
    CHECK(yyjson_get_len(yyjson_obj_get(value, "stdout")) == MU_PROCESS_CAPTURE_CAP && yyjson_get_len(yyjson_obj_get(value, "stderr")) == MU_PROCESS_CAPTURE_CAP);
#endif
    CHECK(yyjson_is_false(yyjson_obj_get(value, "output_incomplete")));
    {
        const size_t lengths[] = {2047, 2048, 2049, 2304, 2305, 4097, 14719};
        char length[32];
        command[2] = "sequence"; command[3] = length; command[4] = NULL;
        for (i = 0; i < sizeof(lengths) / sizeof(lengths[0]); ++i) {
            int truncated = lengths[i] > MU_PROCESS_CAPTURE_CAP;
            CHECK(snprintf(length, sizeof(length), "%zu", lengths[i]) > 0);
            CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
            value = decode(&json, out, MU_ACTION_OK);
            CHECK(yyjson_obj_size(value) == (truncated ? 14u : 13u) &&
                  yyjson_is_false(yyjson_obj_get(value, "output_incomplete")));
            if (truncated) CHECK(yyjson_get_len(yyjson_obj_get(value, "log_job")) == 16);
            else CHECK(!yyjson_obj_get(value, "log_job"));
            CHECK(yyjson_get_bool(yyjson_obj_get(value, "stdout_truncated")) == truncated);
            CHECK(yyjson_get_bool(yyjson_obj_get(value, "stderr_truncated")) == truncated);
            check_sequence(yyjson_obj_get(value, "stdout"), lengths[i], 0);
            check_sequence(yyjson_obj_get(value, "stderr"), lengths[i], 1);
#ifndef MU_EXPERIMENT_HEAD_BYTES
            {
                size_t j, extra = truncated ? lengths[i] - MU_PROCESS_CAPTURE_CAP : 0;
                size_t tail = extra < 256 ? extra : 256;
                command[2] = "failed-sequence";
                CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
                value = decode(&json, out, MU_ACTION_ERROR);
                CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 7);
                for (j = 0; j < 2; ++j) {
                    yyjson_val *part = yyjson_obj_get(value, j ? "stderr_tail" : "stdout_tail");
                    check_sequence(yyjson_obj_get(value, j ? "stderr" : "stdout"), lengths[i], (int)j);
                    CHECK(yyjson_get_bool(yyjson_obj_get(value, j ? "stderr_truncated" : "stdout_truncated")) == truncated);
                    if (!truncated) { CHECK(!part); continue; }
                    CHECK(yyjson_obj_size(part) == 2 && yyjson_is_uint(yyjson_obj_get(part, "omitted_bytes")));
                    CHECK(yyjson_get_uint(yyjson_obj_get(part, "omitted_bytes")) == extra - tail);
                    check_piece(yyjson_obj_get(part, "text"), lengths[i] - tail, tail, (int)j);
                }
                command[2] = "sequence";
            }
#endif
        }
        command[3] = NULL;
    }
    command[2] = "failure";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 7 && yyjson_equals_str(yyjson_obj_get(value, "stderr"), "error\n"));
    command[2] = "bytes";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "\\x00\\xff\\\\\n\\x1b"));
    {
        mu_cancel_t cancel = {cancel_after_eof, NULL};
        command[2] = "early-eof";
        idle_count = 0;
        CHECK(invoke(&tools, state, ".", command, cancel, &out) == 0);
        value = decode(&json, out, MU_ACTION_ERROR);
        CHECK(yyjson_is_true(yyjson_obj_get(value, "cancelled")) && yyjson_get_int(yyjson_obj_get(value, "signal")) == SIGTERM);
        CHECK(idle_count == 2 && idle_waits[0] == 1 && idle_waits[1] == 20);
    }
    command[2] = "signal";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_null(yyjson_obj_get(value, "exit_code")) && yyjson_get_int(yyjson_obj_get(value, "signal")) == SIGTERM);
    command[0] = "mu-nonexistent-executable-for-test"; command[1] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "launch_errno")) == 0 &&
          yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 127);
    missing_bash = 1;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "launch_errno")) == ENOENT);
    fail_pipe = 3; /* The launch report closes alongside a real exec error. */
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "launch_errno")) == ENOENT &&
          yyjson_equals_str(yyjson_obj_get(value, "error"), "report_close"));
    missing_bash = 0;
    command[0] = "printf"; command[1] = "%s"; command[2] = "PATH-lookup"; command[3] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK); CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "PATH-lookup"));
    fail_pipe = 1; /* EOF on stdout precedes the failed close. */
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "PATH-lookup") &&
          yyjson_is_false(yyjson_obj_get(value, "output_incomplete")) &&
          yyjson_equals_str(yyjson_obj_get(value, "error"), "stdout_close"));
    CHECK(snprintf(path, sizeof(path), "%s/link", root) > 0 && symlink(nested, path) == 0);
    check_pre_fork_error(&tools, state, "link", "cwd_unavailable");
    check_pre_fork_error(&tools, state, "sub/missing", "cwd_unavailable");
    check_pre_fork_error(&tools, state, "inherited", "cwd_unavailable");
    directory_errno = EACCES;
    check_pre_fork_error(&tools, state, "sub", "cwd_unavailable");
    CHECK(!directory_errno);
    directory_errno = EMFILE;
    check_pre_fork_error(&tools, state, "sub", "process_setup");
    CHECK(!directory_errno);
    pipe_unavailable = 1;
    check_pre_fork_error(&tools, state, ".", "process_setup");
    pipe_unavailable = 0;
    CHECK(unlink(path) == 0);
    fail_close_range = 1;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR); CHECK(yyjson_get_int(yyjson_obj_get(value, "launch_errno")) == ENOSYS);
    fail_close_range = 0;
    command[0] = self; command[1] = "--fixture"; command[2] = "ready"; command[3] = NULL;
    CHECK(snprintf(path, sizeof(path), "%s/ready", root) > 0);
    { mu_cancel_t cancel = {cancel_ready, path};
      CHECK(invoke(&tools, state, ".", command, cancel, &out) == 0);
      value = decode(&json, out, MU_ACTION_ERROR);
      CHECK(yyjson_is_true(yyjson_obj_get(value, "cancelled")) && yyjson_is_true(yyjson_obj_get(value, "started"))); }
    CHECK(unlink(path) == 0);
    command[2] = "descendant";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(waitpid((pid_t)strtol(yyjson_get_str(yyjson_obj_get(value, "stdout")), NULL, 10), &status, 0) > 0 && WIFSIGNALED(status));
    command[2] = "escaped"; before = mu_posix_now_ms();
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0 && mu_posix_now_ms() - before < 3500);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_true(yyjson_obj_get(value, "output_incomplete")) && yyjson_is_false(yyjson_obj_get(value, "timed_out")));
    { pid_t escaped_pid = (pid_t)strtol(yyjson_get_str(yyjson_obj_get(value, "stdout")), NULL, 10);
      CHECK(escaped_pid > 0 && kill(escaped_pid, SIGKILL) == 0 && waitpid(escaped_pid, &status, 0) == escaped_pid); }
    {
        pid_t child_pid = fork();
        CHECK(child_pid >= 0);
        if (child_pid == 0) {
            const char *closed_stdio[] = {"printf", "closed-stdio", NULL};
            int index;
            CHECK(tools.close(state) == 0);
            for (index = 0; index < 3; ++index) CHECK(close(index) == 0 || errno == EBADF);
            CHECK(tools.open(tools.configuration, &state) == 0);
            CHECK(invoke(&tools, state, ".", closed_stdio, no_cancel, &out) == 0);
            value = decode(&json, out, MU_ACTION_OK);
            CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "closed-stdio"));
            mu_json_close(&json); CHECK(tools.close(state) == 0); _exit(0);
        }
        CHECK(waitpid(child_pid, &status, 0) == child_pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    }
    CHECK(tools.close(state) == 0);
    config.process_timeout_ms = 200;
    CHECK(tools.open(tools.configuration, &state) == 0);
    command[2] = "sleep"; before = mu_posix_now_ms();
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0 && mu_posix_now_ms() - before < 2500);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_true(yyjson_obj_get(value, "started")) && yyjson_is_true(yyjson_obj_get(value, "timed_out")));
    CHECK(tools.close(state) == 0);
    config.process_timeout_ms = 2000;
    CHECK(tools.open(tools.configuration, &state) == 0);
    {
        struct sigaction handler = {0}, previous;
        sigset_t mask, previous_mask;
        mu_cancel_t cancel = {interrupted, NULL};
        handler.sa_handler = catch_interrupt;
        CHECK(sigemptyset(&handler.sa_mask) == 0 && sigaction(SIGINT, &handler, &previous) == 0);
        CHECK(sigemptyset(&mask) == 0 && sigaddset(&mask, SIGINT) == 0 && sigprocmask(SIG_UNBLOCK, &mask, &previous_mask) == 0);
        command[2] = "interrupt";
        CHECK(invoke(&tools, state, ".", command, cancel, &out) == 0);
        value = decode(&json, out, MU_ACTION_ERROR);
        CHECK(got_interrupt && yyjson_is_true(yyjson_obj_get(value, "started")) && yyjson_is_true(yyjson_obj_get(value, "cancelled")));
        CHECK(yyjson_is_false(yyjson_obj_get(value, "timed_out")));
        CHECK(sigprocmask(SIG_SETMASK, &previous_mask, NULL) == 0 && sigaction(SIGINT, &previous, NULL) == 0);
    }
    command[2] = "failure";
    fail_wait = 1;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) != 0 && tools.close(state) != 0);
    fail_wait = 0;
    CHECK(tools.close(state) == 0);
    CHECK(waitpid(-1, &status, WNOHANG) == -1 && errno == ECHILD);
    mu_json_close(&json);
    CHECK(close(inherited) == 0 && snprintf(path, sizeof(path), "%s/inherited", root) > 0 && unlink(path) == 0);
    CHECK(rmdir(nested) == 0 && rmdir(root) == 0);
    puts("process: Bash, environment/fds, dual-stream draining, signals, deadlines, descendants and retained cleanup passed");
    return 0;
}
