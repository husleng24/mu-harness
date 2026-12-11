#define _GNU_SOURCE
#include "tools/local_tools.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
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
extern char **environ;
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
    } else if (strcmp(mode, "failure") == 0) {
        send_bytes(1, "output\n", 7); send_bytes(2, "error\n", 6); return 7;
    } else if (strcmp(mode, "bytes") == 0) {
        const unsigned char data[] = {0, 255, '\\', '\n', 27};
        send_bytes(1, data, sizeof(data));
    } else if (strcmp(mode, "signal") == 0) {
        CHECK(raise(SIGTERM) == 0); return 9;
    } else if (strcmp(mode, "literal") == 0) {
        CHECK(argc == 4); send_bytes(1, argv[3], strlen(argv[3]));
    } else if (strcmp(mode, "environment") == 0) {
        size_t i = 0; char cwd[1024], ch;
        CHECK(argc == 5 && getenv("MU_TOOL_TEST_SECRET") == NULL);
        CHECK(strcmp(getenv("PATH"), "/usr/bin:/bin") == 0 && strcmp(getenv("LANG"), "C") == 0 && strcmp(getenv("LC_ALL"), "C") == 0);
        while (environ[i]) ++i;
        CHECK(i == 3 && fcntl(atoi(argv[3]), F_GETFD) == -1 && errno == EBADF);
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
static char *arguments(const char *cwd, const char *const *argv)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root, *list;
    char *result; size_t i;
    CHECK(doc != NULL && (root = yyjson_mut_obj(doc)) != NULL && (list = yyjson_mut_arr(doc)) != NULL);
    yyjson_mut_doc_set_root(doc, root);
    CHECK(yyjson_mut_obj_add_str(doc, root, "cwd", cwd) && yyjson_mut_obj_add_val(doc, root, "argv", list));
    for (i = 0; argv[i] != NULL; ++i) CHECK(yyjson_mut_arr_add_str(doc, list, argv[i]));
    result = yyjson_mut_write(doc, 0, NULL); CHECK(result != NULL); yyjson_mut_doc_free(doc);
    return result;
}
static int invoke(mu_tool_adapter_t *tools, void *state, const char *cwd, const char *const *argv,
                  mu_cancel_t cancel, mu_tool_output_t *out)
{
    char *args = arguments(cwd, argv);
    mu_request_t request = {0}; int rc;
    request.kind = MU_ACTION_REQUEST; request.id = 123;
    request.data.action.action = (mu_action_t){1, bytes("run_process"), bytes(args)};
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
int main(int argc, char **argv)
{
    char self[1024], root[] = "/tmp/mu-process-XXXXXX", nested[1100], path[1100], fd_text[32];
    char *absolute;
    mu_local_tools_config_t config;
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
    const char *invalid[] = {"{}", "{\"argv\":[],\"cwd\":\".\"}", "{\"argv\":[\"\"],\"cwd\":\".\"}",
        "{\"argv\":[1],\"cwd\":\".\"}", "{\"argv\":[\"echo\"],\"cwd\":\"../\"}",
        "{\"argv\":[\"echo\"],\"cwd\":\"/tmp\"}", "{\"argv\":[\"echo\"],\"cwd\":\".\",\"env\":{}}",
        "{\"argv\":[\"echo\",\"a\\u0000b\"],\"cwd\":\".\"}"};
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
    config = (mu_local_tools_config_t){root, 2000}; tools = mu_local_tools(&config);
    CHECK(tools.open(tools.configuration, &state) == 0);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        mu_action_t action = {1, bytes("run_process"), bytes(invalid[i])}; CHECK(tools.validate(state, &action) != 0);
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
    CHECK(yyjson_get_len(yyjson_obj_get(value, "stdout")) == MU_PROCESS_CAPTURE_CAP && yyjson_get_len(yyjson_obj_get(value, "stderr")) == MU_PROCESS_CAPTURE_CAP);
    CHECK(yyjson_is_false(yyjson_obj_get(value, "output_incomplete")));
    command[2] = "failure";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_get_int(yyjson_obj_get(value, "exit_code")) == 7 && yyjson_equals_str(yyjson_obj_get(value, "stderr"), "error\n"));
    command[2] = "bytes";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "\\x00\\xff\\\\\n\\x1b"));
    command[2] = "signal";
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR);
    CHECK(yyjson_is_null(yyjson_obj_get(value, "exit_code")) && yyjson_get_int(yyjson_obj_get(value, "signal")) == SIGTERM);
    command[0] = "mu-nonexistent-executable-for-test"; command[1] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_ERROR); CHECK(yyjson_get_int(yyjson_obj_get(value, "launch_errno")) == ENOENT);
    command[0] = "printf"; command[1] = "%s"; command[2] = "PATH-lookup"; command[3] = NULL;
    CHECK(invoke(&tools, state, ".", command, no_cancel, &out) == 0);
    value = decode(&json, out, MU_ACTION_OK); CHECK(yyjson_equals_str(yyjson_obj_get(value, "stdout"), "PATH-lookup"));
    CHECK(snprintf(path, sizeof(path), "%s/link", root) > 0 && symlink(nested, path) == 0);
    CHECK(invoke(&tools, state, "link", command, no_cancel, &out) == 0 && out.status == MU_ACTION_ERROR);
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
    puts("process: argv, environment/fds, dual-stream draining, signals, deadlines, descendants and retained cleanup passed");
    return 0;
}
