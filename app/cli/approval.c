#define _POSIX_C_SOURCE 200809L
#include "approval.h"
#include "actions/local_tools.h"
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

static mu_host_authorization_t review(const mu_approval_t *policy, const mu_request_t *request, const char *configuration, const char *note, int repository)
{
    const mu_action_t *action = request ? &request->data.action.action : NULL;
    mu_bytes_t payload = action ? action->arguments :
        (mu_bytes_t){(const unsigned char *)configuration, configuration ? strlen(configuration) : 0};
    mu_host_authorization_t result = MU_HOST_AUTH_ERROR;
    mu_json_t json = {0};
    yyjson_alc allocator;
    void *memory = NULL;
    char *encoded = NULL, reply[4] = {0};
    const char *heading;
    char identity[128], restricted[512];
    int n;
    size_t size, used = 0;
    uint64_t now, deadline;
    int input, output, original = -1, overflow = 0, complete = 0;
    struct stat a, b;
    struct termios terminal;
    pid_t foreground;
    mu_posix_result_t rc;
    if (policy->cancel != NULL && *policy->cancel) return MU_HOST_AUTH_DENY;
    if (repository) heading = "\nRestricted repository approval\n";
    else if (!action && !configuration) heading = policy->isolated_output ?
        "\nReview local delivery (new file only)\n" : "\nReview the selected local worktree operation\n";
    else if (!action) heading = "\nStart local MCP service (system access, no sandbox; tool calls require separate approval):\n";
    else switch (mu_local_request(action->name, policy->scope)) {
    case MU_LOCAL_DELEGATE:
        if (!note) return MU_HOST_AUTH_DENY;
        heading = "\nProposed child task batch (separate grants, child writes require fresh approval):\n";
        break;
    case MU_LOCAL_MCP: heading = "\nProposed MCP call (outgoing parameters, may have external effects):\n"; break;
    case MU_LOCAL_READ: return MU_HOST_AUTH_ALLOW;
    case MU_LOCAL_WRITE:
        heading = "\nProposed write_file (complete replacement requires overwrite=true):\n";
        break;
    case MU_LOCAL_EDIT:
        heading = "\nProposed apply_edits (all exact replacements on one original file):\n";
        break;
    case MU_LOCAL_PROCESS:
        if (policy->isolated_output) {
            n = snprintf(restricted, sizeof(restricted), "\nProposed bash (restricted candidate; only %s writable; "
                "no fork or network; no memory quota; not delivery):\n", policy->isolated_output);
            if (n < 0 || (size_t)n >= sizeof(restricted)) return MU_HOST_AUTH_ERROR;
            heading = restricted;
        } else if (policy->supervised)
            heading = "\nProposed bash (send this isolated check to the trusted supervisor, discard its changes):\n";
        else heading = "\nProposed bash (/bin/bash with pipefail, NOT a sandbox, may access outside the workspace):\n";
        break;
    case MU_LOCAL_START: heading = "\nProposed start_process (background, no sandbox, PTY may echo):\n"; break;
    case MU_LOCAL_INPUT: heading = "\nProposed send_job_input (may execute commands; never include secrets):\n"; break;
    case MU_LOCAL_LOG: heading = "\nProposed read_job (send captured output including possible PTY echo):\n"; break;
    case MU_LOCAL_STOP: heading = "\nProposed stop_job (terminate process group):\n"; break;
    default: return MU_HOST_AUTH_DENY;
    }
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
    if (action || configuration) {
        memory = malloc(DISPLAY_POOL);
        if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, DISPLAY_POOL) ||
            !mu_json_read(&json, payload.data, payload.size, ARGUMENT_CAP)) goto done;
        encoded = yyjson_write_opts(json.doc, YYJSON_WRITE_PRETTY | YYJSON_WRITE_ESCAPE_UNICODE, &allocator, &size, NULL);
        if (encoded == NULL || size >= DISPLAY_POOL) goto done;
    }
    if (tcflush(input, TCIFLUSH) != 0) goto done;
    n = action ? snprintf(identity, sizeof(identity), "request=%zu model=%zu action=%zu\n",
                 request->id, request->data.action.model_request_id, action->id) : 0;
    if (!action) identity[0] = 0;
    if (action && mu_local_request(action->name, policy->scope) == MU_LOCAL_MCP)
        n = snprintf(identity, sizeof(identity), "request=%zu tool=%.*s\n",
            request->id, (int)action->name.size, (const char *)action->name.data);
    if (n < 0 || (size_t)n >= sizeof(identity)) goto done;
    rc = mu_posix_notice(policy->output, heading, deadline, policy->cancel);
    if (rc == MU_POSIX_OK && note) rc = mu_posix_notice(policy->output, note, deadline, policy->cancel);
    if (rc == MU_POSIX_OK) rc = mu_posix_notice(policy->output, identity, deadline, policy->cancel);
    if (rc == MU_POSIX_OK && encoded) rc = mu_posix_notice(policy->output, encoded, deadline, policy->cancel);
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
mu_host_authorization_t mu_cli_authorize(void *context, const mu_request_t *request)
{
    return review(context, request, NULL, NULL, 0);
}
mu_host_authorization_t mu_cli_confirm_agent(void *context, const char *note, const mu_request_t *request)
{
    return review(context, request, NULL, note, 0);
}
mu_host_authorization_t mu_cli_confirm_local(const mu_approval_t *policy, const char *note)
{
    return policy->scope.exec && policy->scope.write && note && *note ?
        review(policy,NULL,NULL,note,0) : MU_HOST_AUTH_DENY;
}
mu_host_authorization_t mu_cli_confirm_service(const mu_approval_t *policy, const char *configuration)
{
    return policy->scope.exec ? review(policy, NULL, configuration, NULL, 0) : MU_HOST_AUTH_DENY;
}

mu_host_authorization_t mu_cli_confirm_repository(const mu_approval_t *policy, const char *note)
{
    return note && *note ? review(policy, NULL, NULL, note, 1) : MU_HOST_AUTH_DENY;
}
