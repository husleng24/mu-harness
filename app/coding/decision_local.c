#include "decision_local.h"
#include "shared/json.h"
#include "shared/text.h"
#include "actions/jobs.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int named(const mu_action_t *a, const char *s)
{
    return a->name.size == strlen(s) && !memcmp(a->name.data, s, a->name.size);
}

static const char *flag(yyjson_val *v)
{
    return yyjson_is_true(v) ? "yes" : yyjson_is_false(v) ? "no" : "unknown";
}

static int name_char(char c)
{
    if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
        (c >= '0' && c <= '9') || c == '_') return c;
    return 0;
}

/* Search whole identifiers in the original NUL-terminated task or range.
 * Punctuation ends a name on either side, so prefixes never match. */
static size_t find_name(const mu_local_decision_t *s, const char *name, int *found)
{
    size_t lo = 0, hi = s->names;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        const char *a = s->task + s->starts[mid], *b = name;
        int cmp;
        while (name_char(*a) && *a == *b) { ++a; ++b; }
        cmp = name_char(*a) - name_char(*b);
        if (!cmp) { *found = 1; return mid; }
        if (cmp < 0) lo = mid + 1;
        else hi = mid;
    }
    *found = 0;
    return lo;
}

static int mentioned(const mu_local_decision_t *s, const char *p, const char *end)
{
    /* Sorted names bound the possible first byte. A single initial also
     * lets us skip an entire nonmatching line before tokenizing it. */
    char low = s->task[s->starts[0]], high = s->task[s->starts[s->names - 1]];
    if (low == high && *p != low && !memchr(p, low, (size_t)(end - p))) return 0;
    while (p < end) {
        if (!name_char(*p)) { ++p; continue; }
        if (*p >= low && *p <= high) {
            int found;
            (void)find_name(s, p, &found);
            if (found) return 1;
        }
        while (p < end && name_char(*p)) ++p;
    }
    return 0;
}

/* A nonzero offset gives no evidence about the preceding byte. Likewise,
 * the last line without a newline is complete only at observed EOF. Copy
 * whole matching lines once in source order, including conflicting lines. */
static mu_bytes_t excerpt(mu_local_decision_t *s, const char *content, size_t count,
                          uint64_t offset, int more)
{
    const char *p = content, *end = content + count;
    size_t used = 0;
    if (!s->names) return (mu_bytes_t){0};
    while (p < end) {
        const char *newline = memchr(p, '\n', (size_t)(end - p));
        const char *next = newline ? newline + 1 : end;
        if (!newline && more) break;
        if ((!offset || p != content) && mentioned(s, p, next)) {
            size_t n = (size_t)(next - p);
            memcpy(s->lines + used, p, n);
            used += n;
        }
        p = next;
    }
    return (mu_bytes_t){(const unsigned char *)s->lines, used};
}

static int keep_text(mu_local_decision_t *s, size_t *used, const char *text, mu_bytes_t *span)
{
    size_t length = strlen(text);
    if (length >= sizeof(s->source_text) - *used) return 0;
    memcpy(s->source_text + *used, text, length + 1);
    *span = (mu_bytes_t){s->source_text + *used, length};
    *used += length + 1;
    return 1;
}

/* Rule changes occur only on the discovering read. Keep their identity
 * independent of the file range, including when that read itself failed. */
static mu_result_t sources(mu_local_decision_t *s, yyjson_val *changes, mu_fact_t *f)
{
    size_t i, count, used = 0;
    yyjson_val *item;
    if (!changes) return MU_OK;
    if (!yyjson_arr_size(changes)) return MU_INVALID_ARGUMENT;
    if (yyjson_arr_size(changes) > MU_DIRECTORY_RULE_CAP) return MU_STORAGE_TOO_SMALL;
    yyjson_arr_foreach(changes, i, count, item) {
        const char *name = mu_json_string(yyjson_obj_get(item, "source"));
        yyjson_val *value = yyjson_obj_get(item, "content");
        const char *body = mu_json_string(value);
        if (!mu_json_object(item) || !name || !*name || (!body && !yyjson_is_null(value)))
            return MU_INVALID_ARGUMENT;
        s->sources[i].content = (mu_bytes_t){0};
        if (!keep_text(s, &used, name, &s->sources[i].name) ||
            (body && !keep_text(s, &used, body, &s->sources[i].content))) return MU_STORAGE_TOO_SMALL;
    }
    f->sources = s->sources;
    f->source_count = yyjson_arr_size(changes);
    return MU_OK;
}

/* Keeping the entire failed read as event text would reintroduce obsolete
 * guidance on every rebuild. Preserve its other diagnostics and raw reference. */
static mu_result_t read_error(mu_local_decision_t *s, yyjson_val *root, mu_fact_t *f)
{
    mu_json_writer_t writer = {0};
    yyjson_mut_val *details;
    yyjson_val *key, *value;
    size_t i, count;
    mu_result_t rc = MU_STORAGE_TOO_SMALL;
    if (!mu_json_writer_open(&writer, MU_LOCAL_OUTPUT_CAP) || !(details = yyjson_mut_obj(writer.doc))) goto done;
    yyjson_obj_foreach(root, i, count, key, value) {
        if (yyjson_equals_str(key, "directory_rules")) continue;
        if (!yyjson_mut_obj_add_val(writer.doc, details, yyjson_get_str(key),
                                    yyjson_val_mut_copy(writer.doc, value))) goto done;
    }
    if (mu_json_write(&writer, details, s->range, sizeof(s->range))) {
        f->value = bytes(s->range);
        rc = MU_OK;
    }
done:
    mu_json_writer_close(&writer);
    return rc;
}

/* Range identity comes from the local tool contract. No amount of repeated
 * reading proves the bytes have not changed since the last observation. */
static mu_result_t range(mu_local_decision_t *s, const mu_action_t *a, const mu_record_t *r,
                         yyjson_val *root, mu_fact_t *f)
{
    mu_json_t args = {0};
    yyjson_val *request, *length, *offset;
    const char *path;
    const char *content = mu_json_string(yyjson_obj_get(root, "content"));
    yyjson_val *more = yyjson_obj_get(root, "more"), *size = yyjson_obj_get(root, "bytes");
    yyjson_val *next = yyjson_obj_get(root, "next_offset");
    char header[64];
    size_t count;
    int include;
    int n;
    mu_result_t rc = MU_INVALID_ARGUMENT;
    /* Failure outputs deliberately omit the path. Identify the attempted
     * range from the request without turning an error into a file state. */
    if (!mu_json_read(&args, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) goto done;
    request = yyjson_doc_get_root(args.doc);
    path = mu_json_string(yyjson_obj_get(request, "path"));
    offset = yyjson_obj_get(request, "offset");
    length = yyjson_obj_get(request, "length");
    if (!mu_json_object(request) || !path || !yyjson_is_uint(offset) || !yyjson_is_uint(length)) goto done;
    n = snprintf(s->key, sizeof(s->key), "read_file %s @%" PRIu64 "+%" PRIu64,
        path, yyjson_get_uint(offset), yyjson_get_uint(length));
    if (n < 0 || (size_t)n >= sizeof(s->key)) { rc = MU_STORAGE_TOO_SMALL; goto done; }
    f->key = bytes(s->key);
    rc = sources(s, yyjson_obj_get(root, "directory_rules"), f);
    if (rc != MU_OK) goto done;
    if (r->data.observation.status == MU_ACTION_ERROR) {
        if (f->source_count) rc = read_error(s, root, f);
        else f->value = r->data.observation.output;
        goto done;
    }
    rc = MU_INVALID_ARGUMENT;
    if (!content || !yyjson_is_bool(more) || !yyjson_equals_str(yyjson_obj_get(root, "path"), path) ||
        !yyjson_equals(offset, yyjson_obj_get(root, "offset"))) goto done;
    count = strlen(content);
    if (count > MU_READ_RANGE_CAP || !yyjson_is_uint(size) || yyjson_get_uint(size) != count ||
        yyjson_get_uint(length) < count) goto done;
    /* A UTF-8 range may end before its requested length. Keep the
     * observed continuation in both renderings without trusting a gap. */
    if (yyjson_is_true(more)) {
        uint64_t start = yyjson_get_uint(offset);
        if (!count || !yyjson_is_uint(next) || start > UINT64_MAX - count ||
            yyjson_get_uint(next) != start + count) goto done;
        n = snprintf(header, sizeof(header), "bytes=%zu next_offset=%" PRIu64, count, yyjson_get_uint(next));
    } else {
        if (next) goto done;
        n = snprintf(header, sizeof(header), "bytes=%zu more=no", count);
    }
    rc = MU_STORAGE_TOO_SMALL;
    if (n < 0 || (size_t)n >= sizeof(header)) goto done;
    /* The compact value must stand on its own. Offer a longer rendering only
     * for whole ranges, leaving 64 bytes for the observed size and flags. */
    include = count <= sizeof(s->detail) - 64;
    n = snprintf(s->detail, sizeof(s->detail), "%s %s%s", header,
        include ? "text=" : "see record", include ? content : "");
    if (n < 0 || (size_t)n >= sizeof(s->detail)) goto done;
    if (!include) {
        n = snprintf(s->range, sizeof(s->range), "%s text=%s", header, content);
        if (n < 0 || (size_t)n >= sizeof(s->range)) goto done;
        f->full_value = bytes(s->range);
        f->excerpt = excerpt(s, content, count, yyjson_get_uint(offset), yyjson_is_true(more));
    }
    f->kind = MU_FACT_RESULT; f->value = bytes(s->detail);
    f->retain_history = 1;
    rc = MU_OK;
done:
    mu_json_close(&args);
    return rc;
}

static mu_result_t mutation(mu_local_decision_t *s, const mu_action_t *a, const mu_record_t *r,
                            yyjson_val *root, mu_fact_t *f)
{
    mu_json_t args = {0};
    yyjson_val *target = yyjson_obj_get(root, "change");
    yyjson_val *check = yyjson_obj_get(root, "check_snapshot");
    yyjson_val *index = yyjson_obj_get(root, "edit_index");
    const char *error = mu_json_string(yyjson_obj_get(root, "error"));
    const char *cleanup = mu_json_string(yyjson_obj_get(root, "cleanup_error"));
    const char *path;
    mu_result_t rc = MU_INVALID_ARGUMENT;
    int n;
    /* A failed match has no change preview. Recover just the requested
     * target. Only the observation can say whether it was replaced. */
    if (yyjson_is_null(target)) {
        if (!mu_json_read(&args, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) goto done;
        target = yyjson_doc_get_root(args.doc);
        if (!mu_json_object(target)) goto done;
    }
    path = mu_json_string(yyjson_obj_get(target, "path"));
    if (!path || !error || !cleanup) goto done;
    rc = MU_STORAGE_TOO_SMALL;
    if (strlen(path) >= sizeof(s->key)) goto done;
    strcpy(s->key, path);
    if (!strcmp(error, "none")) error = "";
    if (!strcmp(cleanup, "none")) cleanup = "";
    n = snprintf(s->detail, sizeof(s->detail), "applied=%s durability_confirmed=%s cleanup_pending=%s%s%s%s%s",
        flag(yyjson_obj_get(root, "applied")), flag(yyjson_obj_get(root, "durability_confirmed")),
        flag(yyjson_obj_get(root, "cleanup_pending")), *error ? " error=" : "", error,
        *cleanup ? " cleanup_error=" : "", cleanup);
    if (n < 0 || (size_t)n >= sizeof(s->detail)) goto done;
    if (index) {
        size_t used = (size_t)n;
        if (!named(a, "apply_edits") || !yyjson_is_null(yyjson_obj_get(root, "change")) || check ||
            r->data.observation.status != MU_ACTION_ERROR || !yyjson_is_uint(index) ||
            !yyjson_get_uint(index) || yyjson_get_uint(index) > yyjson_arr_size(yyjson_obj_get(target, "edits"))) {
            rc = MU_INVALID_ARGUMENT;
            goto done;
        }
        n = snprintf(s->detail + used, sizeof(s->detail) - used, " edit_index=%" PRIu64, yyjson_get_uint(index));
        if (n < 0 || (size_t)n >= sizeof(s->detail) - used) goto done;
    } else if (check) {
        yyjson_val *after = yyjson_obj_get(check, "after_request");
        const char *verdict = mu_json_string(yyjson_obj_get(check, "verdict"));
        size_t used = (size_t)n;
        if (!mu_json_object(check) || !yyjson_is_uint(after) || yyjson_get_uint(after) != r->request_id ||
            !r->request_id || !verdict || yyjson_is_null(yyjson_obj_get(root, "change")) ||
            (strcmp(verdict, "unknown") && strcmp(verdict, "unchecked") &&
             (r->data.observation.status != MU_ACTION_OK || (strcmp(verdict, "pass") && strcmp(verdict, "fail"))))) {
            rc = MU_INVALID_ARGUMENT;
            goto done;
        }
        n = snprintf(s->detail + used, sizeof(s->detail) - used, " check_after_request=%zu verdict=%s",
                     r->request_id, verdict);
        if (n < 0 || (size_t)n >= sizeof(s->detail) - used) goto done;
    }
    if (yyjson_is_true(yyjson_obj_get(root, "applied")) && yyjson_obj_get(target, "after_sha256")) {
        const char *digest = mu_json_string(yyjson_obj_get(target, "after_sha256"));
        size_t used = strlen(s->detail);
        if (!digest || strlen(digest) != 64 || strspn(digest, "0123456789abcdef") != 64) {
            rc = MU_INVALID_ARGUMENT;
            goto done;
        }
        /* This generation freezes a historical replacement, not the current
         * filesystem or the result of any subsequent project check. */
        n = snprintf(s->detail + used, sizeof(s->detail) - used,
                     " after_sha256=%s project_verification=unknown", digest);
        if (n < 0 || (size_t)n >= sizeof(s->detail) - used) goto done;
    }
    f->key = bytes(s->key);
    f->value = bytes(s->detail);
    rc = MU_OK;
done:
    mu_json_close(&args);
    return rc;
}

static int zero(yyjson_val *value)
{
    return yyjson_is_uint(value) && yyjson_get_uint(value) == 0;
}

static int job_handle(const char *job)
{
    return job && strlen(job) == MU_JOB_HANDLE - 1u && strspn(job, "0123456789abcdef") == MU_JOB_HANDLE - 1u;
}

/* The job adapter owns the wire format. Keep the returned interval, even
 * for repeated reads. The historical page itself stays in its record. */
static mu_result_t log_page(mu_local_decision_t *s, const mu_action_t *a, mu_bytes_t output, mu_fact_t *f)
{
    mu_job_page_t page;
    mu_text_t detail = {s->detail, 0, sizeof(s->detail), 0};
    if (mu_job_page_decode(a->arguments, output, &page)) return MU_INVALID_ARGUMENT;
    mu_text_add(&detail, "%s %s[%" PRIu64 ",%" PRIu64 ")/%" PRIu64,
                page.job, page.stream ? "stderr" : "stdout", page.start, page.next, page.end);
    if (page.available != page.offset) mu_text_add(&detail, " overwritten_bytes=%" PRIu64, page.available - page.offset);
    if (page.searched) {
        /* Equal ranges (especially empty ones) can answer different questions. */
        f->key = a->arguments;
        mu_text_add(&detail, " find_from=%" PRIu64 " matched=%s", page.available, page.matched ? "yes" : "no");
    }
    if (page.pty) mu_text_add(&detail, " pty_merged=yes");
    if (page.incomplete) mu_text_add(&detail, " incomplete=yes");
    if (detail.failed) return MU_STORAGE_TOO_SMALL;
    f->value = bytes(s->detail);
    return MU_OK;
}

/* Spend at most the original flag budget on inline output. On a normal
 * failure with two streams, identify the omitted stdout explicitly so the
 * complete stderr can still own the untrusted remainder of the string. */
static int process_detail(mu_local_decision_t *s, yyjson_val *root, mu_action_status_t status)
{
    yyjson_val *exit_code = yyjson_obj_get(root, "exit_code");
    yyjson_val *timeout = yyjson_obj_get(root, "timed_out"), *incomplete = yyjson_obj_get(root, "output_incomplete");
    yyjson_val *out_cut = yyjson_obj_get(root, "stdout_truncated"), *err_cut = yyjson_obj_get(root, "stderr_truncated");
    const char *error = mu_json_string(yyjson_obj_get(root, "error"));
    const char *job = mu_json_string(yyjson_obj_get(root, "log_job"));
    const char *scope = yyjson_equals_str(yyjson_obj_get(root, "verification_scope"), "command_only") ?
        " verification_scope=command_only" : "";
    const char *out, *err, *result, *streams, *body, *p;
    char code[32] = "unknown", prefix[sizeof(s->detail)];
    size_t cost;
    int n, length;
    if (yyjson_is_uint(exit_code)) (void)snprintf(code, sizeof(code), "%" PRIu64, yyjson_get_uint(exit_code));
    n = snprintf(s->detail, sizeof(s->detail),
        "child_exit=%s error=%s timed_out=%s output_incomplete=%s stdout_truncated=%s stderr_truncated=%s%s",
        code, error ? error : "unknown", flag(timeout), flag(incomplete), flag(out_cut), flag(err_cut), scope);
    if (n < 0 || (size_t)n >= sizeof(s->detail)) return n;
    if ((yyjson_is_true(out_cut) || yyjson_is_true(err_cut)) && job_handle(job)) {
        /* This is the historical handle only. The jobs owner still checks
         * expiration at execution and the Host still requires approval. */
        length = snprintf(s->detail + n, sizeof(s->detail) - (size_t)n,
                          " log_job=%s retention=last_%u_truncated", job, MU_FOREGROUND_LOGS);
        return length < 0 ? length : n + length;
    }
    if (!error || !yyjson_is_uint(exit_code) ||
        !zero(yyjson_obj_get(root, "signal")) || !zero(yyjson_obj_get(root, "launch_errno")) ||
        !yyjson_is_true(yyjson_obj_get(root, "started")) ||
        !yyjson_is_false(yyjson_obj_get(root, "cancelled")) ||
        !yyjson_is_false(timeout) || !yyjson_is_false(incomplete) ||
        !yyjson_is_false(out_cut) || !yyjson_is_false(err_cut)) return n;
    if (status == MU_ACTION_OK && zero(exit_code) && !strcmp(error, "none")) result = "";
    else if (status == MU_ACTION_ERROR && !zero(exit_code) && yyjson_get_uint(exit_code) <= 255 &&
             !strcmp(error, "process_exit")) result = " error=process_exit";
    else return n;
    out = mu_json_string(yyjson_obj_get(root, "stdout"));
    err = mu_json_string(yyjson_obj_get(root, "stderr"));
    if (!out || !err || (*out && *err && status != MU_ACTION_ERROR) ||
        !yyjson_equals_str(yyjson_obj_get(root, "encoding"), "escaped-bytes")) return n;
    streams = *out && *err ? "stdout=omitted stderr_text=" : *out ? "stderr=empty stdout_text=" :
        *err ? "stdout=empty stderr_text=" : "stdout=empty stderr=empty";
    length = snprintf(prefix, sizeof(prefix), "child_exit=%s%s%s streams_complete=yes %s", code, result, scope, streams);
    if (length < 0 || length > n) return n;
    body = *err ? err : out;
    cost = (size_t)length;
    for (p = body; *p; ++p) {
        /* escaped-bytes leaves only LF, CR and TAB as literal controls. */
        if ((unsigned char)*p < 0x20 && *p != '\n' && *p != '\r' && *p != '\t') return n;
        cost += (unsigned char)*p < 0x20 || *p == '"' || *p == '\\' ? 2u : 1u;
        if (cost > (size_t)n) return n;
    }
    return snprintf(s->detail, sizeof(s->detail), "%s%s", prefix, body);
}

static mu_result_t describe(void *context, const mu_action_t *a, const mu_record_t *r, mu_fact_t *f)
{
    mu_local_decision_t *s = context;
    mu_bytes_t output = r->data.observation.output;
    mu_action_status_t status = r->data.observation.status;
    mu_json_t json = {0};
    yyjson_val *root;
    int scan = named(a, "find_paths") || named(a, "search_text");
    int command = named(a, "bash");
    int n = 0;
    mu_result_t rc = MU_OK;
    if (status == MU_ACTION_DENIED) {
        /* A denial has no process report. Use at most its short diagnostic
         * budget to identify the command, never a partial command as a key. */
        if (command) {
            if (a->arguments.size <= sizeof(s->detail)) f->key = a->arguments;
            else f->value = bytes("arguments_omitted=yes");
        }
        return MU_OK;
    }
    if (named(a, "read_evidence")) {
        /* A lookup never reintroduces its historical body as a new result. */
        if (status == MU_ACTION_OK) f->kind = MU_FACT_OMIT;
        return MU_OK;
    }
    if (status == MU_ACTION_OK && named(a, "read_job")) return log_page(s, a, output, f);
    if (scan || command) f->key = a->arguments;
    /* Local validation failures and certain tool errors are plain diagnostics.
     * Preserve the observed error. Never classify it as an applied change. */
    if (status == MU_ACTION_ERROR && (!output.size || output.data[0] != '{')) {
        f->value = output;
        return MU_OK;
    }
    if (!mu_json_read(&json, output.data, output.size, MU_LOCAL_OUTPUT_CAP) ||
        !mu_json_object(root = yyjson_doc_get_root(json.doc))) { rc = MU_INVALID_ARGUMENT; goto done; }
    if (named(a, "read_file")) rc = range(s, a, r, root, f);
    else if (named(a, "write_file") || named(a, "apply_edits"))
        rc = mutation(s, a, r, root, f);
    else if (command) {
        n = process_detail(s, root, status);
    } else if (status == MU_ACTION_ERROR) f->value = output;
    else if (scan) {
        yyjson_val *matches = yyjson_obj_get(root, "matches"), *complete = yyjson_obj_get(root, "complete");
        yyjson_val *gap = yyjson_obj_get(root, "first_gap");
        yyjson_val *pruned = yyjson_obj_get(root, "node_modules_pruned");
        const char *reason = mu_json_string(yyjson_obj_get(gap, "reason"));
        /* A partial scan can have useful hits. Missing results never mean zero. */
        if (!yyjson_is_arr(matches) || !yyjson_is_bool(complete) || (pruned && !yyjson_is_uint(pruned)) ||
            (yyjson_is_true(complete) ? !yyjson_is_null(gap) : !reason || !*reason)) {
            rc = MU_INVALID_ARGUMENT; goto done;
        }
        n = snprintf(s->detail, sizeof(s->detail), "complete=%s matches=%zu%s%s%s", flag(complete),
            yyjson_arr_size(matches), reason ? " first_gap=" : "", reason ? reason : "",
            yyjson_get_uint(pruned) ? " excludes=node_modules" : "");
    } else n = snprintf(s->detail, sizeof(s->detail), "complete=%s", flag(yyjson_obj_get(root, "complete")));
    if (n < 0 || (size_t)n >= sizeof(s->detail)) rc = MU_STORAGE_TOO_SMALL;
    else if (n) f->value = bytes(s->detail);
done:
    mu_json_close(&json);
    return rc;
}

static mu_result_t read_record(void *context, const mu_request_t *request, size_t revision,
                               size_t record, mu_bytes_t *output)
{
    return mu_decision_resolve(context, request, revision, record, output);
}

mu_local_evidence_t mu_local_decision_reader(mu_decision_memory_t *memory)
{
    return (mu_local_evidence_t){memory, read_record};
}

mu_result_t mu_local_decision_init(mu_local_decision_t *owner, const char *task)
{
    const char *p = task;
    if (!owner || (task && strlen(task) > MU_CONTEXT_TASK_CAP)) return MU_INVALID_ARGUMENT;
    owner->task = task;
    owner->names = 0;
    /* Index the task once. Every name consumes at least one byte, with
     * at least one delimiter between names. Offsets into the 16 KiB task
     * fit even the minimum unsigned short. */
    while (p && *p) {
        const char *name;
        size_t i, n;
        int found;
        if (!name_char(*p)) { ++p; continue; }
        name = p++;
        while (name_char(*p)) ++p;
        n = (size_t)(p - name);
        if (*name >= '0' && *name <= '9') continue;
        if (!(n > 1 && memchr(name, '_', n)) &&
            !(name != task && name[-1] == '`' && *p == '`')) continue;
        i = find_name(owner, name, &found);
        if (found) continue;
        if (i < owner->names)
            memmove(owner->starts + i + 1, owner->starts + i, (owner->names - i) * sizeof(*owner->starts));
        owner->starts[i] = (unsigned short)(name - task);
        ++owner->names;
    }
    owner->memory = (mu_decision_memory_t){.context = owner, .describe = describe};
    owner->evidence = mu_local_decision_reader(&owner->memory);
    return MU_OK;
}
