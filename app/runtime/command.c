#define _XOPEN_SOURCE 700
#include "command.h"
#include "options.h"
#ifdef MU_WITH_TUI
#include "tui/restricted.h"
#endif
#include "task_resources.h"
#include "approval.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static int show(const char *s)
{
    uint64_t now = mu_posix_now_ms();
    return now < UINT64_MAX - 5000 && mu_posix_notice(stderr, s, now + 5000, NULL) == MU_POSIX_OK;
}

/* The controller quotes untrusted data as ASCII JSON. Never interpret bytes
 * from the deployment as terminal controls, even on a broken channel. */
static int display(int fd, const mu_approval_t *policy)
{
    enum { FRAME = 2 * 1024 * 1024 };
    char *line = malloc(FRAME + 1), buffer[8192];
    size_t used = 0;
    int complete = 0;
    struct pollfd p = {fd, POLLIN, 0};
    if (!line) return 0;
    while (!*policy->cancel) {
        int ready = poll(&p, 1, 250);
        ssize_t i, n;
        if (!ready || (ready < 0 && errno == EINTR)) continue;
        if (ready < 0 || (n = read(fd, buffer, sizeof(buffer))) < 0) break;
        if (!n) { free(line); return complete && !used; }
        for (i = 0; i < n; ++i) {
            char c = buffer[i];
            if (complete || used >= FRAME) goto failed;
            if (c != '\n') {
                if (c < ' ' || c > '~') goto failed;
                line[used++] = c;
                continue;
            }
            if (used < 2) goto failed;
            line[used] = 0;
            if (*line == '?') {
                mu_host_authorization_t grant = mu_cli_confirm_repository(policy, line + 1);
                if (grant == MU_HOST_AUTH_ERROR || *policy->cancel) goto failed;
                if (grant == MU_HOST_AUTH_ALLOW) {
                    if (write(fd, "yes\n", 4) != 4) goto failed;
                } else if (write(fd, "no\n", 3) != 3) goto failed;
            } else if (*line == '!') {
                if (!show(line + 1) || !show("\n")) goto failed;
            } else if (!strcmp(line, "=closed")) complete = 1;
            else goto failed;
            used = 0;
        }
    }
failed:
    free(line);
    return 0;
}

static int external_controller(const char *script, const char *workspace)
{
    char *program = realpath(script, NULL), *root = realpath(workspace, NULL);
    struct stat source, parent;
    char *slash;
    int ok = program && root && !strcmp(program, script) && !strcmp(root, workspace) &&
        !stat(root, &source) && S_ISDIR(source.st_mode);
    /* Case aliases of the same directory have the same identity even
     * when realpath retains the caller's spelling. */
    while (ok && (slash = strrchr(program, '/')) != NULL) {
        if (slash == program) program[1] = 0;
        else *slash = 0;
        ok = !stat(program, &parent) && (parent.st_dev != source.st_dev || parent.st_ino != source.st_ino);
        if (slash == program) break;
    }
    free(program);
    free(root);
    return ok;
}

static int deploy(char **args, const mu_approval_t *policy)
{
    int pair[2], status = 0, acknowledged;
    pid_t pid, waited;
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair)) return 1;
    pid = fork();
    if (pid == 0) {
        char *envp[] = {"PATH=/usr/bin:/bin", "LC_ALL=C", NULL};
        close(pair[0]);
        if (dup2(pair[1], STDIN_FILENO) < 0 || dup2(pair[1], STDOUT_FILENO) < 0) _exit(126);
        close(pair[1]);
        execve(args[0], args, envp);
        _exit(127);
    }
    close(pair[1]);
    if (pid < 0) { close(pair[0]); return 1; }
    acknowledged = display(pair[0], policy);
    close(pair[0]);
    if (!acknowledged) (void)kill(pid, SIGTERM);
    do { waited = waitpid(pid, &status, 0); } while (waited < 0 && errno == EINTR);
    if (waited != pid || !WIFEXITED(status) || WEXITSTATUS(status) || !acknowledged) {
        (void)show("Restricted run stopped. Check cleanup and any export receipt before further work.\n");
        return *policy->cancel ? 130 : 1;
    }
    return 0;
}

int mu_repository_command(int argc, char **argv, int tui, const volatile sig_atomic_t *cancel)
{
    mu_run_options_t run;
    mu_task_options_t *t = &run.task;
    mu_approval_t policy = {.input=stdin, .output=stderr, .cancel=cancel, .timeout_ms=300000};
#ifdef MU_WITH_TUI
    char text[MU_CONTEXT_TASK_CAP + 1];
#endif
    char script[4096], requests[32], steps[32], timeout[32], tokens[32], keep[32];
    int full = argc > 4 && !strcmp(argv[4], "--full-build"), n, result;
    if (argc < 5 || strcmp(argv[0], "--deployment") || argv[1][0] != '/' ||
        strcmp(argv[2], "--manifest") || argv[3][0] != '/' ||
        !mu_task_options_restricted(argc - 4 - full, argv + 4 + full, &run, tui) ||
        strcmp(t->provider, "stdio") || run.directory || run.recall || run.track || run.actual ||
        run.activity || run.diff || strcmp(run.mode, "decision") || t->plan || t->snapshots) goto invalid;
    if (!t->scope.exec) t->command_timeout_ms = 30000;
    if (!mu_task_repository_compatible(t, full)) goto invalid;
    if (!show("runtime=restricted backend=linux lease=one-shot\n")) return 1;
    n = snprintf(script, sizeof(script), "%s/client.py", argv[1]);
    if (n < 0 || (size_t)n >= sizeof(script) || access(script, R_OK) || !external_controller(script, t->workspace)) {
        (void)show("Restricted deployment unavailable. No model or project command started.\n");
        return 1;
    }
#ifdef MU_WITH_TUI
    if (tui) {
        const char *error;
        int accepted = mu_tui_restricted_draft(t->text, text, sizeof(text), cancel, &error);
        if (error) {
            (void)show(error);
            (void)show("\n");
        }
        if (accepted <= 0) return accepted ? 1 : 130;
        t->text = text;
    }
#endif
    (void)snprintf(requests, sizeof(requests), "%zu", t->requests);
    (void)snprintf(steps, sizeof(steps), "%zu", t->steps);
    (void)snprintf(tokens, sizeof(tokens), "%zu", t->max_tokens);
    (void)snprintf(keep, sizeof(keep), "%zu", run.memory.keep_groups);
    (void)snprintf(timeout, sizeof(timeout), "%lu", (unsigned long)t->command_timeout_ms);
    {
        char *args[] = {"/usr/bin/python3", "-IB", script, argv[3], (char *)t->workspace,
            full ? "build" : "small", (char *)t->model, requests, steps, timeout,
            t->scope.write ? "rw" : "ro", t->scope.search ? "search" : "literal",
            tokens, (char *)(t->effort ? t->effort : ""), keep, (char *)t->text, NULL};
        result = *cancel ? 130 : deploy(args, &policy);
    }
    return result;
invalid:
    (void)show("Invalid restricted selection. Require read only or write + exec with explicit deadline. See --help.\n");
    return 2;
}
