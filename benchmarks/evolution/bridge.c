/* Experiment-only transport. Both arms use the production run command, Chat
 * adapter, Host and terminal approval. The external parent owns credentials.
 * No HTTP, retries, response repair or private-state logging happens here. */
#define _POSIX_C_SOURCE 200809L
#include "models/protocols/chat_completions/chat.h"
#include "provider.h"
#include "run.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

struct mu_provider {
    mu_chat_config_t chat;
    mu_provider_report_t report;
    size_t limit;
};

static mu_http_result_t exchange(void *state, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    mu_provider_t *p = state;
    struct termios original, raw;
    size_t used = 0;
    int ch, good = 0;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    if (p->report.attempts >= p->limit) return MU_HTTP_BUDGET;
    ++p->report.attempts;
    /* Only the model response is byte-oriented. Restore canonical mode before
     * the production approval code flushes input and displays its challenge. */
    if (tcgetattr(STDIN_FILENO, &original)) return MU_HTTP_ERROR;
    raw = original;
    raw.c_lflag &= (tcflag_t)~(ICANON | ECHO);
    raw.c_cc[VMIN] = 1; raw.c_cc[VTIME] = 0;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &raw)) return MU_HTTP_ERROR;
    if (printf("request %s\n", body) >= 0 && !fflush(stdout)) {
        while ((ch = getchar()) != EOF && ch != 0) {
            if (ch == '\n') { good = used != 0; break; }
            if (used == capacity) break;
            response[used++] = (char)ch;
        }
    }
    if (tcsetattr(STDIN_FILENO, TCSANOW, &original) || !good) return MU_HTTP_ERROR;
    *size = used; *status = p->report.status = 200;
    return MU_HTTP_OK;
}

mu_provider_t *mu_provider_open(const mu_provider_options_t *o, mu_model_adapter_t *adapter,
    const char **error)
{
    mu_provider_t *p;
    *error = "Experiment requires the fixed Flash profile";
    if (strcmp(o->name, "deepseek") || strcmp(o->model, "deepseek-flash") ||
        !o->reasoning_effort || strcmp(o->reasoning_effort, "high") || o->max_tokens != 8192) return NULL;
    p = calloc(1, sizeof(*p));
    if (!p) return NULL;
    p->limit = o->requests;
    p->chat = (mu_chat_config_t){o->model, o->instructions, o->max_tokens, p, exchange, o->reasoning_effort};
    *adapter = mu_chat_model(&p->chat); *error = NULL;
    return p;
}
mu_provider_report_t mu_provider_report(const mu_provider_t *p) { return p->report; }
void mu_provider_close(mu_provider_t *p) { free(p); }
int main(int argc, char **argv)
{
    volatile sig_atomic_t cancel = 0;
    if (argc < 2 || strcmp(argv[1], "run")) return 2;
    return mu_run_command(argc - 2, argv + 2, &cancel);
}
