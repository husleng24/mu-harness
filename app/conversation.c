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
    mu_conversation_t *s = calloc(1, sizeof(*s));
    mu_host_config_t config = mu_task_host_config(options->steps);
    *error = "Cannot allocate bounded session storage";
    if (s == NULL) return NULL;
    s->options = *options; s->options.text = NULL;
    if (mu_storage_size(&config.kernel, &s->storage.kernel_size) != MU_OK) goto failed;
    s->storage.kernel = malloc(s->storage.kernel_size);
    s->storage.records = calloc(MU_TASK_RECORDS, sizeof(*s->storage.records));
    s->storage.record_capacity = MU_TASK_RECORDS;
    s->storage.bytes = malloc(MU_TASK_BYTES); s->storage.byte_capacity = MU_TASK_BYTES;
    if (s->storage.kernel == NULL || s->storage.records == NULL || s->storage.bytes == NULL ||
        mu_host_session_init(&s->host, model, &s->storage) != MU_OK) goto failed;
    *error = NULL; return s;
failed:
    (void)mu_conversation_close(s); return NULL;
}
mu_conversation_result_t mu_conversation_run(mu_conversation_t *s, const char *text,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error)
{
    mu_task_t *task = NULL;
    mu_task_options_t options = s->options;
    mu_context_result_t opened;
    mu_result_t rc;
    *error = "Session stopped; use /new. No task was replayed";
    if (!mu_conversation_ready(s)) return MU_CONVERSATION_ERROR;
    options.text = text;
    opened = mu_task_open_with_storage(&options, config, &s->storage, &task, error);
    if (opened != MU_CONTEXT_OK) {
        s->failed = 1;
        return opened == MU_CONTEXT_CANCELLED ? MU_CONVERSATION_CANCELLED : MU_CONVERSATION_ERROR;
    }
    rc = mu_task_run_session(task, &s->host);
    if (rc == MU_OK) *result = *mu_task_result(task);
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
    free(s->storage.kernel); free(s->storage.records); free(s->storage.bytes); free(s);
    return 0;
}
