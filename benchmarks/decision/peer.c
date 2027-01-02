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
#include <string.h>

struct mu_provider {
    mu_codex_config_t config;
#ifdef MU_WITH_CHAT
    mu_chat_config_t chat;
#endif
    mu_provider_report_t report;
    size_t limit;
};

/* Each request is a single JSON line. The peer sends one complete SSE event
 * or Chat response line. A missing or oversized result stops the run. */
static mu_http_result_t exchange(void *state, const char *body, const mu_cancel_t *cancel,
                                 char *response, size_t capacity, size_t *size, long *status)
{
    mu_provider_t *p = state;
    size_t n;
    long code = 200;
    (void)cancel;
    if (p->report.attempts >= p->limit) return MU_HTTP_BUDGET;
    p->report.status = 0;
    if (capacity < 3 || capacity > INT_MAX) return MU_HTTP_CAPACITY;
    if (printf("request %s\n", body) < 0 || fflush(stdout) ||
        !fgets(response, (int)capacity - 1, stdin)) {
        ++p->report.attempts;
        return MU_HTTP_ERROR;
    }
    /* Out-of-band controls from the local test driver, never model JSON.
     * Only a proven pre-send interruption consumes no HTTP attempt. */
    if (!p->config.model && !strcmp(response, "!fault unsent\n")) return MU_HTTP_UNSENT;
    ++p->report.attempts;
    if (!p->config.model && !strncmp(response, "!fault ", 7)) {
        if (!strcmp(response, "!fault timeout\n")) return MU_HTTP_TIMEOUT;
        if (!strcmp(response, "!fault incomplete\n")) return MU_HTTP_INCOMPLETE;
        if (!strcmp(response, "!fault incomplete_500\n")) {
            p->report.status = 500;
            return MU_HTTP_INCOMPLETE;
        }
        if (!strcmp(response, "!fault cancelled\n")) return MU_HTTP_CANCELLED;
        if (!strcmp(response, "!fault 500\n")) code = 500;
        else if (!strcmp(response, "!fault 401\n")) code = 401;
        else if (!strcmp(response, "!fault 403\n")) code = 403;
        else if (strcmp(response, "!fault malformed\n")) return MU_HTTP_ERROR;
    }
    n = strlen(response);
    if (!n || response[n-1] != '\n') return MU_HTTP_CAPACITY;
    if (p->config.model) response[n++] = '\n'; /* End the SSE event. */
    response[n] = 0;
    *size = n; *status = p->report.status = code;
    return MU_HTTP_OK;
}

mu_provider_t *mu_provider_open(const mu_provider_options_t *options, mu_model_adapter_t *adapter,
                                const char **error)
{
    mu_provider_t *p = calloc(1, sizeof(*p));
    CHECK(p && (!strcmp(options->model, "local") ||
                (!strcmp(options->name, "deepseek") && !strcmp(options->model, "deepseek-flash"))));
    p->limit = options->requests;
#ifdef MU_WITH_CHAT
    if (!strcmp(options->name, "deepseek")) {
        p->report.failure_code = mu_chat_failure_code;
        p->chat = (mu_chat_config_t){options->model, options->instructions, options->max_tokens ? options->max_tokens : 4096u,
                                    p, exchange, options->reasoning_effort, NULL};
        *adapter = options->native ? mu_chat_native(&p->chat) : mu_chat_model(&p->chat);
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
void mu_provider_close(mu_provider_t *p) { free(p); }

/* Match the CLI's sticky cancellation during a blocked model exchange or
 * terminal approval. The fixtures also use SIGKILL to test crash recovery. */
static volatile sig_atomic_t cancel;
static void stop(int number)
{
    (void)number;
    cancel = 1;
}

int main(int argc, char **argv)
{
    struct sigaction action;
    char *args[18] = {"--model", "local", "--workspace", NULL, "--allow-read", "--activity",
        "--requests", "7", "--steps", "16"};
    int n = 10;
    memset(&action, 0, sizeof(action));
    action.sa_handler = stop;
    CHECK(!sigemptyset(&action.sa_mask) && !sigaction(SIGTERM, &action, NULL));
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
