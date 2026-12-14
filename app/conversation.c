#include "conversation.h"
#include <stdlib.h>

struct mu_conversation {
    mu_task_options_t options;
    mu_host_storage_t storage;
    mu_host_session_t host;
    mu_task_t *retained;
    int failed;
};
mu_conversation_t *mu_conversation_open(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const char **error)
{
    mu_conversation_t *s;
    mu_host_config_t config = mu_task_host_config(options->steps);
    if (!options->allow_read) { *error = "Workspace read/send consent required"; return NULL; }
    *error = "Cannot allocate bounded session storage";
    s = calloc(1, sizeof(*s));
    if (s == NULL) return NULL;
    s->options = *options; s->options.text = NULL;
    if (!mu_task_storage_init(&s->storage, &config.kernel) ||
        mu_host_session_init(&s->host, model, &s->storage) != MU_OK) {
        (void)mu_conversation_close(s); return NULL;
    }
    *error = NULL; return s;
}
const mu_task_options_t *mu_conversation_options(const mu_conversation_t *s) { return &s->options; }
mu_conversation_result_t mu_conversation_run(mu_conversation_t *s, mu_turn_input_t input,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error)
{
    mu_task_t *task = NULL;
    mu_context_result_t opened;
    mu_result_t rc;
    *error = "Session stopped; use /new. No task was replayed";
    if (!mu_conversation_ready(s)) return MU_CONVERSATION_ERROR;
    if (input.source == MU_INPUT_HANDOFF && mu_conversation_context(s).count) {
        s->failed = 1; *error = "Handoff requires a fresh session"; return MU_CONVERSATION_ERROR;
    }
    opened = mu_task_open_turn(&s->options, input, config, &task, error);
    if (opened != MU_CONTEXT_OK) {
        s->failed = 1;
        return opened == MU_CONTEXT_CANCELLED ? MU_CONVERSATION_CANCELLED : MU_CONVERSATION_ERROR;
    }
    rc = mu_task_run_session(task, &s->host, result);
    if (mu_task_close(task) != 0) {
        s->retained = task; s->failed = 1;
        *error = "Session task cleanup incomplete; owner retained";
        return rc == MU_OK ? MU_CONVERSATION_RESULT : MU_CONVERSATION_ERROR;
    }
    if (rc != MU_OK) {
        s->failed = 1; *error = "Session Host API failed"; return MU_CONVERSATION_ERROR;
    }
    *error = NULL; return MU_CONVERSATION_RESULT;
}
int mu_conversation_ready(const mu_conversation_t *s)
{
    return s != NULL && !s->failed && mu_host_session_ready(&s->host);
}
mu_context_t mu_conversation_context(const mu_conversation_t *s)
{
    return mu_host_session_context(s == NULL ? NULL : &s->host);
}
int mu_conversation_close(mu_conversation_t *s)
{
    if (s == NULL) return 0;
    s->failed = 1;
    if (mu_task_close(s->retained) != 0) return 1;
    s->retained = NULL;
    if (mu_host_session_close(&s->host) != 0) return 1;
    mu_task_storage_close(&s->storage);
    free(s);
    return 0;
}
