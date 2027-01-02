#include "local_internal.h"
#include "jobs_internal.h"
#include "execution/layout.h"
#include "shell.h"
#include "command.h"
#include "shared/json.h"
#include "shared/escaped.h"
#include <stdlib.h>
#include <string.h>

#define RESULT_POOL 131072u

typedef struct {
    mu_json_t json;
    const char *argv[MU_PROGRAM_ARGS + 1];
    const char *cwd;
    mu_log_span_t source;
} command_t;

static int parse_span(yyjson_val *value, mu_log_span_t *span)
{
    const char *job = mu_json_string(yyjson_obj_get(value, "job"));
    yyjson_val *stream = yyjson_obj_get(value, "stream"), *offset = yyjson_obj_get(value, "offset");
    yyjson_val *length = yyjson_obj_get(value, "length");
    if (!mu_json_object(value) || !mu_job_handle_valid(job) ||
        !yyjson_is_uint(offset) || !yyjson_is_uint(length) || !yyjson_get_uint(length) ||
        yyjson_get_uint(length) > MU_JOB_LOG ||
        (!yyjson_equals_str(stream, "stdout") && !yyjson_equals_str(stream, "stderr"))) return 0;
    strcpy(span->job, job);
    span->stream = yyjson_equals_str(stream, "stderr");
    span->offset = yyjson_get_uint(offset);
    span->length = (size_t)yyjson_get_uint(length);
    return span->offset <= UINT64_MAX - span->length;
}

static int valid_cwd(const char *cwd)
{
    return cwd && strlen(cwd) < MU_WORKSPACE_PATH_CAP && (!strcmp(cwd,".") || mu_local_path(cwd));
}
int mu_bash_decode(yyjson_val *root, const char **cwd, const char **script, mu_log_span_t *source)
{
    yyjson_val *span = yyjson_obj_get(root,"evidence");
    *cwd = mu_json_string(yyjson_obj_get(root,"cwd"));
    *script = mu_json_string(yyjson_obj_get(root,"command"));
    *source = (mu_log_span_t){0};
    yyjson_val *test = yyjson_obj_get(root, "test");
    return mu_json_object(root) && yyjson_obj_size(root) == 2u + (span ? 1u : 0u) + (test ? 1u : 0u) &&
        (!test || yyjson_is_bool(test)) && valid_cwd(*cwd) &&
        *script && **script && (!span || (yyjson_obj_size(span) == 4 && parse_span(span,source)));
}
int mu_bash_same_source(const mu_log_span_t *a, const mu_log_span_t *b)
{
    return a->length == b->length && (!a->length || (a->offset == b->offset && a->stream == b->stream &&
        !strcmp(a->job,b->job)));
}
int mu_bash_disclosed(const mu_log_span_t *source, yyjson_val *result)
{
    yyjson_val *d = yyjson_obj_get(result,"disclosure"), *first, *end;
    mu_log_span_t copy;
    if (!source->length) return !d;
    first = yyjson_obj_get(d,"retained_from"); end = yyjson_obj_get(d,"end");
    return yyjson_obj_size(d) == 9 && parse_span(d,&copy) && mu_bash_same_source(source,&copy) &&
        yyjson_is_true(yyjson_obj_get(d,"sampled")) && yyjson_is_true(yyjson_obj_get(d,"prepared")) &&
        yyjson_is_false(yyjson_obj_get(d,"incomplete")) && yyjson_is_uint(first) && yyjson_is_uint(end) &&
        yyjson_get_uint(first) <= copy.offset && copy.offset + copy.length <= yyjson_get_uint(end);
}

static int parse_command(const mu_action_t *action, command_t *command, int *pty, mu_bash_profile_t profile)
{
    yyjson_val *root, *argv;
    size_t i, count;
    if (!mu_json_read(&command->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(command->json.doc);
    if (!pty) {
        const char *script;
        if (!(profile.native && profile.repository) && yyjson_obj_get(root, "test")) return 0;
        if (!mu_bash_decode(root, &command->cwd, &script, &command->source)) return 0;
        /* Keep the reviewed bytes in a single argument, including newlines
         * and leading dashes. Only this foreground declaration selects Bash. */
        const char *args[] = {"/bin/bash", "--noprofile", "--norc", "-o", "pipefail", "-c", "--", script, NULL};
        /* Explicit py_compile writes bytecode even with -B. Keep caches in
         * the same disposable build directory as other generated output. */
        size_t offset = 0;
        if (profile.native && profile.repository) {
            command->argv[offset++] = "/usr/bin/env";
            command->argv[offset++] = "PYTHONPYCACHEPREFIX=/scratch/pycache";
        }
        memcpy(command->argv + offset, args, sizeof(args));
        return 1;
    }
    argv = yyjson_obj_get(root, "argv");
    command->cwd = mu_json_string(yyjson_obj_get(root, "cwd"));
    if (!mu_json_object(root) || yyjson_obj_size(root) != 3 || !valid_cwd(command->cwd) ||
        !yyjson_is_bool(yyjson_obj_get(root, "pty")) || !yyjson_is_arr(argv)) return 0;
    *pty = yyjson_get_bool(yyjson_obj_get(root, "pty"));
    count = yyjson_arr_size(argv);
    if (count == 0 || count > MU_PROGRAM_ARGS) return 0;
    for (i = 0; i < count; ++i) {
        command->argv[i] = mu_json_string(yyjson_arr_get(argv, i));
        if (command->argv[i] == NULL) return 0;
    }
    command->argv[count] = NULL;
    return command->argv[0][0] != 0 && strlen(command->argv[0]) < 1024;
}
int mu_process_validate(int restricted, mu_bash_profile_t profile, const mu_action_t *action)
{
    command_t command = {0};
    int ok = parse_command(action, &command, NULL, profile) && (profile.repository || !command.source.length) &&
        (!(restricted || profile.repository) || !strcmp(command.cwd, "."));
    mu_json_close(&command.json);
    return ok ? 0 : 1;
}
int mu_process_validate_start(const mu_action_t *action, int *pty)
{
    command_t command = {0};
    int ok = pty && parse_command(action, &command, pty, (mu_bash_profile_t){0});
    mu_json_close(&command.json);
    return ok ? 0 : 1;
}
const char *mu_jobs_start(mu_jobs_t *jobs, mu_bytes_t args, const mu_cancel_t *cancel, char id[MU_JOB_HANDLE])
{
    command_t cmd = {0};
    int pty;
    const char *error = "Invalid start_process arguments";
    if (!id) return error;
    id[0] = 0;
    if (args.data && parse_command(&(mu_action_t){.arguments=args}, &cmd, &pty, (mu_bash_profile_t){0}))
        error = mu_jobs_launch(jobs, cmd.cwd, cmd.argv, pty, cancel, id);
    mu_json_close(&cmd.json);
    return error;
}

static int reserve_stream(yyjson_mut_doc *doc, yyjson_mut_val *root, const char *key, const char *suffix, char *text)
{
    size_t i;
    yyjson_mut_val *stream;
    for (i = 0; i < CAPTURE_BYTES; ++i) memcpy(text + 4 * i, "\\x01", 4);
    text[4u * CAPTURE_BYTES] = 0;
    if (SEGMENTED) {
        stream = yyjson_mut_obj_add_obj(doc, root, key);
        if (!stream || !yyjson_mut_obj_add_strn(doc, stream, "head", text, 4u * HEAD_BYTES)) return 0;
    } else {
        if (!yyjson_mut_obj_add_strn(doc, root, key, text, 4u * HEAD_BYTES)) return 0;
        stream = yyjson_mut_obj_add_obj(doc, root, suffix);
    }
    return stream &&
        yyjson_mut_obj_add_uint(doc, stream, "omitted_bytes", UINT64_MAX) &&
        yyjson_mut_obj_add_str(doc, stream, SEGMENTED ? "tail" : "text", text + 4u * HEAD_BYTES);
}
static void publish_stream(yyjson_mut_val *root, const char *key, const char *suffix,
                           const mu_stream_t *capture, char *text, int failure)
{
    yyjson_mut_val *stream = yyjson_mut_obj_get(root, key);
    size_t head, tail, prefix = HEAD_BYTES;
    if (SEGMENTED && !capture->omitted) {
        (void)yyjson_mut_set_strn(stream, text, mu_escaped_bytes(capture->bytes, capture->size, text));
        return;
    }
    /* Escape separately, so a gap cannot splice two unrelated lines or
     * bisect a byte escape. Both strings share the preflighted scratch area. */
    if (prefix > capture->size) prefix = capture->size;
    head = mu_escaped_bytes(capture->bytes, prefix, text);
    if (SEGMENTED) (void)yyjson_mut_set_strn(yyjson_mut_obj_get(stream, "head"), text, head);
    else {
        (void)yyjson_mut_set_strn(stream, text, head);
        if (!failure || capture->size <= HEAD_BYTES) {
            (void)yyjson_mut_obj_remove_key(root, suffix);
            return;
        }
        stream = yyjson_mut_obj_get(root, suffix);
    }
    tail = mu_escaped_bytes(capture->bytes + HEAD_BYTES, capture->size - HEAD_BYTES, text + head);
    (void)yyjson_mut_set_uint(yyjson_mut_obj_get(stream, "omitted_bytes"), capture->omitted);
    (void)yyjson_mut_set_strn(yyjson_mut_obj_get(stream, SEGMENTED ? "tail" : "text"), text + head, tail);
}

/* Reserve and preflight the complete wire receipt before allowing effects.
 * Plain C callers and background collectors have no wire-format dependency. */
typedef struct {
    mu_bytes_t payload;
    const char *error;
    int structured;
} report_t;
static int run(mu_env_t *env, const command_t *command, char *output,
               const mu_cancel_t *cancel, report_t *report, int foreground_tool, mu_bash_profile_t profile,
               mu_execution_t *facts)
{
    mu_execution_t result;
    char stdout_text[CAPTURE_BYTES * 4u + 1u], stderr_text[CAPTURE_BYTES * 4u + 1u];
    const char *error = "result_allocation";
    int failed = 0;
    size_t n = 0;
    void *memory = NULL;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root = NULL, *span = NULL;
    char *encoded;
    memory = malloc(RESULT_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, RESULT_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (command->source.length) {
        const mu_log_span_t *s = &command->source;
        span = yyjson_mut_obj(doc);
        if (!span || !yyjson_mut_obj_add_val(doc, root, "disclosure", span) ||
            !yyjson_mut_obj_add_str(doc, span, "job", s->job) ||
            !yyjson_mut_obj_add_str(doc, span, "stream", s->stream ? "stderr" : "stdout") ||
            !yyjson_mut_obj_add_uint(doc, span, "offset", s->offset) ||
            !yyjson_mut_obj_add_uint(doc, span, "length", s->length) ||
            !yyjson_mut_obj_add_bool(doc, span, "sampled", 0) ||
            !yyjson_mut_obj_add_uint(doc, span, "retained_from", UINT64_MAX) ||
            !yyjson_mut_obj_add_uint(doc, span, "end", UINT64_MAX) ||
            !yyjson_mut_obj_add_bool(doc, span, "incomplete", 0) ||
            !yyjson_mut_obj_add_bool(doc, span, "prepared", 0)) goto done;
    }
    /* Preflight the largest escaped payload before spawning. All later fields
     * reuse these nodes and bounded stack arrays; no heap allocation follows. */
    if ((foreground_tool && !yyjson_mut_obj_add_str(doc, root, "log_job", "0000000000000000")) ||
        (foreground_tool && !yyjson_mut_obj_add_bool(doc, root, "checked", 1)) ||
        (profile.native && !yyjson_mut_obj_add_str(doc, root, "verification_scope", "command_only")) ||
        (profile.native && profile.repository && !yyjson_mut_obj_add_bool(doc, root, "repository_settled", 0)) ||
        !yyjson_mut_obj_add_bool(doc, root, "started", 0) ||
        !yyjson_mut_obj_add_int(doc, root, "exit_code", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "signal", -2147483647) ||
        !yyjson_mut_obj_add_int(doc, root, "launch_errno", -2147483647) ||
        !yyjson_mut_obj_add_bool(doc, root, "timed_out", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "cancelled", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "output_incomplete", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stdout_truncated", 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "stderr_truncated", 0) ||
        !yyjson_mut_obj_add_str(doc, root, "encoding", "escaped-bytes") ||
        !reserve_stream(doc, root, "stdout", "stdout_tail", stdout_text) ||
        !reserve_stream(doc, root, "stderr", "stderr_tail", stderr_text) ||
        !yyjson_mut_obj_add_str(doc, root, "error", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
    if (encoded == NULL || n >= MU_LOCAL_OUTPUT_CAP - (profile.sampled ? MU_SAMPLE_RESERVE : 0u)) goto done;
    allocator.free(allocator.ctx, encoded);
    failed = command->source.length ?
        mu_env_analyze(env, &command->source, command->cwd, command->argv, cancel, &result) :
        mu_env_run(env, command->cwd, command->argv, cancel, &result);
    *facts = result;
    if (failed) goto done;
    error = result.error;
    if (span) {
        const mu_disclosure_t *d = &result.disclosure;
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(span, "sampled"), d->sampled != 0);
        if (d->sampled) {
            (void)yyjson_mut_set_uint(yyjson_mut_obj_get(span, "retained_from"), d->retained_from);
            (void)yyjson_mut_set_uint(yyjson_mut_obj_get(span, "end"), d->end);
            (void)yyjson_mut_set_bool(yyjson_mut_obj_get(span, "incomplete"), d->incomplete != 0);
        } else {
            (void)yyjson_mut_set_null(yyjson_mut_obj_get(span, "retained_from"));
            (void)yyjson_mut_set_null(yyjson_mut_obj_get(span, "end"));
            (void)yyjson_mut_set_null(yyjson_mut_obj_get(span, "incomplete"));
        }
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(span, "prepared"), d->prepared != 0);
    } else if (!result.setup) goto done;
    {
        int failure = foreground_tool && result.started && result.code > 0 && !result.timed_out &&
            !result.cancelled && !result.incomplete && !result.launch_errno && error && !strcmp(error, "process_exit");
        if (profile.native && profile.repository) {
            (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "repository_settled"), result.repository_settled != 0);
            if (result.repository_settled && error) failure = 1;
        }
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "started"), result.started != 0);
        if (result.code >= 0) (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "exit_code"), result.code);
        else (void)yyjson_mut_set_null(yyjson_mut_obj_get(root, "exit_code"));
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "signal"), result.signal);
        (void)yyjson_mut_set_int(yyjson_mut_obj_get(root, "launch_errno"), result.launch_errno);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "timed_out"), result.timed_out != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "cancelled"), result.cancelled != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "output_incomplete"), result.incomplete != 0);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stdout_truncated"),
                                  result.streams[0].omitted || result.streams[0].size > MU_PROCESS_CAPTURE_CAP);
        (void)yyjson_mut_set_bool(yyjson_mut_obj_get(root, "stderr_truncated"),
                                  result.streams[1].omitted || result.streams[1].size > MU_PROCESS_CAPTURE_CAP);
        publish_stream(root, "stdout", "stdout_tail", &result.streams[0], stdout_text, failure);
        publish_stream(root, "stderr", "stderr_tail", &result.streams[1], stderr_text, failure);
        if (*result.log) (void)yyjson_mut_set_str(yyjson_mut_obj_get(root, "log_job"), result.log);
        else if (foreground_tool) (void)yyjson_mut_obj_remove_key(root, "log_job");
        if (foreground_tool && !result.checked) (void)yyjson_mut_obj_remove_key(root, "checked");
        (void)yyjson_mut_set_str(yyjson_mut_obj_get(root, "error"), error ? error : "none");
        encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
        if (!encoded || n > MU_LOCAL_OUTPUT_CAP) failed = 1;
        else { memcpy(output, encoded, n); report->structured = 1; }
    }
done:
    if (doc) yyjson_mut_doc_free(doc);
    free(memory);
    if (failed) return 1;
    if (!report->structured) {
        if (!error) return 1;
        n = strlen(error);
        memcpy(output, error, n);
    }
    report->error = error;
    report->payload = (mu_bytes_t){(const unsigned char *)output, n};
    return 0;
}

int mu_process_execute(mu_env_t *env, const mu_request_t *request,
    const mu_cancel_t *cancel, mu_bash_profile_t profile, char *buffer, mu_tool_output_t *out, mu_execution_t *facts)
{
    command_t command = {0};
    static const unsigned char invalid[] = "invalid_arguments";
    report_t report = {{invalid, sizeof(invalid) - 1}, (const char *)invalid, 0};
    int rc = 0;
    *out = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {NULL, 0}};
    *facts = (mu_execution_t){.code=-1};
    if (parse_command(&request->data.action.action, &command, NULL, profile))
        rc = run(env, &command, buffer, cancel, &report, 1, profile, facts);
    mu_json_close(&command.json);
    if (rc) return 1;
    out->status = report.error ? MU_ACTION_ERROR : MU_ACTION_OK;
    out->output = report.payload;
    return 0;
}

struct mu_shell {
    mu_env_t *env;
    mu_execution_t facts;
    char output[MU_LOCAL_OUTPUT_CAP];
};

const char *mu_shell_run(const mu_shell_config_t *config, const char *script,
    const mu_cancel_t *cancel, mu_shell_t **owner, mu_bytes_t *report)
{
    command_t command = {.cwd = ".", .argv = {"/bin/sh", "-c", "--", script, NULL}};
    size_t n = strlen(script);
    mu_shell_t *shell;
    report_t result = {0};
    *owner = NULL; *report = (mu_bytes_t){0};
    if (!n || n > MU_LOCAL_ARGUMENT_CAP || !mu_local_text((const unsigned char *)script, n) ||
        !config->process_timeout_ms || config->process_timeout_ms > 3600000) return "Invalid shell command or timeout";
    shell = calloc(1, sizeof(*shell));
    if (!shell) return "Cannot allocate shell process";
    *owner = shell;
    shell->env = mu_env_open(&(mu_env_config_t){.workspace=config->workspace,
        .identity=&config->identity, .timeout_ms=config->process_timeout_ms});
    if (!shell->env) return "Shell workspace changed or inaccessible";
    if (run(shell->env, &command, shell->output, cancel, &result, 0, (mu_bash_profile_t){0}, &shell->facts))
        return "Shell cleanup or result failed; effects may remain";
    if (!result.structured) return result.error;
    *report = result.payload;
    return NULL;
}

const mu_execution_t *mu_shell_facts(const mu_shell_t *owner)
{
    return owner ? &owner->facts : NULL;
}

int mu_shell_close(mu_shell_t *owner)
{
    if (!owner) return 0;
    if (mu_env_close(owner->env)) return 1;
    free(owner);
    return 0;
}
