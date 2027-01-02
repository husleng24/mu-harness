#include "agents.h"
#include "provider.h"
#ifdef MU_WITH_CHAT
#include "models/protocols/chat_completions/chat.h"
#endif

mu_model_measure_fn mu_agent_provider_measurement(const mu_model_adapter_t *model)
{
#ifdef MU_WITH_CHAT
    return mu_chat_measurement(model);
#else
    (void)model;
    return NULL;
#endif
}

static size_t attempts(void *owner) { return mu_provider_report(owner).attempts; }
static void release(void *owner) { mu_provider_close(owner); }

const char *mu_agent_provider_open(const mu_task_options_t *o, mu_agent_model_t *model)
{
    const char *error;
    mu_provider_options_t options = {o->provider, o->model, mu_task_child_policy(),
        o->requests, (uint32_t)o->max_tokens, o->effort, NULL, NULL, 0};
    model->owner = mu_provider_open(&options, &model->adapter, &error);
    if (!model->owner) return error;
    model->attempts = attempts;
    model->release = release;
    return NULL;
}
