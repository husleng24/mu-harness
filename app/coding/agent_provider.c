#include "agents.h"
#include "provider.h"

static size_t attempts(void *owner) { return mu_provider_report(owner).attempts; }
static void release(void *owner) { mu_provider_close(owner); }

const char *mu_agent_provider_open(const mu_task_options_t *o, mu_agent_model_t *model)
{
    const char *error;
    mu_provider_options_t options = {o->provider, o->model, mu_task_child_policy(),
        o->requests, (uint32_t)o->max_tokens, o->effort, NULL, NULL};
    model->owner = mu_provider_open(&options, &model->adapter, &error);
    if (!model->owner) return error;
    model->attempts = attempts;
    model->release = release;
    return NULL;
}
