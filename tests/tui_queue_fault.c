#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <pthread.h>
#include "tui/demo.h"

/* A model is allowed to report a denied observation as a final answer rather
 * than refuse the whole Run. Only replace that decision in this test adapter;
 * approval, file effects, Host history and the actual finish are not mocked. */
mu_model_adapter_t __real_mu_tui_demo_model(void);
mu_model_adapter_t __wrap_mu_tui_demo_model(void);
static int report_denial(void *state, const mu_model_input_t *context, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *output)
{
    mu_model_adapter_t demo = __real_mu_tui_demo_model();
    int rc = demo.prepare(state, context, tools, count, request, cancel, output);
    if (rc == 0 && output->decision.kind == MU_DECISION_REFUSE) output->decision.kind = MU_DECISION_COMPLETE;
    return rc;
}
mu_model_adapter_t __wrap_mu_tui_demo_model(void)
{
    mu_model_adapter_t demo = __real_mu_tui_demo_model();
    demo.prepare = report_denial;
    return demo;
}

/** Fail one follow-up launch without changing the production worker or loop. */
int __real_pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
int __wrap_pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
int __wrap_pthread_create(pthread_t *thread, const pthread_attr_t *attributes, void *(*start)(void *), void *argument)
{
    static unsigned calls;
    if (++calls == 2) return EAGAIN;
    return __real_pthread_create(thread, attributes, start, argument);
}
