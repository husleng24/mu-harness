#define _POSIX_C_SOURCE 200809L
#include "approval.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

#define ARGUMENT_CAP 65536u
#define DISPLAY_POOL 524288u

static int named(const mu_action_t *action, const char *name)
{
    size_t size = strlen(name);
    return action->name.size == size && memcmp(action->name.data, name, size) == 0;
}
mu_host_authorization_t mu_cli_authorize(void *context, const mu_request_t *request)
{
    const mu_approval_t *policy = context;
    const mu_action_t *action = &request->data.action.action;
    mu_host_authorization_t result = MU_HOST_AUTH_ERROR;
    mu_json_t json = {0};
    yyjson_alc allocator;
    void *memory = NULL;
    char *encoded, reply[4] = {0};
    const char *heading;
    size_t size, used = 0;
    uint64_t now, deadline;
    int input, output, original = -1, overflow = 0, complete = 0;
    struct stat a, b;
    struct termios terminal;
    pid_t foreground;
    mu_posix_result_t rc;
    if (policy->cancel != NULL && *policy->cancel) return MU_HOST_AUTH_DENY;
    if (named(action, "read_file")) return MU_HOST_AUTH_ALLOW;
    if (policy->allow_write && named(action, "write_file"))
        heading = "\nProposed write_file (complete replacement requires overwrite=true):\n";
    else if (policy->allow_write && named(action, "edit_file"))
        heading = "\nProposed edit_file (exact old_text -> new_text):\n";
    else if (policy->allow_exec && named(action, "run_process"))
        heading = "\nProposed run_process (NOT a sandbox; commands may access outside the workspace):\n";
    else return MU_HOST_AUTH_DENY;
    if (policy->input == NULL || policy->output == NULL || policy->timeout_ms == 0 || policy->timeout_ms > 3600000)
        return MU_HOST_AUTH_ERROR;
    input = fileno(policy->input); output = fileno(policy->output);
    if (!isatty(input) || !isatty(output)) return errno == ENOTTY ? MU_HOST_AUTH_DENY : MU_HOST_AUTH_ERROR;
    if (fstat(input, &a) != 0 || fstat(output, &b) != 0 || tcgetattr(input, &terminal) != 0)
        return MU_HOST_AUTH_ERROR;
    foreground = tcgetpgrp(input);
    if (foreground < 0) return MU_HOST_AUTH_ERROR;
    if (a.st_rdev != b.st_rdev || foreground != getpgrp() || !(terminal.c_lflag & ICANON)) return MU_HOST_AUTH_DENY;
    now = mu_posix_now_ms();
    if (now >= UINT64_MAX - policy->timeout_ms) return MU_HOST_AUTH_ERROR;
    deadline = now + policy->timeout_ms;
    memory = malloc(DISPLAY_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, DISPLAY_POOL) ||
        !mu_json_read(&json, action->arguments.data, action->arguments.size, ARGUMENT_CAP)) goto done;
    encoded = yyjson_write_opts(json.doc, YYJSON_WRITE_PRETTY | YYJSON_WRITE_ESCAPE_UNICODE, &allocator, &size, NULL);
    if (encoded == NULL || size >= DISPLAY_POOL || tcflush(input, TCIFLUSH) != 0) goto done;
    rc = mu_posix_notice(policy->output, heading, deadline, policy->cancel);
    if (rc == MU_POSIX_OK) rc = mu_posix_notice(policy->output, encoded, deadline, policy->cancel);
    if (rc == MU_POSIX_OK) rc = mu_posix_notice(policy->output, "\nType yes to authorize this action only; anything else denies: ", deadline, policy->cancel);
    if (rc != MU_POSIX_OK) {
        if (rc == MU_POSIX_TIMEOUT || rc == MU_POSIX_CANCELLED) result = MU_HOST_AUTH_DENY;
        goto done;
    }
    original = fcntl(input, F_GETFL);
    if (original < 0 || fcntl(input, F_SETFL, original | O_NONBLOCK) != 0) goto done;
    while (!complete) {
        struct pollfd watch = {input, POLLIN, 0};
        char ch;
        ssize_t got;
        if (policy->cancel != NULL && *policy->cancel) break;
        now = mu_posix_now_ms();
        if (now == UINT64_MAX) goto done;
        if (now >= deadline) break;
        if (poll(&watch, 1, (int)(deadline - now > 50 ? 50 : deadline - now)) < 0) {
            if (errno == EINTR) continue;
            goto done;
        }
        if (!watch.revents) continue;
        got = read(input, &ch, 1);
        if (got < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (got < 0) goto done;
        if (got == 0) break;
        if (ch == '\n') complete = 1;
        else if (used < sizeof(reply) - 1) reply[used++] = ch;
        else overflow = 1;
    }
    result = complete && !overflow && !strcmp(reply, "yes") && !(policy->cancel && *policy->cancel)
        ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
done:
    if (original >= 0 && fcntl(input, F_SETFL, original) != 0) result = MU_HOST_AUTH_ERROR;
    mu_json_close(&json); free(memory);
    return result;
}
