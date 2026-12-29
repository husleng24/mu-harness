/* Guest-only headless submission. The trusted supervisor provisions and tears
 * down the dedicated guest, isolates project processes from the client, and
 * enforces the deadline, spending limit and any narrower per-trial grant.
 * This transport has no network access or automatic authorization policy.
 *
 * argv: REQUESTS deepseek-flash TASK MAX_TOKENS. Each invocation gets fresh,
 * exclusive stdin/stdout pipes. Decimal headers end in LF. Read exactly the
 * indicated byte lengths after the header, with no delimiter or terminator.
 * Sequence numbers start at 1 and span all three types of exchange.
 *
 *   N open REQUESTS MAX_TOKENS TASK_BYTES\n<TASK>
 *   N model BODY_BYTES\n<CHAT>
 *   N approve REQUEST MODEL ACTION NAME_BYTES ARG_BYTES\n<NAME><ARGUMENTS>
 *
 * Reply "N yes\n" or "N no\n" to open (initial workspace read and send)
 * and to each action independently. Only the meter may reply to model with
 * "N model REPLY_BYTES\n<CHAT>" after settlement. Keep pipes open through
 * exit. EOF, unsolicited input, an invalid frame or an unknown effect stops
 * this attempt. Collect only the bounded metadata on stderr for diagnostics.
 * Exit zero reports protocol completion and cleanup. Exit 3 reports the
 * session's request budget. Neither reports independent task success.
 */
#define _POSIX_C_SOURCE 200809L
#include "models/protocols/chat_completions/chat.h"
#include "submission.h"
#include <dirent.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { REQUEST_LIMIT = 70, TOKEN_LIMIT = 393216 };

typedef struct {
    size_t limit, seq, posts, replies, allowed, denied;
    int failed, waiting;
} channel_t;

static size_t number(const char *text, size_t maximum)
{
    size_t n = 0;
    if (!*text || *text == '0') return 0;
    while (*text) {
        unsigned digit = (unsigned)(*text++ - '0');
        if (digit > 9 || digit > maximum || n > (maximum - digit) / 10) return 0;
        n = n * 10 + digit;
    }
    return n;
}

static int stopped(void *context)
{
    channel_t *ch = context;
    struct pollfd ports[] = {{STDIN_FILENO, POLLIN, 0}, {STDOUT_FILENO, 0, 0}};
    /* A reply is legal only while one request is outstanding. The Host
     * also polls here after approval and before execution. */
    if (!ch->failed && !ch->waiting && poll(ports, 2, 0) != 0) ch->failed = 1;
    return ch->failed;
}

static void broken_pipe(int sig) { (void)sig; }

/* Use unbuffered I/O: a second, premature approval must not disappear into
 * a FILE read-ahead buffer. The supervisor additionally owns the wall clock. */
static int transfer(int fd, void *dst, const void *src, size_t count, const mu_cancel_t *cancel)
{
    struct pollfd port = {fd, src ? POLLOUT : POLLIN, 0};
    size_t done = 0;
    while (done < count) {
        size_t left = count - done;
        ssize_t n;
        int ready;
        if (cancel && cancel->requested && cancel->requested(cancel->context)) return 0;
        ready = poll(&port, 1, 100);
        if (!ready) continue;
        if (ready < 0 || port.revents != port.events) return 0;
        if (src) {
            /* Keep each write within the POSIX minimum atomic pipe size. */
            n = write(fd, (const unsigned char *)src + done, left < 512 ? left : 512);
        } else n = read(fd, (unsigned char *)dst + done, left);
        if (n <= 0) return 0;
        done += (size_t)n;
    }
    return 1;
}

static int send_frame(channel_t *ch, const char *header, int n, size_t capacity,
                      mu_bytes_t first, mu_bytes_t second, const mu_cancel_t *cancel)
{
    if (stopped(ch) || n <= 0 || (size_t)n >= capacity) return 0;
    ch->waiting = 1;
    return transfer(STDOUT_FILENO, NULL, header, (size_t)n, cancel) &&
        transfer(STDOUT_FILENO, NULL, first.data, first.size, cancel) &&
        transfer(STDOUT_FILENO, NULL, second.data, second.size, cancel);
}

static int reply(channel_t *ch, char *text, size_t capacity, const mu_cancel_t *cancel)
{
    char prefix[32];
    int n = snprintf(prefix, sizeof(prefix), "%zu ", ch->seq);
    size_t i;
    if (n <= 0 || (size_t)n >= sizeof(prefix)) return 0;
    for (i = 0; i < capacity; ++i) {
        if (!transfer(STDIN_FILENO, text+i, NULL, 1, cancel)) return 0;
        if (text[i] == '\n') {
            if (i <= (size_t)n || memcmp(prefix, text, (size_t)n)) return 0;
            text[i] = 0;
            memmove(text, text+n, i+1-(size_t)n);
            return 1;
        }
        if (text[i] < ' ' || text[i] > '~') return 0;
    }
    return 0;
}

static mu_host_authorization_t confirm(channel_t *ch, const char *header, int n, size_t capacity,
                                        mu_bytes_t first, mu_bytes_t second)
{
    char answer[32];
    if (send_frame(ch, header, n, capacity, first, second, NULL) &&
        reply(ch, answer, sizeof(answer), NULL)) {
        ch->waiting = 0;
        if (!stopped(ch)) {
            if (!strcmp(answer, "yes")) return MU_HOST_AUTH_ALLOW;
            if (!strcmp(answer, "no")) return MU_HOST_AUTH_DENY;
        }
    }
    ch->failed = 1;
    return MU_HOST_AUTH_ERROR;
}

static mu_host_authorization_t authorize(void *context, const mu_request_t *r)
{
    channel_t *ch = context;
    const mu_action_t *a = &r->data.action.action;
    char header[160];
    if (ch->failed) return MU_HOST_AUTH_ERROR;
    int n = snprintf(header, sizeof(header), "%zu approve %zu %zu %zu %zu %zu\n",
        ++ch->seq, r->id, r->data.action.model_request_id, a->id, a->name.size, a->arguments.size);
    mu_host_authorization_t vote = confirm(ch, header, n, sizeof(header), a->name, a->arguments);
    if (vote == MU_HOST_AUTH_ALLOW) ++ch->allowed;
    if (vote == MU_HOST_AUTH_DENY) ++ch->denied;
    return vote;
}

static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel,
                             char *response, size_t capacity, size_t *size, long *status)
{
    channel_t *ch = context;
    char header[64], answer[64];
    mu_bytes_t data = {(const unsigned char *)body, strlen(body)};
    size_t length;
    int n;
    if (ch->failed) return MU_HTTP_ERROR;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (ch->posts >= ch->limit) { ch->failed = 1; return MU_HTTP_BUDGET; }
    n = snprintf(header, sizeof(header), "%zu model %zu\n", ++ch->seq, data.size);
    if (!data.size || data.size > MU_CHAT_JSON_CAP ||
        !send_frame(ch, header, n, sizeof(header), data, (mu_bytes_t){0}, cancel)) goto fail;
    ++ch->posts;
    if (!reply(ch, answer, sizeof(answer), cancel) || strncmp(answer, "model ", 6)) goto fail;
    length = number(answer + 6, SIZE_MAX);
    if (length > capacity || length > MU_CHAT_WIRE_CAP) {
        ch->failed = 1;
        return MU_HTTP_CAPACITY;
    }
    if (!length || !transfer(STDIN_FILENO, response, NULL, length, cancel) ||
        memchr(response, 0, length)) goto fail;
    ch->waiting = 0;
    if (stopped(ch)) goto fail;
    ++ch->replies;
    *size = length;
    *status = 200;
    return MU_HTTP_OK;
fail:
    ch->failed = 1;
    return MU_HTTP_ERROR;
}

static int guest(void)
{
#ifndef __linux__
    return 0;
#else
    struct stat in, out, shell, broker, marker;
    uid_t uid = getuid();
    char cwd[5], line[4096];
    DIR *net;
    struct dirent *entry;
    FILE *f;
    int loopback = 0, nnp = 0, caps = 0, ok;
    if ((uid != 1000 && uid != 1005) || geteuid() != uid || getgid() != uid ||
        getegid() != uid || getgroups(0, NULL) != 0 || !getcwd(cwd, sizeof(cwd)) || strcmp(cwd, "/src") ||
        fstat(STDIN_FILENO, &in) || fstat(STDOUT_FILENO, &out) ||
        !S_ISFIFO(in.st_mode) || !S_ISFIFO(out.st_mode) || (in.st_dev == out.st_dev && in.st_ino == out.st_ino) ||
        lstat("/privileged", &marker) || marker.st_uid || !S_ISREG(marker.st_mode) ||
        !access("/driver-private/marker", R_OK)) return 0;
    /* Never send a project command to the guest distribution's own shell.
     * The supervisor binds the approved project endpoint before launch. */
    if (stat("/bin/bash", &shell) || lstat("/proof-shell", &broker) || !S_ISREG(broker.st_mode) ||
        broker.st_uid || (broker.st_mode & 0022) || shell.st_dev != broker.st_dev ||
        shell.st_ino != broker.st_ino) return 0;
    f = fopen("/suite", "r");
    if (!f) return 0;
    ok = fgets(line, sizeof(line), f) && !strcmp(line, "r41\n") && fgetc(f) == EOF && !ferror(f);
    if (fclose(f) || !ok) return 0;
    f = fopen("/proc/self/cgroup", "r");
    if (!f) return 0;
    ok = fgets(line, sizeof(line), f) && !strcmp(line, "0::/suite\n") && fgetc(f) == EOF && !ferror(f);
    if (fclose(f) || !ok) return 0;
    f = fopen("/proc/cmdline", "r");
    if (!f) return 0;
    ok = 0;
    if (fgets(line, sizeof(line), f) && fgetc(f) == EOF && !ferror(f)) {
        char *state, *word;
        for (word = strtok_r(line, " \n", &state); word; word = strtok_r(NULL, " \n", &state))
            if (!strcmp(word, "rdinit=/init")) ok = 1;
    }
    if (fclose(f) || !ok) return 0;
    f = fopen("/proc/self/status", "r");
    if (!f) return 0;
    while (fgets(line, sizeof(line), f)) {
        if (!strcmp(line, "NoNewPrivs:\t1\n")) nnp = 1;
        if (!strcmp(line, "CapEff:\t0000000000000000\n")) caps = 1;
    }
    ok = !ferror(f) && nnp && caps;
    if (fclose(f) || !ok || !(net = opendir("/sys/class/net"))) return 0;
    errno = 0;
    while ((entry = readdir(net))) {
        if (!strcmp(entry->d_name, "lo")) ++loopback;
        else if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, "..")) ok = 0;
    }
    if (errno) ok = 0;
    return !closedir(net) && ok && loopback == 1;
#endif
}

/* Preserve correlation and terminal facts even when a policy, tool or model
 * fails. Observation status alone is not evidence of project delivery. */
static int inspect(const mu_submission_result_t *r, const channel_t *ch)
{
    const mu_session_result_t *s = &r->session;
    const mu_host_result_t *h = &s->main;
    size_t i;
    if (fprintf(stderr, "SUBMISSION dispatched=%d api=%d ready=%d incomplete=%d cancelled=%d "
        "archive_error=%d pending_unknown=%d check_error=%d settlement_error=%d\n", r->dispatched,
        (int)r->api, r->ready, r->incomplete, r->cancelled, r->archive_error, r->pending_unknown,
        r->check_error != NULL, r->settlement != NULL) < 0 || !r->dispatched || r->api != MU_OK) return 0;
    if (fprintf(stderr, "SESSION error=%d dispatches=%zu summaries=%zu has_main=%d\n",
        (int)s->error, s->main_dispatches, s->summary_dispatches, s->has_main) < 0 || !s->has_main) return 0;
    if (fprintf(stderr, "HOST kind=%d error=%d stage=%d kernel=%d finish=%d request=%zu executed=%d "
        "missing=%d archived=%zu pending=%zu generation=%zu\n", (int)h->kind, (int)h->error,
        (int)h->stage, (int)h->kernel_error, h->has_finish ? (int)h->finish : -1, h->request_id,
        h->tool_executed, h->observation_missing, h->archived_records, h->pending.count,
        h->context_generation) < 0) return 0;
    for (i = 0; i < h->context.count; ++i) {
        const mu_record_t *rec = &h->context.records[i];
        if (rec->kind == MU_RECORD_OBSERVATION) {
            if (fprintf(stderr, "OBS %zu %zu %zu %d %zu\n", rec->request_id,
                rec->data.observation.model_request_id, rec->data.observation.action_id,
                (int)rec->data.observation.status, rec->data.observation.output.size) < 0) return 0;
        } else if (rec->kind == MU_RECORD_DECISION) {
            if (fprintf(stderr, "DECISION %zu %d %zu %s\n", rec->request_id, (int)rec->data.decision.kind,
                rec->data.decision.text.size, rec->data.decision.kind == MU_DECISION_FAILURE ?
                mu_chat_failure_code(rec->data.decision.text) : "-") < 0) return 0;
        }
    }
    return r->ready && s->error == MU_SESSION_OK && !s->summary_dispatches &&
        s->main_dispatches == ch->posts && ch->posts && ch->posts == ch->replies &&
        h->kind == MU_HOST_KERNEL_FINISH && h->has_finish && h->finish == MU_COMPLETED;
}

int main(int argc, char **argv)
{
    channel_t ch = {0};
    mu_submission_policy_t policy = {.context=&ch, .authorize=authorize, .cancel={stopped, &ch}};
    mu_run_options_t options = mu_run_options_defaults();
    mu_task_options_t *t = &options.task;
    mu_submission_t *owner = NULL;
    mu_chat_config_t chat = {0};
    mu_agent_model_t model = {0};
    mu_bytes_t text;
    char header[96];
    const char *stage = "startup";
    int n, closed, budget = 0, ok = 0;
    if (argc != 5 || !(ch.limit = number(argv[1], REQUEST_LIMIT)) ||
        strcmp(argv[2], "deepseek-flash") || !*argv[3] || strlen(argv[3]) > MU_CONTEXT_TASK_CAP ||
        !(t->max_tokens = number(argv[4], TOKEN_LIMIT)) || !guest() ||
        signal(SIGPIPE, broken_pipe) == SIG_ERR) goto end;
    text = (mu_bytes_t){(const unsigned char *)argv[3], strlen(argv[3])};
    n = snprintf(header, sizeof(header), "%zu open %zu %zu %zu\n", ++ch.seq, ch.limit, t->max_tokens, text.size);
    if (confirm(&ch, header, n, sizeof(header), text, (mu_bytes_t){0}) != MU_HOST_AUTH_ALLOW) {
        stage = ch.failed ? "consent_error" : "consent_denied";
        goto end;
    }
    t->provider = "stdio";
    t->model = argv[2];
    t->effort = "high";
    t->text = argv[3];
    t->workspace = "/src";
    t->requests = ch.limit;
    /* Reserve the budget barrier after a final full batch of actions. */
    t->steps = ch.limit * (1 + MU_TASK_ACTIONS) + 1;
    t->allow_read = t->scope.write = t->scope.exec = 1;
    chat.model = t->model;
    chat.reasoning_effort = t->effort;
    chat.max_tokens = (uint32_t)t->max_tokens;
    chat.instructions = mu_submission_instructions(&options);
    chat.post = post;
    chat.transport = &ch;
    model.adapter = mu_chat_model(&chat);
    stage = "open";
    if (mu_submission_open(&options, &policy, &owner)) goto end;
    stage = "run";
    if (mu_submission_run(owner, &model, NULL)) goto end;
    stage = "result";
    const mu_submission_result_t *result = mu_submission_result(owner);
    ok = inspect(result, &ch);
    budget = result->dispatched && result->api == MU_OK && !result->ready &&
        result->session.error == MU_SESSION_BUDGET && result->session.has_main &&
        result->session.main_dispatches == ch.limit && ch.posts == ch.limit && ch.replies == ch.posts;
end:
    closed = !mu_submission_close(&owner) && !owner;
    if (fprintf(stderr, "ATTEMPT stage=%s seq=%zu posts=%zu replies=%zu allowed=%zu denied=%zu "
        "channel_failed=%d closed=%d completed=%d\n", stage, ch.seq, ch.posts, ch.replies,
        ch.allowed, ch.denied, ch.failed, closed, ok && !ch.failed && closed) < 0 || fflush(stderr)) return 1;
    if (ch.failed || !closed) return 1;
    return ok ? 0 : budget ? 3 : 1;
}
