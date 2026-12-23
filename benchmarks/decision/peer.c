#define _POSIX_C_SOURCE 200809L
/* Local transport for the optional agent probe. Use the production run command,
 * protocol adapters and registered readers. No network or account lookup. */
#include "check.h"
#include "models/codex/codex.h"
#ifdef MU_WITH_CHAT
#include "models/protocols/chat_completions/chat.h"
#endif
#include "provider.h"
#include "run.h"
#include <limits.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>

struct mu_provider {
    mu_codex_config_t config;
#ifdef MU_WITH_CHAT
    mu_chat_config_t chat;
#endif
    mu_provider_report_t report;
    size_t limit;
    FILE *input;
};

/* Each request is a single JSON line. The peer sends one complete SSE event
 * or Chat response line. A missing or oversized result stops the run. */
static mu_http_result_t exchange(void *state, const char *body, const mu_cancel_t *cancel,
                                 char *response, size_t capacity, size_t *size, long *status)
{
    mu_provider_t *p = state;
    size_t n;
    (void)cancel;
    if (p->report.attempts >= p->limit) return MU_HTTP_BUDGET;
    ++p->report.attempts;
    p->report.status = 0;
    if (capacity < 3 || capacity > INT_MAX) return MU_HTTP_CAPACITY;
    if (printf("request %s\n", body) < 0 || fflush(stdout) ||
        !fgets(response, (int)capacity - 1, p->input)) return MU_HTTP_ERROR;
    n = strlen(response);
    if (!n || response[n-1] != '\n') return MU_HTTP_CAPACITY;
    if (p->config.model) response[n++] = '\n'; /* End the SSE event. */
    response[n] = 0;
    *size = n; *status = p->report.status = 200;
    return MU_HTTP_OK;
}

mu_provider_t *mu_provider_open(const mu_provider_options_t *options, mu_model_adapter_t *adapter,
                                const char **error)
{
    mu_provider_t *p = calloc(1, sizeof(*p));
    CHECK(p && !strcmp(options->model, "local"));
    p->input = stdin;
    if (getenv("MU_PEER_RESPONSE_FD")) {
        const char *value = getenv("MU_PEER_RESPONSE_FD");
        char *end;
        long fd;
        errno = 0;
        fd = strtol(value, &end, 10);
        CHECK(!errno && end != value && !*end && fd >= 3 && fd <= INT_MAX);
        CHECK(!fcntl((int)fd, F_SETFD, FD_CLOEXEC));
        p->input = fdopen((int)fd, "r");
        CHECK(p->input);
    }
    p->limit = options->requests;
#ifdef MU_WITH_CHAT
    if (!strcmp(options->name, "deepseek")) {
        p->chat = (mu_chat_config_t){options->model, options->instructions, options->max_tokens,
                                    p, exchange, options->reasoning_effort};
        *adapter = mu_chat_model(&p->chat);
    } else
#endif
    {
        CHECK(!strcmp(options->name, "codex"));
        p->config = (mu_codex_config_t){options->model, options->instructions, p, exchange, NULL, NULL};
        *adapter = mu_codex_model(&p->config);
    }
    *error = NULL;
    return p;
}

mu_provider_report_t mu_provider_report(const mu_provider_t *p) { return p->report; }
void mu_provider_close(mu_provider_t *p)
{
    if (p && p->input != stdin) CHECK(!fclose(p->input));
    free(p);
}

int main(int argc, char **argv)
{
    volatile sig_atomic_t cancel = 0;
    char *args[18] = {"--model", "local", "--workspace", NULL, "--allow-read", "--activity",
        "--requests", "7", "--steps", "16"};
    int n = 10;
    /* Long runs exercise the real one-shot option parser, including the
     * explicit step budget and optional journal. Only transport is fake. */
    if (argc > 1 && !strcmp(argv[1], "run")) return mu_run_command(argc-2, argv+2, &cancel);
    /* An optional group count uses the existing CLI parser. Keep the old
     * one-group controls and the actual default as separate conditions. */
    CHECK(argc == 4 || argc == 5 || (argc == 6 && !strcmp(argv[2], "decision")));
    if (argc >= 5) args[7] = argv[4];
    args[3] = argv[1];
    if (strcmp(argv[2], "default")) {
        args[n++] = "--memory"; args[n++] = argv[2];
    }
    if (strcmp(argv[2], "default") && strcmp(argv[2], "keep")) {
        args[n++] = "--memory-keep-groups"; args[n++] = argc == 6 ? argv[5] : "1";
        if (strcmp(argv[2], "decision")) {
            CHECK(!strcmp(argv[2], "adaptive") || !strcmp(argv[2], "window"));
            args[n++] = "--memory-trigger-groups"; args[n++] = "2";
        }
    }
    args[n++] = "--"; args[n++] = argv[3];
    return mu_run_command(n, args, &cancel);
}
