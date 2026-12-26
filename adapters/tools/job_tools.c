#include "jobs_internal.h"
#include "shared/json.h"
#include "shared/text.h"
#include <stdlib.h>
#include <string.h>

enum { PAGE_BYTES = 4096, FIND_BYTES = 256 };

typedef struct {
    mu_json_t json;
    const char *id, *text, *find;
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
    value = yyjson_obj_get(root, "limit");
    if (!yyjson_is_uint(value) || !yyjson_get_uint(value) || yyjson_get_uint(value) > PAGE_BYTES) return 0;
    args->limit = (size_t)yyjson_get_uint(value);
    value = yyjson_obj_get(root, "offset");
    if (mu_json_object(value)) {
        args->find = mu_json_string(yyjson_obj_get(value, "find"));
        if (yyjson_obj_size(value) != 2 || !args->find || !*args->find ||
            strlen(args->find) > FIND_BYTES || strlen(args->find) > args->limit) return 0;
        value = yyjson_obj_get(value, "from");
    }
    if (!yyjson_is_uint(value)) return 0;
    args->offset = yyjson_get_uint(value);
    return 1;
}
int mu_jobs_validate(mu_local_operation_t op, const mu_action_t *a)
{
    args_t args = {0};
    int ok = parse(op, a, &args);
    mu_json_close(&args.json);
    return !ok;
}

/* Count original bytes, not the length of the JSON string or its printable
 * representation. The encoder never emits a bare backslash or raw control. */
static int page_bytes(const char *text, size_t size, const char *prefix)
{
    static const char hex[] = "0123456789abcdef";
    size_t i;
    if (!text) return 0;
    for (i = 0; i < size; ++i) {
        unsigned char byte = (unsigned char)*text++;
        if (byte == '\\') {
            const char *hi, *lo;
            if (*text != 'x' || !text[1] || !text[2] ||
                !(hi = strchr(hex, text[1])) || !(lo = strchr(hex, text[2]))) return 0;
            byte = (unsigned char)((hi - hex) * 16 + (lo - hex));
            if (!mu_text_needs_escape(byte)) return 0;
            text += 3;
        } else if (mu_text_needs_escape(byte)) return 0;
        if (prefix && *prefix && byte != (unsigned char)*prefix++) return 0;
    }
    return !*text && (!prefix || !*prefix);
}

static int position(yyjson_val *root, const char *name, uint64_t expected)
{
    yyjson_val *value = yyjson_obj_get(root, name);
    return yyjson_is_uint(value) && yyjson_get_uint(value) == expected;
}

int mu_job_page_decode(mu_bytes_t arguments, mu_bytes_t receipt, mu_job_page_t *page)
{
    mu_action_t action = {.arguments = arguments};
    args_t args = {0};
    mu_json_t result = {0};
    mu_job_page_t p = {0};
    yyjson_val *root, *end, *pty, *incomplete;
    size_t size;
    int failed = 1;
    if (!page || !parse(MU_LOCAL_LOG, &action, &args) ||
        !mu_json_read(&result, receipt.data, receipt.size, MU_LOCAL_OUTPUT_CAP)) goto done;
    root = yyjson_doc_get_root(result.doc);
    end = yyjson_obj_get(root, "end");
    pty = yyjson_obj_get(root, "pty_merged");
    incomplete = yyjson_obj_get(root, "incomplete");
    if (!mu_json_object(root) || !yyjson_is_uint(end) || !yyjson_is_bool(pty) ||
        !yyjson_is_bool(incomplete) || (yyjson_is_true(pty) && args.stream) ||
        !yyjson_equals_str(yyjson_obj_get(root, "job"), args.id) ||
        !yyjson_equals_str(yyjson_obj_get(root, "stream"), args.stream ? "stderr" : "stdout")) goto done;

    /* Reconstruct the slice at the sampled end. A running producer may
     * already have overwritten it, and an expired job has no live state. */
    p.end = yyjson_get_uint(end);
    p.offset = args.offset;
    if (p.offset > p.end) goto done;
    p.available = mu_job_available(p.offset, p.end);
    p.start = p.available;
    /* Older numeric pages did not include retained_from. Skipped search
     * bytes are still retained and must never be counted as overwritten. */
    if ((args.find || yyjson_obj_get(root, "retained_from")) &&
        !position(root, "retained_from", mu_job_available(0, p.end))) goto done;
    if (args.find) {
        yyjson_val *matched = yyjson_obj_get(root, "matched");
        if (!yyjson_is_bool(matched) || !yyjson_equals_str(yyjson_obj_get(root, "find"), args.find)) goto done;
        p.searched = 1;
        p.matched = yyjson_is_true(matched);
        p.start = yyjson_get_uint(yyjson_obj_get(root, "start"));
        if (p.start < p.available || p.start > p.end || p.matched != (p.start < p.end)) goto done;
    } else if (yyjson_obj_get(root, "find") || yyjson_obj_get(root, "matched")) goto done;
    size = mu_job_length(p.start, p.end, args.limit);
    p.next = p.start + size;
    if (!position(root, "offset_requested", p.offset) || !position(root, "start", p.start) ||
        !position(root, "next", p.next) || !position(root, "overwritten_bytes", p.available - p.offset) ||
        !page_bytes(mu_json_string(yyjson_obj_get(root, "escaped_bytes")), size, p.matched ? args.find : NULL)) goto done;
    memcpy(p.job, args.id, sizeof(p.job));
    p.stream = args.stream;
    p.pty = yyjson_is_true(pty);
    p.incomplete = yyjson_is_true(incomplete);
    *page = p;
    failed = 0;
done:
    mu_json_close(&result);
    mu_json_close(&args.json);
    return failed;
}

static int encode(const args_t *args, const mu_job_status_t *s, const unsigned char *data, size_t size,
    uint64_t first, char *buffer, mu_bytes_t *span)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root = yyjson_mut_obj(doc);
    size_t n;
    char *json;
    char escaped[4 * PAGE_BYTES + 1] = "";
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
        uint64_t end = s->next[args->stream];
        mu_text_t text = {escaped, 0, sizeof(escaped), 0};
        mu_text_escape(&text, (const char *)data, size);
        /* The page can outlive the job and be retrieved without its call. */
        if (args->find && (!yyjson_mut_obj_add_str(doc, root, "find", args->find) ||
            !yyjson_mut_obj_add_bool(doc, root, "matched", first < end))) goto done;
        if (text.failed || !yyjson_mut_obj_add_str(doc, root, "stream", args->stream ? "stderr" : "stdout") ||
            !yyjson_mut_obj_add_uint(doc, root, "offset_requested", args->offset) ||
            !yyjson_mut_obj_add_uint(doc, root, "retained_from", mu_job_available(0, end)) ||
            !yyjson_mut_obj_add_uint(doc, root, "overwritten_bytes", mu_job_available(args->offset, end) - args->offset) ||
            !yyjson_mut_obj_add_uint(doc, root, "start", first) ||
            !yyjson_mut_obj_add_uint(doc, root, "next", first + size) ||
            !yyjson_mut_obj_add_uint(doc, root, "end", end) ||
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
    unsigned char data[PAGE_BYTES];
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
        error = mu_jobs_page(jobs, args.id, args.stream, args.offset, args.find, data, args.limit,
                             &first, &size, &status);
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
