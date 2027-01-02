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

#ifdef MU_WITH_ISOLATED
#include "decimal.h"
#include "models/deepseek/deepseek_http.h"
#include <curl/curl.h>

static int interrupted(void *context)
{
    const mu_approval_t *policy = context;
    return *policy->cancel != 0;
}

static const char *transport_error(mu_http_result_t result, long status)
{
    switch (result) {
    case MU_HTTP_OK: return status == 200 ? "empty" : "http";
    case MU_HTTP_TIMEOUT: return "timeout";
    case MU_HTTP_CAPACITY: return "capacity";
    case MU_HTTP_BUDGET: return "budget";
    case MU_HTTP_INCOMPLETE: return "incomplete";
    case MU_HTTP_UNSENT: return "unsent";
    case MU_HTTP_CANCELLED: return "cancelled";
    case MU_HTTP_ERROR: return "transport";
    }
    return "unknown";
}

/* Only the parent holds credentials. Zero length terminates inference but
 * leaves the channel open for the controller to tear down the guest and
 * report the interruption. Never forward a provider error body. */
static int infer(int fd, mu_deepseek_http_t *http, char *frame, const mu_approval_t *policy,
                 int *failed)
{
    char *reply, *body = strchr(frame, ' ');
    size_t size = 0, sent = 0, deadline;
    uint64_t now;
    long status = 0;
    int n, ok = 0;
    mu_http_result_t result;
    mu_cancel_t cancel = {interrupted, (void *)policy};
    if (!body) return 0;
    *body++ = 0;
    if (!mu_decimal(frame, &deadline) || *body != '{' || strlen(body) > MU_CHAT_NATIVE_REQUEST_CAP) return 0;
    reply = malloc(MU_CHAT_WIRE_CAP + 32);
    if (!reply) return 0;
    /* Reading a large frame can consume the remaining work time. Recheck
     * the controller's absolute monotonic deadline at the HTTP boundary. */
    now = mu_posix_now_ms();
    if (now >= deadline) {
        http->http.status = 0;
        result = MU_HTTP_UNSENT;
    } else {
        http->http.timeout_ms = deadline - now < 120000 ? (long)(deadline - now) : 120000L;
        result = mu_deepseek_post(http, body, &cancel, reply + 32, MU_CHAT_WIRE_CAP, &size, &status);
    }
    if (result != MU_HTTP_OK || status != 200 || !size) {
        char event[144];
        *failed = 1;
        size = 0;
        n = snprintf(event, sizeof(event),
            "transport_failure {\"code\":\"%s\",\"status\":%ld,\"attempts\":%zu}\n",
            transport_error(result, http->http.status), http->http.status, http->http.calls);
        if (n <= 0 || (size_t)n >= sizeof(event) || !show(event)) goto done;
    }
    n = now >= deadline ? snprintf(reply, 32, "expired\n") : snprintf(reply, 32, "%zu\n", size);
    if (n <= 0 || n >= 32) goto done;
    memmove(reply + 32 - n, reply, (size_t)n);
    while (sent < size + (size_t)n && !*policy->cancel) {
        ssize_t count = write(fd, reply + 32 - n + sent, size + (size_t)n - sent);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) goto done;
        sent += (size_t)count;
    }
    ok = sent == size + (size_t)n;
done:
    free(reply);
    return ok;
}
#endif

/* The controller quotes untrusted data as ASCII JSON. Never interpret bytes
 * from the deployment as terminal controls, even on a broken channel. */
static int display(int fd, const mu_approval_t *policy, size_t requests)
{
    size_t capacity = 2 * 1024 * 1024;
#ifdef MU_WITH_ISOLATED
    mu_deepseek_http_t http = {.http={.limit=requests}};
    int transport_failed = 0;
    if (requests) {
        capacity = MU_CHAT_NATIVE_REQUEST_CAP + 32;
        http.api_key = getenv("MU_DEEPSEEK_API_KEY");
    }
#else
    (void)requests;
#endif
    char *line = malloc(capacity + 1), buffer[8192];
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
            unsigned char c = (unsigned char)buffer[i];
            if (complete || used >= capacity) goto failed;
            if (c != '\n') {
                if (c < ' ' || (c > '~' && (!used || *line != '@'))) goto failed;
                line[used++] = (char)c;
                continue;
            }
            if (used < 2) goto failed;
            line[used] = 0;
#ifdef MU_WITH_ISOLATED
            /* A failed transfer closes inference. A settled candidate can
             * still reach independent review and explicit export. */
            if (transport_failed && *line == '@') goto failed;
            if (*line == '@' && requests) {
                if (!infer(fd, &http, line + 1, policy, &transport_failed)) goto failed;
                used = 0;
                continue;
            }
#endif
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

static int deploy(char **args, const mu_approval_t *policy, size_t requests)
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
    acknowledged = display(pair[0], policy, requests);
    close(pair[0]);
    if (!acknowledged) (void)kill(pid, SIGTERM);
    do { waited = waitpid(pid, &status, 0); } while (waited < 0 && errno == EINTR);
    if (!strcmp(args[3], "isolated") && acknowledged && waited == pid && WIFEXITED(status) && WEXITSTATUS(status) == 1)
        return *policy->cancel ? 130 : 1;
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
        run.activity || run.diff || run.memory.mode != MU_MEMORY_DECISION || t->plan || t->snapshots) goto invalid;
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
        result = *cancel ? 130 : deploy(args, &policy, 0);
    }
    return result;
invalid:
    (void)show("Invalid restricted selection. Require read only or write + exec with explicit deadline. See --help.\n");
    return 2;
}

#ifdef MU_WITH_ISOLATED
int mu_isolated_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    mu_approval_t policy = {.input=stdin, .output=stderr, .cancel=cancel, .timeout_ms=300000};
    const char *base = getenv("MU_ISOLATED_DEPLOYMENT"), *root = ".";
    const char *verify = NULL, *expected = NULL, *followup = NULL;
    char script[4096], *absolute;
    size_t requests = INT64_MAX, next = 4;
    int i = 0, start, offline = 0, preview_index = -1, result, n;
    char **args;
    if (argc > 1 && !strcmp(argv[0], "--deployment")) {
        base = argv[1];
        i = 2;
    }
    start = i;
    for (; i < argc && strcmp(argv[i], "--"); ++i) {
        const char *flag = argv[i];
        if (!strcmp(flag, "--offline") && !offline) { offline = 1; continue; }
        if (!strcmp(flag, "--preview-inputs") && preview_index < 0) { preview_index = i; continue; }
        if (++i == argc) return 2;
        if (!strcmp(flag, "--workspace")) root = argv[i];
        else if (!strcmp(flag, "--on-model-failure") && !followup) {
            followup = argv[i];
            if (!*followup || strlen(followup) > MU_CONTEXT_TASK_CAP) {
                (void)show("Supply a nonempty --on-model-failure instruction within the task limit.\n");
                return 2;
            }
        }
        else if (!strcmp(flag, "--verify") && !verify) verify = argv[i];
        else if (!strcmp(flag, "--expected") && !expected) expected = argv[i];
        else if (!strcmp(flag, "--requests")) {
            if (!mu_decimal(argv[i], &requests) || !requests || requests > INT64_MAX) return 2;
        } else if (strcmp(flag, "--path") && strcmp(flag, "--add") && strcmp(flag, "--steps") &&
                   strcmp(flag, "--budget-cny") && strcmp(flag, "--work-seconds") &&
                   strcmp(flag, "--command-timeout-ms") && strcmp(flag, "--max-tokens") &&
                   strcmp(flag, "--output") &&
                   strcmp(flag, "--model") && strcmp(flag, "--provider") && strcmp(flag, "--reasoning-effort"))
            return 2;
    }
    if (argc - i != 2 || !*argv[i+1] || strlen(argv[i+1]) > MU_CONTEXT_TASK_CAP) return 2;
    if ((verify && !*verify) || (expected && !verify)) {
        (void)show("Supply a nonempty --verify command when using --verify or --expected.\n");
        return 2;
    }
    if (expected && strlen(expected) > MU_PROCESS_CAPTURE_CAP) {
        char message[96];
        (void)snprintf(message, sizeof(message), "--expected exceeds the %u-byte stdout limit.\n", MU_PROCESS_CAPTURE_CAP);
        (void)show(message);
        return 2;
    }
    absolute = realpath(root, NULL);
    n = snprintf(script, sizeof(script), "%s/client.py", base ? base : "");
    if (!absolute || !base || *base != '/' || n < 0 || (size_t)n >= sizeof(script) ||
        access(script, R_OK) || !external_controller(script, absolute)) {
        free(absolute);
        (void)show("Isolated deployment unavailable. Select --deployment or MU_ISOLATED_DEPLOYMENT.\n");
        return 1;
    }
    free(absolute);
    /* A zero grant disables the parent's inference channel even if the
     * controller asks for a model call. Apply it after parsing --requests. */
    if (offline || preview_index >= 0) requests = 0;
    if (requests && !mu_http_header_value(getenv("MU_DEEPSEEK_API_KEY"), MU_HTTP_KEY_CAP)) {
        (void)show("MU_DEEPSEEK_API_KEY missing or invalid. No inference sent.\n");
        return 1;
    }
    args = calloc((size_t)(argc - start) + 5, sizeof(*args));
    if (!args) return 1;
    args[0] = "/usr/bin/python3"; args[1] = "-IB"; args[2] = script;
    /* Older controllers may silently consume an unknown option and start
     * a task. Give preview a separate entry they cannot run as a task. */
    args[3] = preview_index >= 0 ? "preview-inputs" : "isolated";
    for (i = start; i < argc; ++i)
        if (i != preview_index) args[next++] = argv[i];
    if (requests && curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) { free(args); return 1; }
    result = *cancel ? 130 : deploy(args, &policy, requests);
    if (requests) curl_global_cleanup();
    free(args);
    return result;
}
#endif
