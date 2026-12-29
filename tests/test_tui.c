#define _POSIX_C_SOURCE 200809L
#include "tui/worker.h"
#include "tui/demo.h"
#include "tui/editor.h"
#include "task_resources.h"
#include "actions/jobs.h"
#include "check.h"
#ifdef MU_WITH_CODEX
#include "models/codex/codex.h"
#include "shared/json.h"
#endif
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <fcntl.h>
#include <limits.h>
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static int fail_create, timeout_on_wake;
#ifdef __APPLE__
#define __real_pthread_cond_timedwait pthread_cond_timedwait_relative_np
#define __real_pthread_create pthread_create
#endif
int __real_pthread_cond_timedwait(pthread_cond_t *condition, pthread_mutex_t *mutex, const struct timespec *deadline);
int __wrap_pthread_cond_timedwait(pthread_cond_t *condition, pthread_mutex_t *mutex, const struct timespec *deadline)
{
#ifdef __APPLE__
    CHECK(deadline->tv_sec >= 0 && deadline->tv_sec <= 300);
    CHECK(deadline->tv_nsec >= 0 && deadline->tv_nsec < 1000000000L);
    CHECK(deadline->tv_sec < 300 || deadline->tv_nsec == 0);
#endif
    int rc = __real_pthread_cond_timedwait(condition, mutex, deadline);
    /* POSIX permits ETIMEDOUT while a notification/predicate becomes available.
     * The fixture is fixed before thread creation and reset only after join. */
    return rc == 0 && timeout_on_wake ? ETIMEDOUT : rc;
}
int __real_pthread_create(pthread_t *thread, const pthread_attr_t *attributes, void *(*entry)(void *), void *context);
int __wrap_pthread_create(pthread_t *thread, const pthread_attr_t *attributes, void *(*entry)(void *), void *context)
{
    if (fail_create) { fail_create = 0; return EAGAIN; }
    return __real_pthread_create(thread, attributes, entry, context);
}
static int contains(mu_bytes_t span, const char *text)
{
    size_t i, n = strlen(text);
    for (i = 0; i <= span.size && n <= span.size - i; ++i)
        if (memcmp(span.data + i, text, n) == 0) return 1;
    return 0;
}
static void wait_state(mu_tui_worker_t *worker, mu_tui_snapshot_t *view, int approval)
{
    struct timespec delay = {0, 1000000};
    size_t i;
    for (i = 0; i < 5000; ++i) {
        mu_tui_worker_snapshot(worker, view);
        if (view->done || (approval && view->waiting)) return;
        CHECK(nanosleep(&delay, NULL) == 0);
    }
    CHECK(0);
}
static mu_tui_worker_t *start(mu_task_options_t *options, const char *text, size_t id)
{
    const char *error;
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_tui_worker_t *worker;
    options->text = text;
    worker = mu_tui_worker_start(options, &model, id, &error);
    CHECK(worker != NULL && error == NULL); return worker;
}
static void test_worker(const char *workspace)
{
    mu_task_options_t options = {0};
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view)), *saved = calloc(1, sizeof(*saved));
    char path[256];
    size_t i;
    mu_tui_worker_t *worker;
    CHECK(view != NULL && saved != NULL);
    options.workspace = workspace; options.steps = 8; options.requests = 4;
    options.text = "read value";
    {
        const char *error = NULL;
        mu_model_adapter_t model = mu_tui_demo_model();
        CHECK(mu_tui_worker_start(&options, &model, 1, &error) == NULL && error);
    }
    options.allow_read = 1;
    options.command_timeout_ms = 1000; options.scope.write = 1; options.scope.exec = 1;
    CHECK(snprintf(path, sizeof(path), "%s/value", workspace) > 0);
    for (i = 0; i < 2; ++i) {
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        const char *value = i == 0 ? "seven" : "nine";
        CHECK(fd >= 0 && write(fd, value, strlen(value)) == (ssize_t)strlen(value) && close(fd) == 0);
        worker = start(&options, "read value", i + 1);
        /* No consumer acknowledgements: a slow UI cannot stall record delivery. */
        wait_state(worker, view, 0);
        CHECK(view->done && !view->fault && view->result.has_finish && view->result.finish == MU_COMPLETED);
        CHECK(view->committed.count == 5 && view->pending.count == 0);
        CHECK(contains(view->committed.records[3].data.observation.output, value));
        CHECK(contains(view->committed.records[4].data.decision.text, value));
        CHECK(mu_tui_worker_close(worker) == 0);
    }
    CHECK(unlink(path) == 0);
    CHECK(snprintf(path, sizeof(path), "%s/created", workspace) > 0);
    worker = start(&options, "write created actual", 3);
    wait_state(worker, view, 1);
    CHECK(view->waiting && !view->done && view->approval.id == 2 && view->committed.count == 3);
    CHECK(access(path, F_OK) != 0);
    CHECK(mu_tui_worker_steer(worker, 3, "approve") != NULL);
    CHECK(!mu_tui_worker_respond(worker, 2, 2, 1));
    CHECK(!mu_tui_worker_respond(worker, 3, 99, 1));
    mu_tui_worker_snapshot(worker, saved);
    CHECK(mu_tui_worker_respond(worker, 3, 2, 0));
    CHECK(!mu_tui_worker_respond(worker, 3, 2, 1));
    wait_state(worker, view, 0);
    CHECK(view->done && view->result.finish == MU_REFUSED && access(path, F_OK) != 0);
    CHECK(!view->steered_request && mu_tui_worker_steer(worker, 3, "late") != NULL);
    CHECK(contains(saved->approval.data.action.action.arguments, "actual"));
    CHECK(mu_tui_worker_close(worker) == 0);

    worker = start(&options, "write created actual", 4);
    wait_state(worker, view, 1);
    CHECK(view->waiting && !mu_tui_worker_respond(worker, 3, 2, 1));
    CHECK(mu_tui_worker_respond(worker, 4, 2, 1));
    wait_state(worker, view, 0);
    CHECK(view->done && !view->fault && view->result.finish == MU_COMPLETED);
    {
        char text[8] = {0}; int fd = open(path, O_RDONLY);
        CHECK(fd >= 0 && read(fd, text, sizeof(text)) == 6 && strcmp(text, "actual") == 0 && close(fd) == 0);
    }
    CHECK(mu_tui_worker_close(worker) == 0 && unlink(path) == 0);

    worker = start(&options, "write created cancelled", 5);
    wait_state(worker, view, 1); CHECK(view->waiting);
    mu_tui_worker_cancel(worker, 0);
    CHECK(!mu_tui_worker_respond(worker, 5, 2, 1));
    CHECK(mu_tui_worker_steer(worker, 5, "cancelled") != NULL);
    wait_state(worker, view, 0);
    CHECK(view->done && !view->fault && view->result.finish == MU_CANCELLED && access(path, F_OK) != 0);
    CHECK(mu_tui_worker_close(worker) == 0);

    worker = start(&options, "write created failed", 6);
    wait_state(worker, view, 1); CHECK(view->waiting);
    mu_tui_worker_cancel(worker, 1);
    wait_state(worker, view, 0);
    CHECK(view->done && view->fault && view->result.error == MU_HOST_AUTHORIZATION);
    CHECK(!view->result.has_finish && access(path, F_OK) != 0);
    CHECK(mu_tui_worker_close(worker) == 0);

    worker = start(&options, "write created shutdown", 7);
    wait_state(worker, view, 1); CHECK(view->waiting);
    CHECK(mu_tui_worker_close(worker) == 0 && access(path, F_OK) != 0);

    options.steps = 1;
    worker = start(&options, "write created exhausted", 8);
    wait_state(worker, view, 0);
    CHECK(view->done && !view->waiting && view->result.finish == MU_BUDGET_EXHAUSTED);
    CHECK(access(path, F_OK) != 0 && mu_tui_worker_close(worker) == 0);
    options.steps = 8;
    options.scope.write = 0;
    worker = start(&options, "write created disabled", 9);
    wait_state(worker, view, 0);
    CHECK(view->done && !view->waiting && view->result.finish == MU_REFUSED);
    CHECK(access(path, F_OK) != 0 && mu_tui_worker_close(worker) == 0);
    options.scope.write = 1; timeout_on_wake = 1;
    worker = start(&options, "write created expired", 10);
    wait_state(worker, view, 1); CHECK(view->waiting);
    CHECK(mu_tui_worker_respond(worker, 10, 2, 1));
    wait_state(worker, view, 0);
    CHECK(view->done && !view->fault && view->result.finish == MU_REFUSED);
    CHECK(view->error != NULL && strstr(view->error, "timed out") != NULL);
    CHECK(access(path, F_OK) != 0 && mu_tui_worker_close(worker) == 0);
    timeout_on_wake = 0;
    free(view); free(saved);
}
static mu_action_status_t single_status(const mu_tui_snapshot_t *view)
{
    CHECK(view->done && !view->fault && view->committed.count == 5);
    CHECK(view->committed.records[3].kind == MU_RECORD_OBSERVATION);
    CHECK(view->committed.records[4].kind == MU_RECORD_DECISION);
    return view->committed.records[3].data.observation.status;
}

static void test_action_scopes(const char *workspace)
{
    static const char compute[] = "tool bash {\"command\":\"n=$(<value); echo $((n+1)) > computed; cat computed\",\"cwd\":\".\"}";
    mu_task_options_t options = mu_task_options_defaults();
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view));
    mu_tui_worker_t *worker;
    char input[PATH_MAX], output[PATH_MAX], value[4] = {0};
    int fd, allow;
    options.workspace = workspace; options.allow_read = 1;
    CHECK(view && snprintf(input, sizeof(input), "%s/value", workspace) > 0);
    CHECK(snprintf(output, sizeof(output), "%s/computed", workspace) > 0);
    fd = open(input, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && write(fd, "41", 2) == 2 && !close(fd));
    worker = start(&options, "read value", 1);
    wait_state(worker, view, 0);
    CHECK(single_status(view) == MU_ACTION_OK);
    CHECK(contains(view->committed.records[4].data.decision.text, "\"content\":\"41\""));
    CHECK(!mu_tui_worker_close(worker));

    /* The demo's tool form uses the advertised list. Its wait shortcut
     * proposes bash even when absent, exercising the Host's full registry. */
    options.scope.write = 1;
    worker = start(&options, compute, 2);
    wait_state(worker, view, 0);
    CHECK(!view->fault && view->committed.count == 2 && view->committed.records[1].kind == MU_RECORD_DECISION);
    CHECK(contains(view->committed.records[1].data.decision.text, "unavailable"));
    CHECK(!mu_tui_worker_close(worker));
    worker = start(&options, "wait", 3);
    wait_state(worker, view, 1);
    CHECK(single_status(view) == MU_ACTION_DENIED);
    CHECK(!mu_tui_worker_close(worker));
    options.scope.write = 0;
    worker = start(&options, "wait", 4);
    wait_state(worker, view, 1);
    CHECK(single_status(view) == MU_ACTION_ERROR);
    CHECK(!mu_tui_worker_close(worker));

    options.scope.exec = 1;
    worker = start(&options, "tool bash {}", 5);
    wait_state(worker, view, 1);
    CHECK(single_status(view) == MU_ACTION_ERROR);
    CHECK(!mu_tui_worker_close(worker));
    /* Disabling file-edit actions does not isolate an approved script. */
    for (allow = 0; allow <= 1; ++allow) {
        size_t run = allow ? 7u : 6u;
        worker = start(&options, compute, run);
        wait_state(worker, view, 1);
        CHECK(view->waiting && access(output, F_OK) != 0);
        CHECK(mu_tui_worker_respond(worker, run, view->ticket, allow));
        wait_state(worker, view, 0);
        CHECK(single_status(view) == (allow ? MU_ACTION_OK : MU_ACTION_DENIED));
        if (allow) CHECK(contains(view->committed.records[4].data.decision.text, "\"stdout\":\"42\\n\""));
        else CHECK(access(output, F_OK) != 0);
        CHECK(!mu_tui_worker_close(worker));
    }
    fd = open(output, O_RDONLY);
    CHECK(fd >= 0 && read(fd, value, sizeof(value)) == 3 && !close(fd) && !strcmp(value, "42\n"));
    CHECK(!unlink(input) && !unlink(output));
    free(view);
}

typedef struct { int fail_close, closes; } cleanup_t;
static int cleanup_open(void *configuration, void **state)
{
    sigset_t mask;
    /* Check the actual worker mask, not just the creator's restored mask. */
    CHECK(pthread_sigmask(SIG_SETMASK, NULL, &mask) == 0);
    CHECK(sigismember(&mask, SIGINT) == 1 && sigismember(&mask, SIGTERM) == 1);
    CHECK(sigismember(&mask, SIGHUP) == 1 && sigismember(&mask, SIGTSTP) == 1);
    CHECK(sigismember(&mask, SIGWINCH) == 1);
    *state = configuration;
    return 0;
}
static int cleanup_prepare(void *state, const mu_model_input_t *context, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *output)
{
    (void)state; (void)context; (void)tools; (void)count; (void)cancel;
    *output = (mu_model_output_t){0}; output->request_id = request->id; output->decision.kind = MU_DECISION_COMPLETE;
    return 0;
}
static int cleanup_commit(void *state) { (void)state; return 0; }
static void cleanup_discard(void *state) { (void)state; }
static int cleanup_close(void *state) { cleanup_t *f = state; ++f->closes; return f->fail_close; }
static void test_retained_cleanup(const char *workspace)
{
    cleanup_t fixture = {1, 0};
    mu_model_adapter_t model = {&fixture, 0, 0, cleanup_open, cleanup_prepare, cleanup_commit, cleanup_discard, cleanup_close};
    sigset_t hup, before, after;
    mu_task_options_t options = {0};
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view));
    mu_tui_worker_t *worker;
    const char *error;
    CHECK(view != NULL);
    options.workspace = workspace; options.allow_read = 1; options.text = "task"; options.steps = 3; options.command_timeout_ms = 1000;
    /* Do not rely on the test runner's inherited SIGHUP mask. */
    CHECK(sigemptyset(&hup) == 0 && sigaddset(&hup, SIGHUP) == 0);
    CHECK(pthread_sigmask(SIG_UNBLOCK, &hup, &before) == 0);
    worker = mu_tui_worker_start(&options, &model, 1, &error); CHECK(worker != NULL);
    CHECK(pthread_sigmask(SIG_SETMASK, NULL, &after) == 0 && sigismember(&after, SIGHUP) == 0);
    CHECK(pthread_sigmask(SIG_SETMASK, &before, NULL) == 0);
    wait_state(worker, view, 0);
    /* A completed Run keeps its native model; cleanup is now session-scoped. */
    CHECK(view->done && !view->fault && view->result.error == MU_HOST_NO_ERROR && fixture.closes == 0);
    CHECK(view->result.has_finish && view->result.finish == MU_COMPLETED);
    CHECK(view->result.unclosed_model == NULL);
    CHECK(mu_tui_worker_close(worker) != 0);
    mu_tui_worker_snapshot(worker, view);
    CHECK(view->fault && !view->continuable && fixture.closes == 1);
    fixture.fail_close = 0;
    CHECK(mu_tui_worker_close(worker) == 0 && fixture.closes == 2);
    free(view);
}
typedef struct { mu_action_t action; size_t prepared, text_size; unsigned char text[60000]; } capacity_t;
static int capacity_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *output)
{
    capacity_t *f = state;
    const mu_context_t *context = input->context;
    (void)tools; (void)count; (void)cancel;
    if (f->prepared != 0) {
        const mu_record_t *last = &context->records[context->count - 1];
        CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_OK);
        CHECK(contains(last->data.observation.output, "bounded"));
    }
    ++f->prepared;
    *output = (mu_model_output_t){request->id, {MU_DECISION_ACTIONS, &f->action, 1}, {f->text, f->text_size}, {0}};
    return 0;
}
static int capacity_close(void *state) { (void)state; return 0; }
static void test_mirror_boundaries(const char *workspace)
{
    static const unsigned char arguments[] = "{\"path\":\"value\",\"offset\":0,\"length\":16}";
    capacity_t *fixture = calloc(1, sizeof(*fixture));
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view));
    mu_task_options_t options = {0};
    char path[256];
    size_t i, record_index;
    int fd;
    CHECK(fixture != NULL && view != NULL && snprintf(path, sizeof(path), "%s/value", workspace) > 0);
    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    CHECK(fd >= 0 && write(fd, "bounded", 7) == 7 && close(fd) == 0);
    fixture->action = (mu_action_t){1, {(const unsigned char *)"read_file", 9}, {arguments, sizeof(arguments) - 1}};
    memset(fixture->text, 'x', sizeof(fixture->text));
    options.workspace = workspace; options.allow_read = 1; options.text = "capacity"; options.steps = 128; options.command_timeout_ms = 1000;
    for (i = 0; i < 2; ++i) {
        const char *error;
        mu_model_adapter_t model;
        mu_tui_worker_t *worker;
        fixture->prepared = 0; fixture->text_size = i == 0 ? 0 : sizeof(fixture->text);
        model = (mu_model_adapter_t){fixture, 1, fixture->text_size + 9 + sizeof(arguments) - 1,
            cleanup_open, capacity_prepare, cleanup_commit, cleanup_discard, capacity_close};
        worker = mu_tui_worker_start(&options, &model, i + 1, &error); CHECK(worker != NULL);
        wait_state(worker, view, 0);
        CHECK(view->done && !view->fault && !view->result.has_finish && view->result.error == MU_HOST_CAPACITY);
        CHECK(view->result.stage == MU_HOST_STAGE_MODEL && view->pending.count == 0);
        CHECK(fixture->prepared == (i == 0 ? 42u : 8u));
        CHECK(view->committed.count == 1 + 3 * fixture->prepared);
        for (record_index = 1; record_index < view->committed.count; record_index += 3) {
            mu_bytes_t text = view->committed.records[record_index].data.decision.text;
            CHECK(text.size == fixture->text_size);
            if (text.size != 0) CHECK(memcmp(text.data, fixture->text, text.size) == 0);
        }
        CHECK(mu_tui_worker_close(worker) == 0);
    }
    CHECK(unlink(path) == 0); free(fixture); free(view);
}
static void test_start_failure(const char *workspace)
{
    mu_task_options_t options = {0};
    mu_model_adapter_t model = mu_tui_demo_model();
    const char *error;
    sigset_t before, after;
    options.workspace = workspace; options.allow_read = 1; options.text = "read value"; options.steps = 8;
    CHECK(pthread_sigmask(SIG_SETMASK, NULL, &before) == 0);
    fail_create = 1;
    CHECK(mu_tui_worker_start(&options, &model, 1, &error) == NULL && error != NULL && !fail_create);
    CHECK(pthread_sigmask(SIG_SETMASK, NULL, &after) == 0);
    CHECK(sigismember(&before, SIGINT) == sigismember(&after, SIGINT));
    CHECK(sigismember(&before, SIGTERM) == sigismember(&after, SIGTERM));
    CHECK(sigismember(&before, SIGWINCH) == sigismember(&after, SIGWINCH));
    CHECK(sigismember(&before, SIGHUP) == sigismember(&after, SIGHUP));
    CHECK(sigismember(&before, SIGTSTP) == sigismember(&after, SIGTSTP));
}
#ifdef MU_WITH_CODEX
static mu_http_result_t native_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    static const char call[] = "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r1\",\"status\":\"completed\",\"output\":[{\"type\":\"function_call\",\"id\":\"item\",\"call_id\":\"native\",\"status\":\"completed\",\"name\":\"read_file\",\"arguments\":\"{\\\"path\\\":\\\"value\\\",\\\"offset\\\":0,\\\"length\\\":4096}\"}]}}\n\n";
    size_t *posts = context, i;
    (void)cancel;
    if ((*posts)++ == 0) {
        *size = sizeof(call) - 1; CHECK(*size <= capacity); memcpy(response, call, *size);
    } else {
        mu_json_t request = {0}, outer = {0}, inner = {0};
        yyjson_val *items;
        const char *encoded = NULL, *value;
        char *end;
        long number;
        int n;
        CHECK(mu_json_read(&request, body, strlen(body), 40000));
        items = yyjson_obj_get(yyjson_doc_get_root(request.doc), "input");
        for (i = 0; i < yyjson_arr_size(items); ++i) {
            yyjson_val *item = yyjson_arr_get(items, i);
            if (yyjson_equals_str(yyjson_obj_get(item, "type"), "function_call_output"))
                encoded = mu_json_string(yyjson_obj_get(item, "output"));
        }
        CHECK(encoded != NULL && mu_json_read(&outer, encoded, strlen(encoded), 40000));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "status"), "ok"));
        encoded = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(outer.doc), "output"));
        CHECK(encoded != NULL && mu_json_read(&inner, encoded, strlen(encoded), 40000));
        value = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(inner.doc), "content"));
        CHECK(value != NULL); number = strtol(value, &end, 10); CHECK(*end == 0 && number >= 0 && number < 100);
        n = snprintf(response, capacity, "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r2\",\"status\":\"completed\",\"output\":[{\"type\":\"message\",\"id\":\"answer\",\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"output_text\",\"text\":\"%ld\"}]}]}}\n\n", number + 1);
        CHECK(n > 0 && (size_t)n < capacity); *size = (size_t)n;
        mu_json_close(&inner); mu_json_close(&outer); mu_json_close(&request);
    }
    *status = 200; return MU_HTTP_OK;
}
static void test_native_worker(const char *workspace)
{
    mu_task_options_t options = {0};
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view));
    size_t i;
    char path[256];
    CHECK(view != NULL && snprintf(path, sizeof(path), "%s/value", workspace) > 0);
    options.workspace = workspace; options.allow_read = 1; options.text = "Read value and add one"; options.steps = 3; options.command_timeout_ms = 1000;
    for (i = 0; i < 2; ++i) {
        size_t posts = 0;
        const char *error;
        mu_codex_config_t native = {"fixture", mu_task_policy(NULL), &posts, native_post, NULL, NULL};
        mu_model_adapter_t model = mu_codex_model(&native);
        mu_tui_worker_t *worker;
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        CHECK(fd >= 0 && write(fd, i == 0 ? "7" : "9", 1) == 1 && close(fd) == 0);
        worker = mu_tui_worker_start(&options, &model, i + 1, &error); CHECK(worker != NULL);
        wait_state(worker, view, 0);
        CHECK(view->done && !view->fault && view->result.has_finish && view->result.finish == MU_COMPLETED);
        CHECK(view->committed.count == 5 && contains(view->committed.records[4].data.decision.text, i == 0 ? "8" : "10"));
        CHECK(mu_tui_worker_close(worker) == 0 && posts == 2);
    }
    CHECK(unlink(path) == 0); free(view);
}
#endif
static size_t no_http(void *meter) { (void)meter; return 0; }
static int fail_before_http(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *output)
{
    (void)state; (void)input; (void)tools; (void)count;
    (void)request; (void)cancel; (void)output;
    return 1;
}
static void test_dispatch_allowance(const char *workspace)
{
    mu_task_options_t options = mu_task_options_defaults();
    mu_host_config_t host = mu_task_host_config(options.steps);
    mu_turn_input_t input = {.text="read absent"};
    mu_host_result_t result;
    mu_receipt_t r = {0};
    const char *error;
    int failed;
    options.workspace = workspace;
    options.allow_read = 1;
    options.requests = 1;
    options.attempts = no_http;
    options.receipt = &r;
    for (failed = 0; failed <= 1; ++failed) {
        mu_model_adapter_t model = mu_tui_demo_model();
        mu_conversation_t *s;
        if (failed) model.prepare = fail_before_http;
        r.budget = (mu_budget_t){.granted=1};
        s = mu_conversation_open(&options, &model, &error);
        CHECK(s);
        CHECK(mu_conversation_run(s, input, &host, &result, &error) == MU_CONVERSATION_RESULT);
        CHECK(r.budget.charged == 1 && r.budget.http == 0 && !mu_budget_left(r.budget));
        CHECK(result.error == (failed ? MU_HOST_ADAPTER : MU_HOST_BUDGET));
        CHECK(!mu_conversation_ready(s) && !mu_conversation_close(s));
    }
}
static int cancel_before_turn(void *context) { (void)context; return 1; }

static void test_stopped_session(const char *workspace)
{
    static const unsigned char command[] = "{\"argv\":[\"sleep\",\"30\"],\"cwd\":\".\",\"pty\":false}";
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_turn_input_t input = {.text="hello"};
    mu_workspace_id_t identity;
    struct stat st;
    int cancel;
    CHECK(!stat(workspace, &st));
    identity = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    for (cancel = 0; cancel <= 1; ++cancel) {
        mu_task_options_t options = mu_task_options_defaults();
        mu_host_config_t config = mu_task_host_config(options.steps);
        mu_host_journal_t invalid = {0};
        mu_task_resources_t resources = {0};
        mu_receipt_t receipt = {0};
        mu_conversation_t *session;
        mu_host_result_t result;
        mu_job_status_t status;
        char job[MU_JOB_HANDLE];
        const char *error;
        size_t count;
        options.workspace = workspace; options.workspace_id = &identity;
        options.allow_read = options.jobs = options.scope.exec = 1;
        options.receipt = &receipt;
        CHECK(!mu_task_resources_bind(&resources, &options, &identity, &options.scope));
        CHECK(!mu_jobs_start(resources.jobs, (mu_bytes_t){command, sizeof(command)-1}, &config.cancel, job));
        session = mu_conversation_open(&options, &model, &error);
        CHECK(session && mu_conversation_run(session, input, &config, &result, &error) == MU_CONVERSATION_RESULT);
        count = mu_conversation_context(session).count;
        CHECK(count && !error && receipt.live == 1 && mu_conversation_ready(session));
        if (cancel) config.cancel.requested = cancel_before_turn;
        else config.journal = &invalid; /* Host sessions reject one-shot journals. */
        CHECK(mu_conversation_run(session, input, &config, &result, &error) ==
              (cancel ? MU_CONVERSATION_CANCELLED : MU_CONVERSATION_ERROR));
        CHECK(error && !mu_conversation_ready(session) && mu_conversation_context(session).count == count);
        CHECK(!receipt.live && strstr(receipt.resources, job) && strstr(receipt.resources, "cleanup=done"));
        CHECK(!mu_jobs_status(resources.jobs, job, &status) && status.done && status.stopped && !status.cleanup);
        CHECK(!mu_conversation_close(session) && !mu_task_resources_close(&resources));
    }
}

static void test_session_worker(const char *workspace)
{
    mu_tui_channel_t channel = {0};
    mu_task_options_t options = mu_task_options_defaults();
    mu_model_adapter_t model = mu_tui_demo_model();
    mu_conversation_t *session;
    mu_tui_snapshot_t *view = calloc(1, sizeof(*view));
    const char *error, *prompts[] = {"write once-a ALPHA", "write once-b BETA", "read once-a"};
    char path[256];
    size_t i;
    options.workspace = workspace; options.allow_read = options.scope.write = 1;
    session = mu_conversation_open(&options, &model, &error); CHECK(session != NULL && view != NULL);
    options.scope.write = 0;
    CHECK(mu_conversation_options(session)->scope.write && !mu_conversation_options(session)->scope.exec);
    CHECK(mu_conversation_context(session).count == 0 && mu_conversation_ready(session));
    for (i = 0; i < 3; ++i) {
        mu_tui_worker_t *worker;
        options.text = prompts[i];
        worker = mu_tui_worker_start_session((mu_turn_input_t){.text = options.text}, session, i + 11, &channel, &error);
        CHECK(worker != NULL);
        if (i < 2) {
            wait_state(worker, view, 1);
            CHECK(view->waiting && view->approval.id == 2);
            CHECK(!mu_tui_worker_respond(worker, i + 10, 2, 1));
            CHECK(mu_tui_worker_respond(worker, i + 11, 2, 1));
        }
        wait_state(worker, view, 0);
        CHECK(view->done && view->continuable && !view->fault && view->result.finish == MU_COMPLETED);
        CHECK(view->committed.count == (i + 1) * 5);
        CHECK(contains(view->committed.records[0].data.user, prompts[0]));
        CHECK(contains(view->committed.records[i * 5].data.user, prompts[i]));
        CHECK(view->committed.records[i * 5 + 3].run_id == i + 1);
        if (i == 2) CHECK(contains(view->committed.records[14].data.decision.text, "ALPHA"));
        CHECK(!mu_tui_worker_start_session((mu_turn_input_t){.text = options.text}, session, 14, &channel, &error));
        CHECK(mu_tui_worker_close(worker) == 0 && mu_conversation_ready(session));
    }
    CHECK(mu_conversation_context(session).count == 15);
    options.text = "read once-a"; fail_create = 1;
    CHECK(mu_tui_worker_start_session((mu_turn_input_t){.text = options.text}, session, 14, &channel, &error) == NULL);
    CHECK(channel.target == NULL);
    mu_tui_stream_append(&channel, 1, (mu_bytes_t){NULL, 0});
    CHECK(channel.target == NULL);
    CHECK(mu_conversation_ready(session) && mu_conversation_context(session).count == 15);
    CHECK(mu_conversation_close(session) == 0);
    for (i = 0; i < 2; ++i) {
        CHECK(snprintf(path, sizeof(path), "%s/once-%c", workspace, i == 0 ? 'a' : 'b') > 0);
        CHECK(unlink(path) == 0);
    }
    free(view);
}
static void test_editor(void)
{
    mu_tui_editor_t *e = calloc(1, sizeof(*e));
    wchar_t *large = calloc(MU_CONTEXT_TASK_CAP, sizeof(wchar_t));
    wchar_t display[256];
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
    size_t i, used = 0;
    static const unsigned char unsafe[] = "text\033]52;c;attack\a\n\xe2\x80\xae\xff";
    CHECK(e != NULL && large != NULL);
    CHECK(mu_tui_editor_insert(e, NULL, 0) && e->length == 0 && e->bytes == 0);
    CHECK(!mu_tui_text(NULL, 0, &used, (mu_bytes_t){NULL, 0}) && used == 0);
    CHECK(mu_tui_text(display, 1, &used, (mu_bytes_t){NULL, 0}) && used == 0 && display[0] == 0);
    CHECK(mu_tui_editor_set(e, "你好\nC"));
    CHECK(e->length == 4 && e->bytes == 8);
    CHECK(mu_tui_editor_key(e, (mu_tui_input_t){MU_KEY_START, 0}));
    CHECK(mu_tui_editor_key(e, (mu_tui_input_t){MU_KEY_RIGHT, 0}));
    mu_tui_editor_delete(e, 1);
    CHECK(mu_tui_editor_utf8(e, encoded) && strcmp(encoded, "好\nC") == 0);
    CHECK(!mu_tui_editor_insert(e, L"\033", 1));
    CHECK(!mu_tui_editor_set(e, "\xff") && e->bytes == 5);
    CHECK(mu_tui_editor_set(e, ""));
    for (i = 0; i < MU_CONTEXT_TASK_CAP; ++i) large[i] = L'a';
    CHECK(mu_tui_editor_insert(e, large, MU_CONTEXT_TASK_CAP));
    CHECK(!mu_tui_editor_insert(e, L"x", 1) && e->length == MU_CONTEXT_TASK_CAP);
    CHECK(mu_tui_editor_utf8(e, encoded) && strlen(encoded) == MU_CONTEXT_TASK_CAP);
    CHECK(mu_tui_text(display, 256, &used, (mu_bytes_t){unsafe, sizeof(unsafe) - 1}));
    CHECK(wcschr(display, L'\033') == NULL && wcsstr(display, L"\\x1b") != NULL);
    CHECK(wcsstr(display, L"\\u202e") != NULL && wcsstr(display, L"\\xff") != NULL);
    used = 0; CHECK(!mu_tui_text(display, 2, &used, (mu_bytes_t){unsafe, sizeof(unsafe) - 1}));
    used = 0; CHECK(mu_tui_text(display, 5, &used, (mu_bytes_t){(const unsigned char *)"\033", 1}) && used == 4);
    free(e); free(large);
}
int main(void)
{
#ifdef __APPLE__
    char directory[] = "mu-tui-test-XXXXXX", workspace[PATH_MAX];
    CHECK(setlocale(LC_ALL, "C.UTF-8") != NULL && mkdtemp(directory) && realpath(directory, workspace));
#else
    char workspace[] = "/tmp/mu-tui-test-XXXXXX";
    CHECK(setlocale(LC_ALL, "C.UTF-8") != NULL && mkdtemp(workspace) != NULL);
#endif
    test_editor(); test_worker(workspace); test_retained_cleanup(workspace); test_start_failure(workspace);
    test_mirror_boundaries(workspace); test_session_worker(workspace); test_dispatch_allowance(workspace);
    test_stopped_session(workspace); test_action_scopes(workspace);
#ifdef MU_WITH_CODEX
    test_native_worker(workspace);
#endif
    CHECK(rmdir(workspace) == 0);
    puts("tui: real worker/Host/tool feedback, request authorization, cancellation, retained cleanup, bounded Unicode editor passed");
    return 0;
}
