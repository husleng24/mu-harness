#define _POSIX_C_SOURCE 200809L
#include "options.h"
#include "decimal.h"
#include "models/protocols/chat_completions/chat.h"
#include "shared/json.h"
#include "shared/escaped.h"
#include "platform/clock.h"
#include "workspace/operations.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* The supervisor authenticates the single connected peer, translates
 * sequence numbers across the VM boundary, and owns teardown on EOF. */
typedef struct {
    size_t seq, posts;
    int failed, isolated, model_allowed, cost_cutoff, action_cutoff, show_steps;
    size_t pending;
    uint64_t work_deadline_ms;
    mu_local_scope_t scope;
    char budget_json[512 + 64]; /* Controller snapshot and local step count. */
    char buffer[MU_CHAT_WIRE_CAP + 64];
} link_t;

static int stopped(void *context) { return ((link_t *)context)->failed; }

/* The controller grants one model turn on publication. This check runs before
 * ATTEMPT and must not perform I/O or charge a model request on refusal. */
static int reserve_model(void *context)
{
    link_t *link = context;
    int granted = link->model_allowed && !link->action_cutoff;
    link->model_allowed = 0;
    return granted;
}

static const char *exchange(link_t *link, const char *kind, const char *json)
{
    char prefix[40], *s = link->buffer;
    size_t len;
    int n;
    if (link->failed || link->seq == SIZE_MAX || !json || strchr(json, '\n')) return NULL;
    link->failed = 1;
    n = snprintf(prefix, sizeof(prefix), "%zu ", ++link->seq);
    if (n <= 0 || (size_t)n >= sizeof(prefix) || printf("%s%s %s\n", prefix, kind, json) < 0 ||
        fflush(stdout) || !fgets(s, sizeof(link->buffer), stdin) || strncmp(prefix, s, (size_t)n)) return NULL;
    s += n;
    len = strlen(s);
    if (!len || s[len - 1] != '\n') return NULL;
    s[len - 1] = 0;
    link->failed = 0;
    return s;
}

static mu_host_authorization_t confirm(link_t *link, const char *kind, const char *json)
{
    const char *answer = exchange(link, kind, json);
    if (answer && !strcmp(answer, "yes")) return MU_HOST_AUTH_ALLOW;
    if (answer && !strcmp(answer, "no")) return MU_HOST_AUTH_DENY;
    link->failed = 1;
    return MU_HOST_AUTH_ERROR;
}

static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel, char *response,
                             size_t capacity, size_t *size, long *status)
{
    link_t *link = context;
    const char *reply;
    if (cancel->requested && cancel->requested(cancel->context)) return MU_HTTP_CANCELLED;
    ++link->posts;
    reply = exchange(link, "model", body);
    if (!reply || (link->isolated && !strcmp(reply, "!transport"))) return MU_HTTP_ERROR;
    if (strlen(reply) > capacity) return MU_HTTP_CAPACITY;
    *size = strlen(reply);
    memcpy(response, reply, *size);
    *status = 200;
    return MU_HTTP_OK;
}

static mu_host_authorization_t authorize(void *context, const mu_request_t *request)
{
    link_t *link = context;
    const mu_action_t *action = &request->data.action.action;
    mu_local_operation_t operation = mu_local_request(action->name, link->scope);
    mu_json_writer_t writer = {0};
    yyjson_mut_val *o;
    const char *line;
    mu_host_authorization_t result = MU_HOST_AUTH_ERROR;
    if (link->action_cutoff) return MU_HOST_AUTH_DENY;
    switch (operation) {
    case MU_LOCAL_READ: return MU_HOST_AUTH_ALLOW;
    case MU_LOCAL_WRITE:
    case MU_LOCAL_EDIT:
    case MU_LOCAL_PROCESS:
    case MU_LOCAL_LOG: break;
    default: return MU_HOST_AUTH_DENY;
    }
    if (!mu_json_writer_open(&writer, 1048576)) goto out;
    o = yyjson_mut_obj(writer.doc);
    if (!o || !yyjson_mut_obj_add_uint(writer.doc, o, "request", request->id) ||
        !yyjson_mut_obj_add_uint(writer.doc, o, "model", request->data.action.model_request_id) ||
        !yyjson_mut_obj_add_uint(writer.doc, o, "action", action->id) ||
        !yyjson_mut_obj_add_strn(writer.doc, o, "name", (const char *)action->name.data, action->name.size) ||
        !yyjson_mut_obj_add_strn(writer.doc, o, "arguments", (const char *)action->arguments.data,
                               action->arguments.size)) goto out;
    line = yyjson_mut_val_write_opts(o, 0, &writer.allocator, NULL, NULL);
    if (line && link->isolated) {
        /* The clocks have unrelated epochs. Charge the whole round trip
         * to the grant, including time spent waiting for the controller. */
        uint64_t start = operation == MU_LOCAL_PROCESS ? mu_posix_now_ms() : 0;
        const char *reply = exchange(link, "begin", line);
        size_t ms;
        if (reply && !strcmp(reply, "time_budget")) {
            link->action_cutoff = 1;
            result = MU_HOST_AUTH_DENY;
        } else if (reply && operation == MU_LOCAL_PROCESS) {
            if (strncmp(reply, "yes ", 4) || !mu_decimal(reply + 4, &ms) ||
                !ms || ms > 180000 || start >= UINT64_MAX - ms) goto out;
            link->work_deadline_ms = start + ms;
            result = MU_HOST_AUTH_ALLOW;
        } else if (reply && !strcmp(reply, "yes")) result = MU_HOST_AUTH_ALLOW;
        if (result != MU_HOST_AUTH_ERROR) link->pending = request->id;
    } else if (line) result = confirm(link, "approve", line);
out:
    mu_json_writer_close(&writer);
    return result;
}

static mu_bytes_t sample(void *context, size_t request)
{
    link_t *link = context;
    char id[32];
    const char *reply;
    int n = snprintf(id, sizeof(id), "%zu", request);
    if (!request || request != link->pending || n <= 0 || (size_t)n >= sizeof(id) ||
        !(reply = exchange(link, "sample", id))) return (mu_bytes_t){0};
    return (mu_bytes_t){(const unsigned char *)reply, strlen(reply)};
}

static int allowance(link_t *link, const char *reply, size_t steps_left)
{
    int n;
    if (!reply) return 1;
    /* Native preflight can measure before reserve_model declines. Never
     * leave the previous turn's snapshot in place on refusal. */
    strcpy(link->budget_json, "{}");
    link->model_allowed = 0;
    link->cost_cutoff = !strcmp(reply, "cost_budget");
    if (link->cost_cutoff || !strcmp(reply, "time_budget")) return 0;
    if (strncmp(reply, "ok {", 4) || reply[4] != '"') return 1;
    if (!steps_left) return 0;
    /* The controller supplies a compact JSON object. Splice in the local
     * allowance before the adapter validates and measures the whole object. */
    n = link->show_steps ?
        snprintf(link->budget_json, sizeof(link->budget_json),
                 "{\"steps_after_this\":%zu,%s", steps_left - 1, reply + 4) :
        snprintf(link->budget_json, sizeof(link->budget_json), "%s", reply + 3);
    if (n < 0 || (size_t)n >= sizeof(link->budget_json)) return 1;
    link->model_allowed = 1;
    return 0;
}

/* The controller sees the prepared sample only with the published observation.
 * Sampling itself cannot acknowledge an uncommitted edit. */
static int observe(void *context, const mu_context_t *records, size_t steps_left)
{
    link_t *link = context;
    const mu_record_t *record = records->records;
    mu_json_writer_t writer = {0};
    yyjson_mut_val *o;
    const char *data, *answer;
    mu_bytes_t output;
    int failed = 1;
    if (!link->pending) {
        /* The original task and read-only batches have no begin/observed
         * pair. Synchronize with the controller without disclosing the read. */
        if (records->count && (record->kind == MU_RECORD_USER ||
            record->kind == MU_RECORD_OBSERVATION) && !link->action_cutoff)
            return allowance(link, exchange(link, "window", "{}"), steps_left);
        return 0;
    }
    if (!records->count || record->kind != MU_RECORD_OBSERVATION ||
        record->request_id != link->pending || !mu_json_writer_open(&writer, 1048576)) return 1;
    output = record->data.observation.output;
    o = yyjson_mut_obj(writer.doc);
    if (!o || !yyjson_mut_obj_add_uint(writer.doc, o, "request", link->pending) ||
        !yyjson_mut_obj_add_bool(writer.doc, o, "ok", record->data.observation.status == MU_ACTION_OK) ||
        !yyjson_mut_obj_add_strn(writer.doc, o, "output", output.size ? (const char *)output.data : "",
                                 output.size)) goto end;
    data = yyjson_mut_val_write_opts(o, 0, &writer.allocator, NULL, NULL);
    answer = data ? exchange(link, "observed", data) : NULL;
    failed = allowance(link, answer, steps_left);
    if (!failed) link->pending = 0;
end:
    mu_json_writer_close(&writer);
    return failed;
}

static int pin(const char *directory, mu_workspace_id_t *id)
{
    int fd = mu_workspace_root(directory, NULL, id);
    return fd >= 0 && !close(fd);
}

static int manifest(mu_repository_config_t *c, yyjson_val *input, mu_repository_input_t *files,
                    mu_repository_path_t *changes)
{
    yyjson_val *sources = yyjson_obj_get(input, "files"), *paths = yyjson_obj_get(input, "changes");
    yyjson_val *build = yyjson_obj_get(input, "build"), *item;
    size_t i, max;
    if (!mu_json_object(input) || !yyjson_is_arr(sources) || !yyjson_is_arr(paths) || !yyjson_is_bool(build))
        return 0;
    c->full_build = yyjson_get_bool(build);
    c->autonomous = yyjson_is_true(yyjson_obj_get(input, "isolated"));
    c->version_bytes = c->full_build ? 0 : 524288;
    c->count = yyjson_arr_size(sources);
    c->transition_count = yyjson_arr_size(paths);
    if (!c->count || c->count > 1024 || c->transition_count > 1024) return 0;
    yyjson_arr_foreach(sources, i, max, item) {
        if (yyjson_arr_size(item) != 2 || !yyjson_is_bool(yyjson_arr_get(item, 1))) return 0;
        files[i].path = mu_json_string(yyjson_arr_get_first(item));
        files[i].editable = yyjson_get_bool(yyjson_arr_get(item, 1));
        if (!files[i].path) return 0;
    }
    yyjson_arr_foreach(paths, i, max, item) {
        yyjson_val *a = yyjson_arr_get_first(item), *b = yyjson_arr_get(item, 1);
        if (yyjson_arr_size(item) != 2) return 0;
        changes[i].before = mu_json_string(a);
        changes[i].after = mu_json_string(b);
        if ((!changes[i].before && !yyjson_is_null(a)) || (!changes[i].after && !yyjson_is_null(b))) return 0;
    }
    c->files = files;
    c->transitions = c->transition_count ? changes : NULL;
    return pin(c->source, &c->source_id) && pin(c->destination, &c->destination_id);
}

static mu_host_authorization_t offer(link_t *link, mu_repository_t *repository, const char *patch)
{
    const mu_repository_path_t *ops;
    size_t i, count = mu_repository_operations(repository, &ops);
    mu_json_writer_t writer = {0};
    yyjson_mut_val *object, *list, *pair;
    const char *data;
    mu_host_authorization_t rc = MU_HOST_AUTH_ERROR;
    if (!count || !mu_json_writer_open(&writer, 4 * 1024 * 1024)) goto end;
    object = yyjson_mut_obj(writer.doc);
    if (!object || !yyjson_mut_obj_add_str(writer.doc, object, "patch", patch)) goto end;
    if (link->isolated && !yyjson_mut_obj_add_bool(writer.doc, object, "verified",
                                                    mu_repository_verified(repository))) goto end;
    list = yyjson_mut_obj_add_arr(writer.doc, object, "operations");
    if (!list) goto end;
    for (i = 0; i < count; ++i) {
        pair = yyjson_mut_arr_add_arr(writer.doc, list);
        if (!pair || !(ops[i].before ? yyjson_mut_arr_add_str(writer.doc, pair, ops[i].before) :
                                      yyjson_mut_arr_add_null(writer.doc, pair)) ||
            !(ops[i].after ? yyjson_mut_arr_add_str(writer.doc, pair, ops[i].after) :
                             yyjson_mut_arr_add_null(writer.doc, pair))) goto end;
    }
    data = yyjson_mut_val_write_opts(object, 0, &writer.allocator, NULL, NULL);
    if (data) rc = confirm(link, "publish", data);
end:
    mu_json_writer_close(&writer);
    return rc;
}

static const char *budget_stop(const link_t *link, const mu_session_result_t *session)
{
    if (session->error != MU_SESSION_BUDGET) return "step_budget";
    if (session->main.error != MU_HOST_BUDGET) return "request_budget";
    return link->cost_cutoff ? "cost_budget" : "time_budget";
}

/* NULL from mu_submission_run means the application dispatched. Report the
 * terminal facts before closing the owner, without copying any private history.
 * The relay carries these bounded diagnostics separately from cleanup. */
static const char *failure(const link_t *link, const mu_submission_result_t *r)
{
    const mu_session_result_t *session = &r->session;
    const mu_host_result_t *host = &session->main;
    if (!r->dispatched) return "not_dispatched";
    if (r->api != MU_OK) {
        fprintf(stderr, "api=%d\n", (int)r->api);
        return "api_failure";
    }
    fprintf(stderr, "session_error=%d dispatches=%zu has_main=%d\n",
            (int)session->error, session->main_dispatches, session->has_main);
    if (session->has_main)
        fprintf(stderr, "host_kind=%d host_error=%d stage=%d kernel_error=%d finish=%d "
                "request=%zu tool_executed=%d observation_missing=%d\n",
                (int)host->kind, (int)host->error, (int)host->stage, (int)host->kernel_error,
                host->has_finish ? (int)host->finish : -1, host->request_id,
                host->tool_executed, host->observation_missing);
    if (session->error == MU_SESSION_BUDGET) {
        if (host->error != MU_HOST_BUDGET) fputs("MU_SESSION_BUDGET request limit reached\n", stderr);
        return budget_stop(link, session);
    }
    if (session->error != MU_SESSION_OK || !session->has_main) return "session_failure";
    if (host->error || !host->has_finish) return "host_failure";
    switch (host->finish) {
    case MU_REFUSED: return "model_refused";
    case MU_CANCELLED: return "cancelled";
    case MU_MODEL_FAILURE:
        if (r->model_failure)
            fprintf(stderr, "model_code=%s\n", mu_chat_failure_code(r->model_failure->data.decision.text));
        return "model_failure";
    case MU_BUDGET_EXHAUSTED: return budget_stop(link, session);
    case MU_CAPACITY_EXHAUSTED: return "capacity_exhausted";
    case MU_RUNTIME_ERROR: return "runtime_error";
    case MU_COMPLETED: return "submission_incomplete";
    }
    return "unknown_finish";
}

/* The controller owns the instruction and the clock. The failed Run has
 * ended. No part of the rejected assistant message crosses this boundary. */
static const char *interruption(link_t *link, const mu_submission_result_t *r)
{
    char notice[192];
    int n = snprintf(notice, sizeof(notice),
        "{\"run\":%zu,\"request\":%zu,\"dispatches\":%zu,\"code\":\"%s\",\"can_continue\":%s}",
        r->run, r->model_failure->request_id, link->posts,
        mu_chat_failure_code(r->model_failure->data.decision.text), r->can_continue ? "true" : "false");
    return n > 0 && (size_t)n < sizeof(notice) ? exchange(link, "model_failure", notice) : NULL;
}

static int report(link_t *link, const mu_submission_result_t *r)
{
    const mu_host_result_t *run = &r->session.main;
    const mu_record_t *last;
    mu_json_writer_t writer = {0};
    yyjson_mut_val *object;
    const char *data, *ack;
    int ok = 0;
    if (r->partial_review) {
        char budget[128];
        int n = snprintf(budget, sizeof(budget), "{\"stop\":\"%s\",\"dispatches\":%zu}",
                         budget_stop(link, &r->session), link->posts);
        if (n < 0 || (size_t)n >= sizeof(budget)) return 0;
        ack = exchange(link, "exhausted", budget);
        return ack && !strcmp(ack, "ok");
    }
    if (!run->context.count) return 0;
    last = &run->context.records[run->context.count - 1];
    if (last->kind != MU_RECORD_DECISION || !mu_json_writer_open(&writer, 1048576)) goto out;
    object = yyjson_mut_obj(writer.doc);
    if (!object || !yyjson_mut_obj_add_strn(writer.doc, object, "answer",
            (const char *)last->data.decision.text.data, last->data.decision.text.size) ||
        !yyjson_mut_obj_add_uint(writer.doc, object, "dispatches", link->posts)) goto out;
    data = yyjson_mut_val_write_opts(object, 0, &writer.allocator, NULL, NULL);
    ack = data ? exchange(link, "answer", data) : NULL;
    ok = ack && !strcmp(ack, "ok");
out:
    mu_json_writer_close(&writer);
    return ok;
}

/* Report the independent check separately from the model's account. */
static int checked(link_t *link, const mu_execution_t *facts, const char *status, uint64_t start)
{
    mu_json_writer_t w = {0};
    yyjson_mut_val *o;
    const char *data, *reply;
    uint64_t end = mu_posix_now_ms();
    char output[2][sizeof(facts->streams[0].bytes) * 4 + 1];
    int ok = 0;
    if (end == UINT64_MAX || end < start || !mu_json_writer_open(&w, 131072)) goto done;
    o = yyjson_mut_obj(w.doc);
    (void)mu_escaped_bytes(facts->streams[0].bytes, facts->streams[0].size, output[0]);
    (void)mu_escaped_bytes(facts->streams[1].bytes, facts->streams[1].size, output[1]);
    if (!o || !yyjson_mut_obj_add_str(w.doc, o, "verification", status) ||
        !yyjson_mut_obj_add_uint(w.doc, o, "review_ms", end - start) ||
        !yyjson_mut_obj_add_bool(w.doc, o, "started", facts->started != 0) ||
        !yyjson_mut_obj_add_int(w.doc, o, "exit_code", facts->code) ||
        !yyjson_mut_obj_add_int(w.doc, o, "signal", facts->signal) ||
        !yyjson_mut_obj_add_bool(w.doc, o, "timed_out", facts->timed_out != 0) ||
        !yyjson_mut_obj_add_bool(w.doc, o, "output_incomplete", facts->incomplete != 0) ||
        !yyjson_mut_obj_add_str(w.doc, o, "stdout", output[0]) ||
        !yyjson_mut_obj_add_str(w.doc, o, "stderr", output[1]) ||
        !yyjson_mut_obj_add_uint(w.doc, o, "stdout_omitted", facts->streams[0].omitted) ||
        !yyjson_mut_obj_add_uint(w.doc, o, "stderr_omitted", facts->streams[1].omitted)) goto done;
    data = yyjson_mut_val_write_opts(o, 0, &w.allocator, NULL, NULL);
    reply = data ? exchange(link, "checked", data) : NULL;
    ok = reply && !strcmp(reply, "ok");
done:
    mu_json_writer_close(&w);
    return ok;
}

static int run(mu_run_options_t *options, link_t *link, yyjson_val *config)
{
    const mu_local_sampler_t sampler = {link, sample};
    mu_submission_policy_t policy = {.context=link, .cancel={stopped, link}, .authorize=authorize};
    mu_submission_t *task = NULL;
    mu_repository_t *review = NULL;
    mu_execution_t facts = {.code=-1};
    mu_chat_config_t chat = {.model=options->task.model, .instructions=mu_submission_instructions(options),
        .max_tokens=(uint32_t)options->task.max_tokens,
        .transport=link, .post=post, .reasoning_effort=options->task.effort,
        .budget_json=link->isolated ? link->budget_json : NULL};
    mu_agent_model_t model = {.adapter=link->isolated ? mu_chat_native(&chat) : mu_chat_model(&chat)};
    yyjson_val *argv = yyjson_obj_get(config, "verify");
    const char *expected = mu_json_string(yyjson_obj_get(config, "expected"));
    const char *followup = mu_json_string(yyjson_obj_get(config, "on_model_failure"));
    const char *args[MU_PROGRAM_ARGS + 1] = {0}, *patch = NULL;
    const char *error = "invalid verification", *outcome = "none", *stop = NULL;
    const mu_submission_result_t *submission;
    size_t i, bytes, count = yyjson_arr_size(argv);
    uint64_t start;
    int result = 1, rejected = 0;
    mu_host_authorization_t approved;
    if (!yyjson_is_arr(argv) || count > MU_PROGRAM_ARGS || !expected) goto out;
    for (i = 0; i < count; ++i)
        if (!(args[i] = mu_json_string(yyjson_arr_get(argv, i)))) goto out;
    /* A manifest can also arrive through a manual deployment. Reject a
     * check the execution environment cannot represent before dispatch. */
    if (count && (strlen(expected) > MU_PROCESS_CAPTURE_CAP || !mu_program_valid(".", args, &bytes))) {
        stop = "invalid_verification";
        goto out;
    }
    if (link->isolated) {
        /* A task funded without a step limit uses the journal's maximum
         * counter. A later Run spends it without turning it into a target. */
        link->show_steps = options->task.steps != INT64_MAX;
        policy.measure = mu_chat_measurement(&model.adapter);
        policy.observe = observe;
        policy.reserve_model = reserve_model;
        options->task.scope.sampler = &sampler;
        options->task.scope.work_deadline_ms = &link->work_deadline_ms;
    }
    error = mu_submission_open(options, &policy, &task);
    if (error) { stop = "submission_rejected"; goto out; }
    for (;;) {
        const char *reply;
        link->scope = mu_submission_result(task)->scope;
        error = mu_submission_run(task, &model, NULL);
        if (error) { stop = "dispatch_rejected"; goto out; }
        submission = mu_submission_result(task);
        if (!submission->ready && !(link->isolated && submission->partial_review)) {
            stop = failure(link, submission);
            goto out;
        }
        if (!submission->model_failure) {
            if (!report(link, submission)) { stop = "answer_failed"; goto out; }
            break;
        }
        /* Preparation can fail before post. Never attribute that diagnostic
         * to an earlier response or use it to authorize a new Run. */
        if (!link->posts || link->posts != submission->receipt->budget.charged || link->pending) {
            stop = failure(link, submission);
            goto out;
        }
        reply = interruption(link, submission);
        if (reply && !strcmp(reply, "review")) break;
        if (!reply || strcmp(reply, "continue") || !followup || !submission->can_continue) {
            stop = "continuation_denied";
            goto out;
        }
        error = mu_submission_continue_repository(task, followup);
        if (error) { stop = "continuation_failed"; goto out; }
        followup = NULL;
    }
    if (!count && !link->isolated) { result = 0; goto out; }
    approved = link->isolated ? MU_HOST_AUTH_ALLOW : confirm(link, "verify", "{}");
    if (approved != MU_HOST_AUTH_ALLOW) {
        outcome = "not_verified";
        stop = approved == MU_HOST_AUTH_DENY ? "verification_declined" : "approval_failed";
        goto out;
    }
    start = mu_posix_now_ms();
    error = mu_submission_review_repository(&task, args, expected, &facts, &patch, &review);
    /* Isolated checks report their verdict below, even on failure. A
     * review error can precede any verifier or occur with none selected. */
    if (error) {
        rejected = link->isolated && mu_repository_candidate_rejected(error);
        stop = link->isolated ? "review_failed" : "verification_failed";
        goto out;
    }
    if (link->isolated) {
        const char *status = !count ? "not_run" : mu_repository_verified(review) ? "passed" : "failed";
        if (!checked(link, &facts, status, start)) { stop = "verification_receipt_failed"; goto out; }
    }
    if (!patch) { outcome = "unchanged"; result = 0; goto out; }
    approved = offer(link, review, patch);
    if (approved == MU_HOST_AUTH_DENY) { outcome = "refused"; result = 0; goto out; }
    if (approved == MU_HOST_AUTH_ALLOW) {
        mu_replacement_t effect = {0};
        error = mu_repository_publish(review, &policy.cancel, &effect);
        if (!error && effect.applied == 1 && effect.durable) {
            outcome = "staged";
            result = 0;
        } else stop = "staging_failed";
    } else stop = "approval_failed";
out:
    if (error) fprintf(stderr, "%s\n", error);
    error = mu_submission_close(&task);
    if (error || mu_repository_close(review)) {
        fprintf(stderr, "%s\n", error ? error : "Repository cleanup incomplete");
        rejected = 0;
        if (!stop) stop = "worker_cleanup_failed";
        result = 1;
    }
    if (result && !stop) stop = "worker_failure";
    if (printf("%zu finish {\"ok\":%s,\"outcome\":\"%s\",\"posts\":%zu,\"started\":%d,\"code\":%d%s%s%s%s}\n",
               link->seq + 1, result ? "false" : "true", outcome, link->posts, facts.started, facts.code,
               stop ? ",\"stop\":\"" : "", stop ? stop : "", stop ? "\"" : "",
               rejected && !link->failed && !link->pending ? ",\"candidate_rejected\":true" : "") < 0 ||
        fflush(stdout)) return 1;
    return result;
}

int main(int argc, char **argv)
{
    mu_repository_config_t config = {.source="/lease/source", .destination="/lease/delivery",
        .patch="change.patch", .group="/sys/fs/cgroup/mu/candidate", .slot="/lease/slot"};
    mu_repository_input_t files[1024];
    mu_repository_path_t changes[1024];
    mu_run_options_t options;
    mu_json_t doc = {0};
    char *selection = NULL;
    link_t *link = calloc(1, sizeof(*link));
    int status = 1;
    if (!link) goto end;
    strcpy(link->budget_json, "{}");
    link->isolated = argc > 1 && !strcmp(argv[1], "--isolated");
    if (link->isolated) {
        if (!mu_task_options_parse(argc - 2, argv + 2, &options) || options.memory.mode != MU_MEMORY_NATIVE ||
            !options.task.scope.exec || !options.task.scope.write) goto end;
    } else if (!mu_task_options_restricted(argc - 1, argv + 1, &options, 0) ||
               strcmp(options.task.provider, "stdio") || options.memory.mode != MU_MEMORY_DECISION) goto end;
    if (options.parent || options.task.check_fd ||
        strcmp(options.task.workspace, config.source) || options.directory || options.recall || options.actual ||
        options.track || options.diff || options.task.plan || options.task.snapshots) goto end;
    if (!fgets(link->buffer, sizeof(link->buffer), stdin) || !strchr(link->buffer, '\n') ||
        !mu_json_read(&doc, link->buffer, strlen(link->buffer), MU_CHAT_WIRE_CAP) ||
        !manifest(&config, yyjson_doc_get_root(doc.doc), files, changes)) goto end;
    if (config.autonomous != link->isolated) goto end;
    if (link->isolated) {
        yyjson_val *initial = yyjson_obj_get(yyjson_doc_get_root(doc.doc), "input_selection");
        options.directory = "/lease/journal";
        if (initial) {
            if (!yyjson_is_obj(initial) || !mu_json_tree(initial)) goto end;
            selection = yyjson_val_write(initial, 0, NULL);
            if (!selection) goto end;
            options.input_selection = selection;
        }
    }
    options.task.workspace = NULL;
    if (!options.task.scope.exec) options.task.command_timeout_ms = 30000;
    options.task.require_runtime = 1;
    options.repository = &config;
    status = run(&options, link, yyjson_doc_get_root(doc.doc));
end:
    free(selection);
    mu_json_close(&doc);
    free(link);
    return status;
}
