#include "jobs_internal.h"
#include "shared/json.h"
#include "shared/text.h"
#include <stdlib.h>
#include <string.h>

typedef struct {
    mu_json_t json;
    const char *id, *text;
    int stream, eof;
    uint64_t offset;
    size_t limit;
} args_t;
static int parse(mu_local_operation_t op, const mu_action_t *a, args_t *args)
{
    yyjson_val *root, *value;
    int pty;
    if (op == MU_LOCAL_START) return !mu_process_validate_start(a, &pty);
    if (!mu_json_read(&args->json, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(args->json.doc);
    args->id = mu_json_string(yyjson_obj_get(root, "job"));
    if (!mu_json_object(root) || !args->id || strlen(args->id) != MU_JOB_HANDLE - 1u ||
        strspn(args->id, "0123456789abcdef") != MU_JOB_HANDLE - 1u) return 0;
    if (op == MU_LOCAL_STOP) return yyjson_obj_size(root) == 1;
    if (op == MU_LOCAL_INPUT) {
        args->text = mu_json_string(yyjson_obj_get(root, "text"));
        value = yyjson_obj_get(root, "eof");
        args->eof = yyjson_is_true(value);
        return yyjson_obj_size(root) == 3 && yyjson_is_bool(value) && args->text &&
            (args->eof || *args->text) && strlen(args->text) <= MU_JOB_INPUT;
    }
    value = yyjson_obj_get(root, "stream");
    args->stream = yyjson_equals_str(value, "stderr");
    if (op != MU_LOCAL_LOG || yyjson_obj_size(root) != 4 ||
        (!args->stream && !yyjson_equals_str(value, "stdout"))) return 0;
    value = yyjson_obj_get(root, "offset");
    if (!yyjson_is_uint(value)) return 0;
    args->offset = yyjson_get_uint(value);
    value = yyjson_obj_get(root, "limit");
    if (!yyjson_is_uint(value) || !yyjson_get_uint(value) || yyjson_get_uint(value) > 4096) return 0;
    args->limit = (size_t)yyjson_get_uint(value);
    return 1;
}
int mu_jobs_validate(mu_local_operation_t op, const mu_action_t *a)
{
    args_t args = {0};
    int ok = parse(op, a, &args);
    mu_json_close(&args.json);
    return !ok;
}

static int encode(const args_t *args, const mu_job_status_t *s, const unsigned char *data, size_t size,
    uint64_t first, char *buffer, mu_bytes_t *span)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root = yyjson_mut_obj(doc);
    size_t n;
    char *json;
    char escaped[4 * 4096 + 1] = "";
    int ok = 0;
    if (!root || !yyjson_mut_obj_add_str(doc, root, "job", args->id) ||
        !yyjson_mut_obj_add_bool(doc, root, "launched", s->launched != 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "done", s->done != 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "pty_merged", s->pty != 0) ||
        !yyjson_mut_obj_add_str(doc, root, "readiness", "unknown") ||
        !yyjson_mut_obj_add_uint(doc, root, "remaining_ms", s->remaining_ms) ||
        !yyjson_mut_obj_add_uint(doc, root, "pending_input_bytes", s->pending) ||
        !yyjson_mut_obj_add_bool(doc, root, "stdin_closed", s->closed != 0) ||
        !(s->code < 0 ? yyjson_mut_obj_add_null(doc, root, "exit_code") :
            yyjson_mut_obj_add_int(doc, root, "exit_code", s->code)) ||
        !yyjson_mut_obj_add_int(doc, root, "signal", s->signal) ||
        !yyjson_mut_obj_add_bool(doc, root, "stopped", s->stopped != 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "timed_out", s->timeout != 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "cleanup_pending", s->cleanup != 0) ||
        !yyjson_mut_obj_add_bool(doc, root, "incomplete", s->incomplete != 0) ||
        !yyjson_mut_obj_add_str(doc, root, "error", s->error ? s->error : "none")) goto done;
    if (args->limit) {
        mu_text_t text = {escaped, 0, sizeof(escaped), 0};
        mu_text_escape(&text, (const char *)data, size);
        if (text.failed || !yyjson_mut_obj_add_uint(doc, root, "offset_requested", args->offset) ||
            !yyjson_mut_obj_add_uint(doc, root, "overwritten_bytes", first - args->offset) ||
            !yyjson_mut_obj_add_uint(doc, root, "start", first) ||
            !yyjson_mut_obj_add_uint(doc, root, "next", first + size) ||
            !yyjson_mut_obj_add_uint(doc, root, "end", s->next[args->stream]) ||
            !yyjson_mut_obj_add_str(doc, root, "escaped_bytes", escaped)) goto done;
    }
    yyjson_mut_doc_set_root(doc, root);
    json = yyjson_mut_write(doc, 0, &n);
    if (json && n <= MU_LOCAL_OUTPUT_CAP) {
        memcpy(buffer, json, n);
        *span = (mu_bytes_t){(const unsigned char *)buffer, n};
        ok = 1;
    }
    free(json);
done:
    yyjson_mut_doc_free(doc);
    return ok;
}

int mu_jobs_execute(mu_jobs_t *jobs, mu_local_operation_t op, const mu_request_t *r,
    const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *out)
{
    args_t args = {0};
    unsigned char data[4096];
    char id[MU_JOB_HANDLE];
    mu_job_status_t status;
    uint64_t first = 0;
    size_t size = 0;
    const mu_action_t *a = &r->data.action.action;
    const char *error = "Invalid job arguments";
    *out = (mu_tool_output_t){.request_id = r->id, .status = MU_ACTION_ERROR};
    if (!parse(op, a, &args)) goto done;
    if (cancel->requested && cancel->requested(cancel->context)) { error = "Cancelled"; goto done; }
    if (op == MU_LOCAL_START) {
        error = mu_jobs_start(jobs, a->arguments, cancel, id);
        args.id = id;
    } else if (op == MU_LOCAL_LOG) {
        error = mu_jobs_read(jobs, args.id, args.stream, args.offset, data, args.limit, &first, &size, &status);
    } else if (op == MU_LOCAL_INPUT) {
        mu_bytes_t text = {(const unsigned char *)args.text, strlen(args.text)};
        error = mu_jobs_input(jobs, args.id, text, args.eof);
    } else error = mu_jobs_stop(jobs, args.id);
    if (!error && op != MU_LOCAL_LOG) error = mu_jobs_status(jobs, args.id, &status);
    if (!error && !encode(&args, &status, data, size, first, buffer, &out->output))
        error = "Job result encoding failed. Inspect task jobs before retrying";
done:
    mu_json_close(&args.json);
    if (error) out->output = (mu_bytes_t){(const unsigned char *)error, strlen(error)};
    else out->status = MU_ACTION_OK;
    return 0;
}
