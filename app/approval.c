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
int mu_cli_authorize(void *context, const mu_action_t *action)
{
    mu_approval_t *policy = context;
    mu_json_t json = {0};
    yyjson_alc allocator;
    void *memory = NULL;
    char *encoded, reply[4] = {0};
    const char *heading;
    size_t size, used = 0;
    uint64_t now, deadline;
    int input, output, original = -1, approved = 0, overflow = 0, complete = 0;
    struct stat a, b;
    struct termios terminal;
    pid_t foreground;
    mu_posix_result_t rc;
    if (policy->failed || (policy->cancel != NULL && *policy->cancel)) return 0;
    if (named(action, "read_file")) return 1;
    if (named(action, "write_file")) {
        if (!policy->allow_write) return 0;
        heading = "\nProposed write_file (complete replacement requires overwrite=true):\n";
    } else if (named(action, "edit_file")) {
        if (!policy->allow_write) return 0;
        heading = "\nProposed edit_file (exact old_text -> new_text):\n";
    } else if (named(action, "run_process")) {
        if (!policy->allow_exec) return 0;
        heading = "\nProposed run_process (NOT a sandbox; commands may access outside the workspace):\n";
    } else return 0;
    if (policy->input == NULL || policy->output == NULL || policy->timeout_ms == 0 || policy->timeout_ms > 3600000) {
        policy->failed = 1; return 0;
    }
    input = fileno(policy->input); output = fileno(policy->output);
    if (!isatty(input) || !isatty(output)) return 0;
    if (fstat(input, &a) != 0 || fstat(output, &b) != 0 || tcgetattr(input, &terminal) != 0) {
        policy->failed = 1; return 0;
    }
    foreground = tcgetpgrp(input);
    if (foreground < 0) { policy->failed = 1; return 0; }
    if (a.st_rdev != b.st_rdev || foreground != getpgrp() || !(terminal.c_lflag & ICANON)) return 0;
    now = mu_posix_now_ms();
    if (now >= UINT64_MAX - policy->timeout_ms) { policy->failed = 1; return 0; }
    deadline = now + policy->timeout_ms;
    memory = malloc(DISPLAY_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, DISPLAY_POOL) ||
        !mu_json_read(&json, action->arguments.data, action->arguments.size, ARGUMENT_CAP)) { policy->failed = 1; goto done; }
    encoded = yyjson_write_opts(json.doc, YYJSON_WRITE_PRETTY | YYJSON_WRITE_ESCAPE_UNICODE, &allocator, &size, NULL);
    if (encoded == NULL || size >= DISPLAY_POOL || tcflush(input, TCIFLUSH) != 0) { policy->failed = 1; goto done; }
    rc = mu_posix_notice(policy->output, heading, deadline, policy->cancel);
    if (rc == MU_POSIX_OK) rc = mu_posix_notice(policy->output, encoded, deadline, policy->cancel);
    if (rc == MU_POSIX_OK) rc = mu_posix_notice(policy->output, "\nType yes to authorize this action only; anything else denies: ", deadline, policy->cancel);
    if (rc != MU_POSIX_OK) { if (rc == MU_POSIX_IO) policy->failed = 1; goto done; }
    original = fcntl(input, F_GETFL);
    if (original < 0 || fcntl(input, F_SETFL, original | O_NONBLOCK) != 0) { policy->failed = 1; goto done; }
    while (!complete) {
        struct pollfd watch = {input, POLLIN, 0};
        char ch;
        ssize_t got;
        if (policy->cancel != NULL && *policy->cancel) break;
        now = mu_posix_now_ms();
        if (now == UINT64_MAX) { policy->failed = 1; break; }
        if (now >= deadline) break;
        if (poll(&watch, 1, (int)(deadline - now > 50 ? 50 : deadline - now)) < 0) {
            if (errno == EINTR) continue;
            policy->failed = 1; break;
        }
        if (!watch.revents) continue;
        got = read(input, &ch, 1);
        if (got < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (got < 0) { policy->failed = 1; break; }
        if (got == 0) break;
        if (ch == '\n') complete = 1;
        else if (used < sizeof(reply) - 1) reply[used++] = ch;
        else overflow = 1;
    }
    approved = complete && !overflow && strcmp(reply, "yes") == 0;
done:
    if (original >= 0 && fcntl(input, F_SETFL, original) != 0) policy->failed = 1;
    mu_json_close(&json); free(memory);
    return approved && !policy->failed && !(policy->cancel != NULL && *policy->cancel);
}
