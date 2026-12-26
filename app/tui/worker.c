#define _POSIX_C_SOURCE 200809L
#include "worker.h"
#include "shared/image_limits.h"
#include "actions/shell.h"
#include "coding_env.h"
#include "context/skills.h"
#include "workspace/changes.h"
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
    const mu_task_options_t *options;
    mu_conversation_t *session;
    int owns_session;
    mu_tui_channel_t *channel;
    mu_local_scope_t service;
    mu_tui_tree_t *tree;
    mu_shell_t *shell;
    mu_shell_config_t shell_config;
    mu_turn_input_t input;
    mu_task_context_t instruction;
    mu_tui_snapshot_t view;
    mu_record_t records[MU_TASK_RECORDS];
    unsigned char bytes[MU_TASK_BYTES];
    size_t count, used;
    size_t authorized_effect, issued;
    char skill[MU_SKILL_ID];
    char text[];
};
/* These operations on live, non-robust, correctly owned primitives cannot fail
 * recoverably. Continuing after an invariant violation would introduce races. */
static void sync_ok(int rc) { if (rc != 0) abort(); }
static void lock(mu_tui_worker_t *w) { sync_ok(pthread_mutex_lock(&w->mutex)); }
static void unlock(mu_tui_worker_t *w) { sync_ok(pthread_mutex_unlock(&w->mutex)); }
/* A snapshot contains either provisional bytes or the committed decision.
 * A slow renderer may skip intermediate frames without losing any text. */
static void end_preview(mu_tui_snapshot_t *view, size_t committed_id)
{
    if (view->preview_id && view->preview_id != committed_id) view->interrupted = view->preview_id;
    view->preview_id = view->preview_size = 0;
}
void mu_tui_stream_append(void *channel, size_t request_id, mu_bytes_t delta)
{
    mu_tui_worker_t *w = ((mu_tui_channel_t *)channel)->target;
    mu_tui_snapshot_t *view;
    if (!w) return;
    view = &w->view;
    lock(w);
    if (!view->cancelled && !view->fault && view->interrupted != request_id) {
        if (view->preview_id != request_id) end_preview(view, 0);
        view->preview_id = request_id;
        if (!delta.size || delta.size > sizeof(view->preview) - view->preview_size) {
            end_preview(view, 0);
        } else {
            memcpy(view->preview + view->preview_size, delta.data, delta.size);
            view->preview_size += delta.size;
        }
    }
    unlock(w);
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
        if (r->kind == MU_RECORD_USER || r->kind == MU_RECORD_STEERING) n = r->data.user.size;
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
        case MU_RECORD_USER:
        case MU_RECORD_STEERING: r->data.user = copy_bytes(w, r->data.user); break;
        case MU_RECORD_DECISION: r->data.decision.text = copy_bytes(w, r->data.decision.text); break;
        case MU_RECORD_ACTION:
            r->data.action.name = copy_bytes(w, r->data.action.name);
            r->data.action.arguments = copy_bytes(w, r->data.action.arguments); break;
        case MU_RECORD_OBSERVATION: r->data.observation.output = copy_bytes(w, r->data.observation.output); break;
        }
    }
    return 1;
}
static void unresolved(mu_tui_worker_t *w)
{
    mu_receipt_t *receipt = w->options->receipt;
    if (!receipt) return;
    mu_changes_untracked(w->options->scope.changes);
#ifdef MU_WITH_STORE
    if (mu_conversation_recording(w->session)) return;
#endif
    receipt->uncertain = 1;
    receipt->local_run = w->view.run_id;
    receipt->local_request = w->authorized_effect;
}
static int observed(void *context, const mu_context_t *records)
{
    mu_tui_worker_t *w = context;
    int rc = 0;
    lock(w);
    if (w->view.fault || !append(w, records)) {
        if (!w->view.fault) w->view.error = "Frontend record delivery failed";
        w->view.fault = 1; rc = 1;
    } else {
        size_t i;
        w->view.committed = (mu_context_t){w->records, w->count};
        w->view.committed_bytes = w->used;
        for (i = 0; i < records->count; ++i) {
            if (records->records[i].kind == MU_RECORD_DECISION)
                end_preview(&w->view, records->records[i].request_id);
            if (records->records[i].kind == MU_RECORD_STEERING)
                w->view.steered_request = records->records[i].request_id;
            if (records->records[i].kind == MU_RECORD_OBSERVATION &&
                records->records[i].request_id == w->authorized_effect) {
                if (records->records[i].data.observation.status == MU_ACTION_ERROR) unresolved(w);
                w->authorized_effect = 0;
            }
        }
    }
    unlock(w); return rc;
}
static int cancelled(void *context)
{
    mu_tui_worker_t *w = context;
    int result;
    lock(w); result = w->view.cancelled || w->view.fault; unlock(w); return result;
}
static int wait_for_approval(mu_tui_worker_t *w, const struct timespec *deadline)
{
#ifdef __APPLE__
    /* Darwin exposes relative waits only for a monotonic timeout. Keep the
     * original deadline across spurious wakes and unrelated notifications. */
    struct timespec now, left;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0) return EINVAL;
    if (now.tv_sec > deadline->tv_sec ||
        (now.tv_sec == deadline->tv_sec && now.tv_nsec >= deadline->tv_nsec)) return ETIMEDOUT;
    left.tv_sec = deadline->tv_sec - now.tv_sec;
    left.tv_nsec = deadline->tv_nsec - now.tv_nsec;
    if (left.tv_nsec < 0) { --left.tv_sec; left.tv_nsec += 1000000000L; }
    return pthread_cond_timedwait_relative_np(&w->wake, &w->mutex, &left);
#else
    return pthread_cond_timedwait(&w->wake, &w->mutex, deadline);
#endif
}
mu_host_authorization_t mu_tui_confirm_agent(void *context, const char *note, const mu_request_t *request)
{
    mu_tui_worker_t *w = context;
    const mu_action_t *action = &request->data.action.action;
    struct timespec deadline;
    time_t end;
    mu_host_authorization_t result;
    int rc = 0;
    mu_local_operation_t op = mu_local_request(action->name, w->options->scope);
    int child = note && op != MU_LOCAL_DELEGATE;
    if (note && strlen(note) >= sizeof(w->view.approval_note)) return MU_HOST_AUTH_ERROR;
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
    w->view.expands = mu_plan_expands(w->options->approved, op, action->arguments);
    w->view.approval = *request;
    /* Run-local request IDs can coincide in the two children. The UI
     * uses a unique ticket as well as a fresh nonce for every child. */
    w->view.ticket = child ? MU_TASK_RECORDS + ++w->issued : request->id;
    strcpy(w->view.approval_note, note ? note : "");
    memcpy(w->view.approval_bytes, action->name.data, action->name.size);
    memcpy(w->view.approval_bytes + action->name.size, action->arguments.data, action->arguments.size);
    w->view.approval.data.action.action.name.data = w->view.approval_bytes;
    w->view.approval.data.action.action.arguments.data = w->view.approval_bytes + action->name.size;
    w->view.waiting = 1; w->responded = 0;
    while (!w->responded && !w->view.cancelled && !w->view.fault && rc == 0)
        rc = wait_for_approval(w, &deadline);
    if (rc != 0 && rc != ETIMEDOUT) {
        w->view.fault = 1; w->view.error = "Authorization wait failed";
    }
    if (rc == ETIMEDOUT) w->view.error = "Authorization timed out; request denied";
    /* A timed wait may expire while a response is concurrently published.
     * Timeout is authoritative: an accepted UI response is not execution. */
    result = w->view.fault ? MU_HOST_AUTH_ERROR :
        rc == 0 && w->responded && w->allow && !w->view.cancelled ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
    if (result == MU_HOST_AUTH_ALLOW && !child && op != MU_LOCAL_LOG) w->authorized_effect = request->id;
    w->view.waiting = 0;
    unlock(w); return result;
}
static mu_host_authorization_t authorize(void *context, const mu_request_t *request)
{
    mu_tui_worker_t *w = context;
    mu_local_operation_t op = mu_local_request(request->data.action.action.name, w->options->scope);
    if (op == MU_LOCAL_READ) return MU_HOST_AUTH_ALLOW;
    if (op == MU_LOCAL_UNAVAILABLE) return MU_HOST_AUTH_DENY;
    if (op != MU_LOCAL_LOG && w->options->receipt && w->options->receipt->local_request) {
        lock(w); w->view.error = "Inspect /activity and /review before another effect"; unlock(w);
        return MU_HOST_AUTH_DENY;
    }
#ifdef MU_WITH_STORE
    /* An approval cannot resolve an earlier effect. Reject locally before
     * prompting. The journal independently checks the actual dispatch. */
    if (op != MU_LOCAL_LOG) {
        int blocked;
        const char *error = mu_conversation_effects(w->session, &blocked);
        if (error || blocked) {
            lock(w);
            w->view.error = error ? error : "Reconcile pending effects in /sessions before writing or executing";
            unlock(w);
            return error ? MU_HOST_AUTH_ERROR : MU_HOST_AUTH_DENY;
        }
    }
#endif
    if (op == MU_LOCAL_DELEGATE)
        return mu_agents_authorize(w->options->scope.delegate, request);
    return mu_tui_confirm_agent(w, NULL, request);
}
static mu_bytes_t steer(void *context, size_t request_id)
{
    mu_tui_worker_t *w = context;
    const mu_tui_channel_t *channel = w->channel;
    mu_bytes_t input;
    (void)request_id;
    /* Child dispatches count against the task, even when the parent's
     * transport has attempts left. Only take a draft if both allow it. */
    const mu_receipt_t *r = w->options->receipt;
    if ((r && r->budget.granted && !mu_budget_left(r->budget)) ||
        (channel && channel->provider && channel->report(channel->provider).attempts >= w->options->requests))
        return (mu_bytes_t){0};
    /* This lock orders a concurrent offer with the Host boundary. The
     * envelope can only be installed once and lives through the join. */
    lock(w);
    input = w->view.cancelled || w->view.fault ? (mu_bytes_t){0} : w->instruction.input;
    unlock(w);
    return input;
}
static void *execute(void *context)
{
    mu_tui_worker_t *w = context;
    mu_host_config_t config = mu_task_host_config(w->options->steps);
    const char *error;
    mu_conversation_result_t outcome;
    mu_host_result_t result;
    const mu_host_result_t *r = &result;
    config.cancel = (mu_cancel_t){cancelled, w};
    config.observe = observed; config.observer_context = w;
    config.steer = steer; config.steering_context = w;
    config.authorize_request = authorize; config.authorization_context = w;
    outcome = mu_conversation_run(w->session, w->input, &config, &result, &error);
    lock(w);
    if (outcome != MU_CONVERSATION_RESULT) {
        w->view.error = error;
        w->view.fault = outcome != MU_CONVERSATION_CANCELLED || w->view.fault;
    } else {
        if (w->authorized_effect && r->tool_executed && w->authorized_effect == r->request_id) unresolved(w);
        if (error != NULL) { w->view.fault = 1; w->view.error = error; }
        w->view.result = *r;
        w->view.result.unclosed_model = NULL; w->view.result.unclosed_tool = NULL;
        if (!append(w, &r->pending)) {
            w->view.fault = 1; w->view.error = "Pending diagnostic delivery failed";
        } else w->view.pending = (mu_context_t){w->records + w->view.committed.count, r->pending.count};
        w->view.result.context = w->view.committed;
        w->view.result.pending = w->view.pending;
        w->view.continuable = mu_conversation_ready(w->session);
    }
    end_preview(&w->view, 0);
    w->view.done = 1; unlock(w); return NULL;
}
static void *execute_shell(void *context)
{
    mu_tui_worker_t *w = context;
    mu_cancel_t cancel = {cancelled, w};
    mu_bytes_t report = {0};
    const char *error;
    if (w->tree) {
        mu_tui_tree_t *t = w->tree;
        if (t->accepting) {
            error = mu_trees_accept(t->owner,t->changes,&cancel,t->text,sizeof(t->text));
            t->uncertain = mu_trees_uncertain(t->owner);
        } else error = mu_trees_review(t->owner,w->text,&cancel,t->text,sizeof(t->text),&t->pending);
    } else if (w->service.mcp) error = mu_coding_env_start(&w->service, &cancel);
    else error = mu_shell_run(&w->shell_config, w->text, &cancel, &w->shell, &report);
    lock(w);
    w->view.shell = report;
    w->view.execution = mu_shell_facts(w->shell);
    if (error) w->view.error = error;
    w->view.done = 1;
    unlock(w);
    return NULL;
}
static mu_tui_worker_t *start(mu_tui_worker_t *w, void *(*entry)(void *), const char **error)
{
#ifndef __APPLE__
    pthread_condattr_t attributes;
#endif
    sigset_t mask, previous;
    int rc;
    if (pthread_mutex_init(&w->mutex, NULL) != 0) { free(w); return NULL; }
#ifdef __APPLE__
    rc = pthread_cond_init(&w->wake, NULL);
#else
    if (pthread_condattr_init(&attributes) != 0) goto no_condition;
    rc = pthread_condattr_setclock(&attributes, CLOCK_MONOTONIC);
    if (rc == 0) rc = pthread_cond_init(&w->wake, &attributes);
    sync_ok(pthread_condattr_destroy(&attributes));
#endif
    if (rc != 0) goto no_condition;
    /* Only the UI thread handles process interaction signals. It converts them
     * to mutex-protected cancellation; the worker never reads sig_atomic_t. */
    if (sigemptyset(&mask) != 0 || sigaddset(&mask, SIGINT) != 0 || sigaddset(&mask, SIGTERM) != 0 ||
        sigaddset(&mask, SIGHUP) != 0 || sigaddset(&mask, SIGTSTP) != 0 || sigaddset(&mask, SIGWINCH) != 0) goto no_thread;
    if (pthread_sigmask(SIG_BLOCK, &mask, &previous) != 0) goto no_thread;
    rc = pthread_create(&w->thread, NULL, entry, w);
    sync_ok(pthread_sigmask(SIG_SETMASK, &previous, NULL));
    if (rc != 0) goto no_thread;
    *error = NULL; return w;
no_thread:
    sync_ok(pthread_cond_destroy(&w->wake));
no_condition:
    sync_ok(pthread_mutex_destroy(&w->mutex)); free(w); return NULL;
}
mu_tui_worker_t *mu_tui_worker_start_tree(mu_tui_tree_t *tree, const char *args, const char **error)
{
    mu_tui_worker_t *w;
    size_t n = args ? strlen(args) : 0;
    *error = "Cannot start worktree worker";
    if (!tree->owner || n > MU_CONTEXT_TASK_CAP || (!args && !tree->pending)) return NULL;
    w = calloc(1,sizeof(*w)+n+1);
    if (!w) return NULL;
    tree->pending = tree->uncertain = 0;
    tree->accepting = !args;
    w->tree = tree;
    if (args) strcpy(w->text,args);
    return start(w,execute_shell,error);
}
mu_tui_worker_t *mu_tui_worker_start_mcp(const mu_local_scope_t *scope, const char **error)
{
    mu_tui_worker_t *w;
    *error = "Cannot start MCP discovery worker";
    if (!scope->exec || !scope->mcp || !(w = calloc(1, sizeof(*w)))) return NULL;
    w->service = (mu_local_scope_t){.exec=1, .mcp=scope->mcp, .changes=scope->changes};
    return start(w, execute_shell, error);
}
mu_tui_worker_t *mu_tui_worker_start_shell(const mu_tui_setup_t *setup,
    const char *script, const char **error)
{
    mu_tui_worker_t *w;
    size_t length = strlen(script);
    *error = "Cannot start shell worker";
    if (!setup->options.scope.exec || !length || length > MU_CONTEXT_TASK_CAP) return NULL;
    w = calloc(1, sizeof(*w) + length + 1);
    if (!w) return NULL;
    w->shell_config = (mu_shell_config_t){setup->workspace, setup->options.command_timeout_ms, setup->identity};
    strcpy(w->text, script);
    return start(w, execute_shell, error);
}
mu_tui_worker_t *mu_tui_worker_start_session(mu_turn_input_t input,
    mu_conversation_t *session, size_t run_id, mu_tui_channel_t *channel, const char **error)
{
    mu_tui_worker_t *w;
    size_t text = input.text ? strlen(input.text) : 0;
    size_t extra = input.attachment ? strlen(input.attachment) : 0;
    *error = "Cannot initialize worker";
    if ((input.skill && strlen(input.skill) >= MU_SKILL_ID) || !text || text > MU_CONTEXT_TASK_CAP || run_id == 0 || extra > MU_CONTEXT_ATTACHMENT_CAP ||
        (input.png.size && (input.png.size > MU_IMAGE_BYTES || !input.png.data || input.source != MU_INPUT_PLAIN || input.attachment)) ||
        (channel && (channel->target || (channel->provider && !channel->report))) ||
        !mu_conversation_ready(session)) return NULL;
    w = calloc(1, sizeof(*w) + text + extra + 2 + input.png.size);
    if (w == NULL) return NULL;
    w->options = mu_conversation_options(session); w->session = session; w->view.run_id = run_id;
    if (input.skill) w->input.skill = strcpy(w->skill, input.skill);
    w->input.source = input.source; w->input.text = strcpy(w->text, input.text);
    if (input.png.size) {
        void *bytes = memcpy(w->text + text + 1, input.png.data, input.png.size);
        w->input.png = (mu_bytes_t){bytes, input.png.size};
    }
    if (input.attachment) w->input.attachment = strcpy(w->text + text + 1, input.attachment);
    {
        mu_context_t prefix = mu_conversation_context(session);
        if (!append(w, &prefix)) { free(w); return NULL; }
        w->view.committed = (mu_context_t){w->records, w->count};
        w->view.committed_bytes = w->used;
    }
    /* The provider outlives a turn. Only the joined worker's successor can
     * reuse its callback address, even when request IDs restart at one. */
    w->channel = channel;
    if (channel) channel->target = w;
    w = start(w, execute, error);
    if (!w && channel) channel->target = NULL;
    return w;
}
mu_tui_worker_t *mu_tui_worker_start(const mu_task_options_t *options,
    const mu_model_adapter_t *model, size_t run_id, const char **error)
{
    mu_conversation_t *session = mu_conversation_open(options, model, error);
    mu_tui_worker_t *w;
    if (session == NULL) return NULL;
    w = mu_tui_worker_start_session((mu_turn_input_t){.text = options->text}, session, run_id, NULL, error);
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
const char *mu_tui_worker_steer(mu_tui_worker_t *w, size_t run_id, const char *text)
{
    mu_task_context_t instruction;
    const char *error = NULL;
    if (!mu_task_context_steer(text, &instruction)) return "Cannot encode instruction; input retained";
    lock(w);
    if (!w->session || w->view.run_id != run_id || w->view.done || w->view.waiting ||
        w->view.cancelled || w->view.fault) error = "Requires a running task outside approval; input retained";
    else if (w->instruction.input.size) error = "One instruction per Run; input retained";
    else w->instruction = instruction;
    unlock(w);
    if (error) mu_task_context_close(&instruction);
    return error;
}
int mu_tui_worker_respond(mu_tui_worker_t *w, size_t run_id, size_t request_id, int allow)
{
    int accepted = 0;
    lock(w);
    if (w->view.waiting && !w->responded && !w->view.cancelled && !w->view.fault &&
        run_id == w->view.run_id && request_id == w->view.ticket) {
        w->responded = 1; w->allow = allow != 0; w->view.waiting = 0;
        sync_ok(pthread_cond_signal(&w->wake)); accepted = 1;
    }
    unlock(w); return accepted;
}
void mu_tui_worker_cancel(mu_tui_worker_t *w, int fault)
{
    lock(w); w->view.cancelled = 1;
    end_preview(&w->view, 0);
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
    if (mu_shell_close(w->shell)) return 1;
    w->shell = NULL;
    if (w->owns_session && mu_conversation_close(w->session) != 0) {
        lock(w); w->view.fault = 1; w->view.continuable = 0;
        w->view.error = "Session cleanup incomplete; owner retained"; unlock(w);
        return 1;
    }
    sync_ok(pthread_cond_destroy(&w->wake)); sync_ok(pthread_mutex_destroy(&w->mutex));
    if (w->channel) w->channel->target = NULL;
    mu_task_context_close(&w->instruction);
    free(w); return 0;
}
