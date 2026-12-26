#define _POSIX_C_SOURCE 200809L
#include "options.h"
#include "models/protocols/chat_completions/chat.h"
#include "shared/json.h"
#include "workspace/operations.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* The supervisor authenticates the single connected peer, translates
 * sequence numbers across the VM boundary, and owns teardown on EOF. */
typedef struct {
    size_t seq, posts;
    int failed;
    mu_local_scope_t scope;
    char buffer[MU_CHAT_WIRE_CAP + 64];
} link_t;

static int stopped(void *context) { return ((link_t *)context)->failed; }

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
    if (!reply) return MU_HTTP_ERROR;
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
    mu_json_writer_t writer = {0};
    yyjson_mut_val *o;
    const char *line;
    mu_host_authorization_t result = MU_HOST_AUTH_ERROR;
    switch (mu_local_request(action->name, link->scope)) {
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
    if (line) result = confirm(link, "approve", line);
out:
    mu_json_writer_close(&writer);
    return result;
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

/* NULL from mu_submission_run means the application dispatched. Report the
 * terminal facts before closing the owner, without copying any private history.
 * The relay carries these bounded diagnostics separately from cleanup. */
static const char *failure(const mu_submission_result_t *r)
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
        fputs("MU_SESSION_BUDGET request limit reached\n", stderr);
        return "request_budget";
    }
    if (session->error != MU_SESSION_OK || !session->has_main) return "session_failure";
    if (host->error || !host->has_finish) return "host_failure";
    switch (host->finish) {
    case MU_REFUSED: return "model_refused";
    case MU_CANCELLED: return "cancelled";
    case MU_MODEL_FAILURE: return "model_failure";
    case MU_BUDGET_EXHAUSTED: return "step_budget";
    case MU_CAPACITY_EXHAUSTED: return "capacity_exhausted";
    case MU_RUNTIME_ERROR: return "runtime_error";
    case MU_COMPLETED: return "submission_incomplete";
    }
    return "unknown_finish";
}

static int report(link_t *link, const mu_submission_result_t *r)
{
    const mu_host_result_t *run = &r->session.main;
    const mu_record_t *last;
    mu_json_writer_t writer = {0};
    yyjson_mut_val *object;
    const char *data, *ack;
    int ok = 0;
    if (!run->context.count) return 0;
    last = &run->context.records[run->context.count - 1];
    if (last->kind != MU_RECORD_DECISION || !mu_json_writer_open(&writer, 1048576)) goto out;
    object = yyjson_mut_obj(writer.doc);
    if (!object || !yyjson_mut_obj_add_strn(writer.doc, object, "answer",
            (const char *)last->data.decision.text.data, last->data.decision.text.size) ||
        !yyjson_mut_obj_add_uint(writer.doc, object, "dispatches", r->session.main_dispatches)) goto out;
    data = yyjson_mut_val_write_opts(object, 0, &writer.allocator, NULL, NULL);
    ack = data ? exchange(link, "answer", data) : NULL;
    ok = ack && !strcmp(ack, "ok");
out:
    mu_json_writer_close(&writer);
    return ok;
}

static int run(mu_run_options_t *options, link_t *link, yyjson_val *config)
{
    mu_submission_policy_t policy = {.context=link, .cancel={stopped, link}, .authorize=authorize};
    mu_submission_t *task = NULL;
    mu_repository_t *review = NULL;
    mu_execution_t facts = {.code=-1};
    mu_chat_config_t chat = {.model=options->task.model, .instructions=mu_submission_instructions(options),
        .max_tokens=options->task.max_tokens ? (uint32_t)options->task.max_tokens : 4096,
        .transport=link, .post=post, .reasoning_effort=options->task.effort};
    mu_agent_model_t model = {.adapter=mu_chat_model(&chat)};
    yyjson_val *argv = yyjson_obj_get(config, "verify");
    const char *expected = mu_json_string(yyjson_obj_get(config, "expected"));
    const char *args[MU_PROGRAM_ARGS + 1] = {0}, *patch = NULL;
    const char *error = "invalid verification", *outcome = "none", *stop = NULL;
    const mu_submission_result_t *submission;
    size_t i, count = yyjson_arr_size(argv);
    int result = 1;
    mu_host_authorization_t approved;
    if (!yyjson_is_arr(argv) || count > MU_PROGRAM_ARGS || !expected) goto out;
    for (i = 0; i < count; ++i)
        if (!(args[i] = mu_json_string(yyjson_arr_get(argv, i)))) goto out;
    error = mu_submission_open(options, &policy, &task);
    if (error) { stop = "submission_rejected"; goto out; }
    link->scope = mu_submission_result(task)->scope;
    error = mu_submission_run(task, &model, NULL);
    if (error) { stop = "dispatch_rejected"; goto out; }
    submission = mu_submission_result(task);
    if (!submission->ready) { stop = failure(submission); goto out; }
    if (!report(link, submission)) { stop = "answer_failed"; goto out; }
    if (!count) { result = 0; goto out; }
    approved = confirm(link, "verify", "{}");
    if (approved != MU_HOST_AUTH_ALLOW) {
        outcome = "not_verified";
        stop = approved == MU_HOST_AUTH_DENY ? "verification_declined" : "approval_failed";
        goto out;
    }
    error = mu_submission_review_repository(&task, args, expected, &facts, &patch, &review);
    if (error) { stop = "verification_failed"; goto out; }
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
        if (!stop) stop = "worker_cleanup_failed";
        result = 1;
    }
    if (result && !stop) stop = "worker_failure";
    if (printf("%zu finish {\"ok\":%s,\"outcome\":\"%s\",\"posts\":%zu,\"started\":%d,\"code\":%d%s%s%s}\n",
               link->seq + 1, result ? "false" : "true", outcome, link->posts, facts.started, facts.code,
               stop ? ",\"stop\":\"" : "", stop ? stop : "", stop ? "\"" : "") < 0 ||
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
    link_t *link = calloc(1, sizeof(*link));
    int status = 1;
    if (!link || !mu_task_options_restricted(argc - 1, argv + 1, &options, 0) ||
        strcmp(options.task.workspace, config.source) || strcmp(options.task.provider, "stdio") ||
        strcmp(options.mode, "decision") || options.directory || options.recall || options.actual ||
        options.track || options.diff || options.task.plan || options.task.snapshots) goto end;
    if (!fgets(link->buffer, sizeof(link->buffer), stdin) || !strchr(link->buffer, '\n') ||
        !mu_json_read(&doc, link->buffer, strlen(link->buffer), MU_CHAT_WIRE_CAP) ||
        !manifest(&config, yyjson_doc_get_root(doc.doc), files, changes)) goto end;
    options.task.workspace = NULL;
    if (!options.task.scope.exec) options.task.command_timeout_ms = 30000;
    options.task.require_runtime = 1;
    options.repository = &config;
    status = run(&options, link, yyjson_doc_get_root(doc.doc));
end:
    mu_json_close(&doc);
    free(link);
    return status;
}
