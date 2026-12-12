#define _POSIX_C_SOURCE 200809L
#include "worker.h"
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct mu_tui_worker {
    pthread_t thread;
    pthread_mutex_t mutex;
    pthread_cond_t wake;
    int joined, responded, allow;
    mu_task_options_t options;
    mu_conversation_t *session;
    int owns_session;
    char prompt[MU_CONTEXT_TASK_CAP + 1u];
    mu_tui_snapshot_t view;
    mu_record_t records[MU_TASK_RECORDS];
    unsigned char bytes[MU_TASK_BYTES];
    size_t count, used;
};
/* These operations on live, non-robust, correctly owned primitives cannot fail
 * recoverably. Continuing after an invariant violation would introduce races. */
static void sync_ok(int rc) { if (rc != 0) abort(); }
static void lock(mu_tui_worker_t *w) { sync_ok(pthread_mutex_lock(&w->mutex)); }
static void unlock(mu_tui_worker_t *w) { sync_ok(pthread_mutex_unlock(&w->mutex)); }
static int is_name(mu_bytes_t name, const char *text)
{
    return name.size == strlen(text) && memcmp(name.data, text, name.size) == 0;
}
static mu_bytes_t copy_bytes(mu_tui_worker_t *w, mu_bytes_t bytes)
{
    mu_bytes_t result = {NULL, bytes.size};
    if (bytes.size) {
        result.data = w->bytes + w->used;
        memcpy(w->bytes + w->used, bytes.data, bytes.size); w->used += bytes.size;
    }
    return result;
}
static int append(mu_tui_worker_t *w, const mu_context_t *records)
{
    size_t i, needed = 0;
    if (records->count > MU_TASK_RECORDS - w->count) return 0;
    for (i = 0; i < records->count; ++i) {
        const mu_record_t *r = &records->records[i];
        size_t n;
        if (r->kind == MU_RECORD_USER) n = r->data.user.size;
        else if (r->kind == MU_RECORD_DECISION) n = r->data.decision.text.size;
        else if (r->kind == MU_RECORD_OBSERVATION) n = r->data.observation.output.size;
        else if (r->kind == MU_RECORD_ACTION) {
            if (r->data.action.name.size > MU_TASK_BYTES || r->data.action.arguments.size > MU_TASK_BYTES - r->data.action.name.size) return 0;
            n = r->data.action.name.size + r->data.action.arguments.size;
        } else return 0;
        if (n > MU_TASK_BYTES - needed) return 0;
        needed += n;
    }
    if (needed > MU_TASK_BYTES - w->used) return 0;
    for (i = 0; i < records->count; ++i) {
        mu_record_t *r = &w->records[w->count++];
        *r = records->records[i];
        switch (r->kind) {
        case MU_RECORD_USER: r->data.user = copy_bytes(w, r->data.user); break;
        case MU_RECORD_DECISION: r->data.decision.text = copy_bytes(w, r->data.decision.text); break;
        case MU_RECORD_ACTION:
            r->data.action.name = copy_bytes(w, r->data.action.name);
            r->data.action.arguments = copy_bytes(w, r->data.action.arguments); break;
        case MU_RECORD_OBSERVATION: r->data.observation.output = copy_bytes(w, r->data.observation.output); break;
        }
    }
    return 1;
}
static int observed(void *context, const mu_context_t *records)
{
    mu_tui_worker_t *w = context;
    int rc = 0;
    lock(w);
    if (w->view.fault || !append(w, records)) {
        if (!w->view.fault) w->view.error = "Frontend record delivery failed";
        w->view.fault = 1; rc = 1;
    } else w->view.committed = (mu_context_t){w->records, w->count};
    unlock(w); return rc;
}
static int cancelled(void *context)
{
    mu_tui_worker_t *w = context;
    int result;
    lock(w); result = w->view.cancelled || w->view.fault; unlock(w); return result;
}
static mu_host_authorization_t authorize(void *context, const mu_request_t *request)
{
    mu_tui_worker_t *w = context;
    const mu_action_t *action = &request->data.action.action;
    struct timespec deadline;
    time_t end;
    mu_host_authorization_t result;
    int rc = 0;
    if (is_name(action->name, "read_file")) return MU_HOST_AUTH_ALLOW;
    if (!((w->options.allow_write && (is_name(action->name, "write_file") || is_name(action->name, "edit_file"))) ||
          (w->options.allow_exec && is_name(action->name, "run_process")))) return MU_HOST_AUTH_DENY;
    if (action->name.size > sizeof(w->view.approval_bytes) || action->arguments.size > sizeof(w->view.approval_bytes) - action->name.size ||
        clock_gettime(CLOCK_MONOTONIC, &deadline) != 0) return MU_HOST_AUTH_ERROR;
    if (deadline.tv_sec < 0 || (uintmax_t)deadline.tv_sec > UINTMAX_MAX - 300u) return MU_HOST_AUTH_ERROR;
    end = (time_t)((uintmax_t)deadline.tv_sec + 300u);
    if (end < deadline.tv_sec || (uintmax_t)end != (uintmax_t)deadline.tv_sec + 300u) return MU_HOST_AUTH_ERROR;
    deadline.tv_sec = end;
    lock(w);
    if (w->view.cancelled || w->view.fault) {
        result = w->view.fault ? MU_HOST_AUTH_ERROR : MU_HOST_AUTH_DENY;
        unlock(w); return result;
    }
    w->view.approval = *request;
    memcpy(w->view.approval_bytes, action->name.data, action->name.size);
    memcpy(w->view.approval_bytes + action->name.size, action->arguments.data, action->arguments.size);
    w->view.approval.data.action.action.name.data = w->view.approval_bytes;
    w->view.approval.data.action.action.arguments.data = w->view.approval_bytes + action->name.size;
    w->view.waiting = 1; w->responded = 0;
    while (!w->responded && !w->view.cancelled && !w->view.fault && rc == 0)
        rc = pthread_cond_timedwait(&w->wake, &w->mutex, &deadline);
    if (rc != 0 && rc != ETIMEDOUT) {
        w->view.fault = 1; w->view.error = "Authorization wait failed";
    }
    if (rc == ETIMEDOUT) w->view.error = "Authorization timed out; request denied";
    /* A timed wait may expire while a response is concurrently published.
     * Timeout is authoritative: an accepted UI response is not execution. */
    result = w->view.fault ? MU_HOST_AUTH_ERROR :
        rc == 0 && w->responded && w->allow && !w->view.cancelled ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
    w->view.waiting = 0;
    unlock(w); return result;
}
static void *execute(void *context)
{
    mu_tui_worker_t *w = context;
    mu_host_config_t config = mu_task_host_config(w->options.steps);
    const char *error;
    mu_conversation_result_t outcome;
    mu_host_result_t result;
    const mu_host_result_t *r = &result;
    config.cancel = (mu_cancel_t){cancelled, w};
    config.observe = observed; config.observer_context = w;
    config.authorize_request = authorize; config.authorization_context = w;
    outcome = mu_conversation_run(w->session, w->prompt, &config, &result, &error);
    if (outcome != MU_CONVERSATION_RESULT) {
        lock(w); w->view.error = error;
        w->view.fault = outcome != MU_CONVERSATION_CANCELLED || w->view.fault;
        w->view.done = 1; unlock(w); return NULL;
    }
    if (error != NULL) { lock(w); w->view.fault = 1; w->view.error = error; unlock(w); }
    {
        lock(w);
        w->view.result = *r;
        w->view.result.unclosed_model = NULL; w->view.result.unclosed_tool = NULL;
        if (!append(w, &r->pending)) {
            w->view.fault = 1; w->view.error = "Pending diagnostic delivery failed";
        } else w->view.pending = (mu_context_t){w->records + w->view.committed.count, r->pending.count};
        w->view.result.context = w->view.committed;
        w->view.result.pending = w->view.pending;
        unlock(w);
    }
    lock(w);
    w->view.continuable = mu_conversation_ready(w->session);
    w->view.done = 1; unlock(w); return NULL;
}
mu_tui_worker_t *mu_tui_worker_start_session(const mu_task_options_t *options,
    mu_conversation_t *session, size_t run_id, const char **error)
{
    mu_tui_worker_t *w;
    pthread_condattr_t attributes;
    sigset_t mask, previous;
    int rc;
    *error = "Cannot initialize worker";
    if (options->text == NULL || strlen(options->text) > MU_CONTEXT_TASK_CAP || run_id == 0 ||
        !mu_conversation_ready(session)) return NULL;
    w = calloc(1, sizeof(*w));
    if (w == NULL) return NULL;
    w->options = *options; w->session = session; w->view.run_id = run_id;
    strcpy(w->prompt, options->text); w->options.text = w->prompt;
    {
        mu_context_t prefix = mu_conversation_context(session);
        if (!append(w, &prefix)) { free(w); return NULL; }
        w->view.committed = (mu_context_t){w->records, w->count};
    }
    if (pthread_mutex_init(&w->mutex, NULL) != 0) { free(w); return NULL; }
    if (pthread_condattr_init(&attributes) != 0) goto no_condition;
    rc = pthread_condattr_setclock(&attributes, CLOCK_MONOTONIC);
    if (rc == 0) rc = pthread_cond_init(&w->wake, &attributes);
    sync_ok(pthread_condattr_destroy(&attributes));
    if (rc != 0) goto no_condition;
    /* Only the UI thread handles process interaction signals. It converts them
     * to mutex-protected cancellation; the worker never reads sig_atomic_t. */
    if (sigemptyset(&mask) != 0 || sigaddset(&mask, SIGINT) != 0 || sigaddset(&mask, SIGTERM) != 0 ||
        sigaddset(&mask, SIGHUP) != 0 || sigaddset(&mask, SIGTSTP) != 0 || sigaddset(&mask, SIGWINCH) != 0) goto no_thread;
    if (pthread_sigmask(SIG_BLOCK, &mask, &previous) != 0) goto no_thread;
    rc = pthread_create(&w->thread, NULL, execute, w);
    sync_ok(pthread_sigmask(SIG_SETMASK, &previous, NULL));
    if (rc != 0) goto no_thread;
    *error = NULL; return w;
no_thread:
    sync_ok(pthread_cond_destroy(&w->wake));
no_condition:
    sync_ok(pthread_mutex_destroy(&w->mutex)); free(w); return NULL;
}
mu_tui_worker_t *mu_tui_worker_start(const mu_task_options_t *options,
    const mu_model_adapter_t *model, size_t run_id, const char **error)
{
    mu_conversation_t *session = mu_conversation_open(options, model, error);
    mu_tui_worker_t *w;
    if (session == NULL) return NULL;
    w = mu_tui_worker_start_session(options, session, run_id, error);
    if (w == NULL) (void)mu_conversation_close(session);
    else w->owns_session = 1;
    return w;
}
void mu_tui_worker_snapshot(mu_tui_worker_t *w, mu_tui_snapshot_t *out)
{
    lock(w); *out = w->view;
    out->approval.data.action.action.name.data = out->approval_bytes;
    out->approval.data.action.action.arguments.data = out->approval_bytes + out->approval.data.action.action.name.size;
    unlock(w);
}
int mu_tui_worker_respond(mu_tui_worker_t *w, size_t run_id, size_t request_id, int allow)
{
    int accepted = 0;
    lock(w);
    if (w->view.waiting && !w->responded && !w->view.cancelled && !w->view.fault &&
        run_id == w->view.run_id && request_id == w->view.approval.id) {
        w->responded = 1; w->allow = allow != 0; w->view.waiting = 0;
        sync_ok(pthread_cond_signal(&w->wake)); accepted = 1;
    }
    unlock(w); return accepted;
}
void mu_tui_worker_cancel(mu_tui_worker_t *w, int fault)
{
    lock(w); w->view.cancelled = 1;
    if (fault) { w->view.fault = 1; w->view.error = "Terminal/frontend failed"; }
    sync_ok(pthread_cond_signal(&w->wake)); unlock(w);
}
int mu_tui_worker_close(mu_tui_worker_t *w)
{
    if (w == NULL) return 0;
    if (!w->joined) {
        mu_tui_worker_cancel(w, 0);
        sync_ok(pthread_join(w->thread, NULL)); w->joined = 1;
    }
    if (w->owns_session && mu_conversation_close(w->session) != 0) {
        lock(w); w->view.fault = 1; w->view.continuable = 0;
        w->view.error = "Session cleanup incomplete; owner retained"; unlock(w);
        return 1;
    }
    sync_ok(pthread_cond_destroy(&w->wake)); sync_ok(pthread_mutex_destroy(&w->mutex));
    free(w); return 0;
}
