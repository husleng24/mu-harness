#include "decision_local.h"
#include "shared/json.h"
#include "mutation_detail.h"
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

/* A plain word like "limit" is weak evidence by itself. Require both a
 * literal relative path in the task and an assignment with that exact key.
 * A basename elsewhere in the tree does not select this file. */
static int path_char(char c)
{
    return name_char(c) || c == '/' || c == '.' || c == '-';
}

static int names_file(const char *task, const char *path)
{
    size_t n = strlen(path);
    const char *p = task;
    if (!n) return 0;
    while ((p = strstr(p, path)) != NULL) {
        if ((p == task || !path_char(p[-1])) && !path_char(p[n])) return 1;
        ++p;
    }
    return 0;
}

static int assignment(const mu_local_decision_t *s, const char *p, const char *end)
{
    const char *key;
    int found;
    while (p < end && (*p == ' ' || *p == '\t')) ++p;
    key = p;
    while (p < end && name_char(*p)) ++p;
    if (p == key) return 0;
    while (p < end && (*p == ' ' || *p == '\t')) ++p;
    if (p == end || *p != '=' || (p + 1 < end && (p[1] == '=' || p[1] == '>'))) return 0;
    (void)find_name(s, key, &found);
    return found;
}

/* A nonzero offset gives no evidence about the preceding byte. Likewise,
 * the last line without a newline is complete only at observed EOF. Copy
 * whole matching lines once in source order, including conflicting lines. */
static mu_bytes_t excerpt(mu_local_decision_t *s, const char *path, const char *content, size_t count,
                          uint64_t offset, int more)
{
    const char *p = content, *end = content + count;
    size_t used = 0;
    if (!s->names || (s->assignments && !names_file(s->task, path))) return (mu_bytes_t){0};
    while (p < end) {
        const char *newline = memchr(p, '\n', (size_t)(end - p));
        const char *next = newline ? newline + 1 : end;
        if (!newline && more) break;
        if ((!offset || p != content) && (s->assignments ? assignment(s, p, next) : mentioned(s, p, next))) {
            size_t n = (size_t)(next - p);
            memcpy(s->lines + used, p, n);
            used += n;
        }
        p = next;
    }
    return (mu_bytes_t){(const unsigned char *)s->lines, used};
}

/* Range identity comes from the local tool contract. No amount of repeated
 * reading proves the bytes have not changed since the last observation. */
static mu_result_t range(mu_local_decision_t *s, const mu_action_t *a, yyjson_val *root, mu_fact_t *f)
{
    mu_json_t args = {0};
    yyjson_val *request, *length, *offset = yyjson_obj_get(root, "offset");
    const char *path = mu_json_string(yyjson_obj_get(root, "path"));
    const char *content = mu_json_string(yyjson_obj_get(root, "content"));
    yyjson_val *more = yyjson_obj_get(root, "more"), *size = yyjson_obj_get(root, "bytes");
    size_t count;
    int include;
    int n;
    mu_result_t rc = MU_INVALID_ARGUMENT;
    if (!path || !content || !yyjson_is_uint(offset) || !yyjson_is_bool(more)) return MU_INVALID_ARGUMENT;
    count = strlen(content);
    if (count > MU_READ_RANGE_CAP || !yyjson_is_uint(size) || yyjson_get_uint(size) != count ||
        !mu_json_read(&args, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) goto done;
    request = yyjson_doc_get_root(args.doc);
    length = yyjson_obj_get(request, "length");
    if (!mu_json_object(request) || !yyjson_equals_str(yyjson_obj_get(request, "path"), path) ||
        !yyjson_equals(offset, yyjson_obj_get(request, "offset")) ||
        !yyjson_is_uint(length) || yyjson_get_uint(length) < yyjson_get_uint(size)) goto done;
    rc = MU_STORAGE_TOO_SMALL;
    n = snprintf(s->key, sizeof(s->key), "read_file %s @%" PRIu64 "+%" PRIu64,
        path, yyjson_get_uint(offset), yyjson_get_uint(length));
    if (n < 0 || (size_t)n >= sizeof(s->key)) goto done;
    /* The compact value must stand on its own. Offer a longer rendering only
     * for whole ranges, leaving 64 bytes for the observed size and flags. */
    include = count <= sizeof(s->detail) - 64;
    n = snprintf(s->detail, sizeof(s->detail), "bytes=%zu more=%s %s%s", count, flag(more),
        include ? "text=" : "see record", include ? content : "");
    if (n < 0 || (size_t)n >= sizeof(s->detail)) goto done;
    if (!include) {
        n = snprintf(s->range, sizeof(s->range), "bytes=%zu more=%s text=%s", count, flag(more), content);
        if (n < 0 || (size_t)n >= sizeof(s->range)) goto done;
        f->full_value = bytes(s->range);
        f->excerpt = excerpt(s, path, content, count, yyjson_get_uint(offset), yyjson_is_true(more));
    }
    f->kind = MU_FACT_RESULT; f->key = bytes(s->key); f->value = bytes(s->detail);
    rc = MU_OK;
done:
    mu_json_close(&args);
    return rc;
}

/* Empty streams are the one case where we can show the entire result
 * without copying child text into the event. Missing and truncated
 * streams must never look empty. The caller still judges the check. */
static int silent_exit(yyjson_val *root, yyjson_val *code)
{
    return yyjson_is_uint(code) && yyjson_get_uint(code) == 0 &&
        yyjson_equals_str(yyjson_obj_get(root, "stdout"), "") &&
        yyjson_equals_str(yyjson_obj_get(root, "stderr"), "") &&
        yyjson_equals_str(yyjson_obj_get(root, "error"), "none") &&
        yyjson_is_true(yyjson_obj_get(root, "started")) &&
        yyjson_is_false(yyjson_obj_get(root, "cancelled")) &&
        yyjson_is_false(yyjson_obj_get(root, "timed_out")) &&
        yyjson_is_false(yyjson_obj_get(root, "output_incomplete")) &&
        yyjson_is_false(yyjson_obj_get(root, "stdout_truncated")) &&
        yyjson_is_false(yyjson_obj_get(root, "stderr_truncated"));
}

/* A failed exact edit has no change preview. Keep the requested target and
 * observed cause together, without copying proposed file contents into DM. */
static mu_result_t mutation(mu_local_decision_t *s, const mu_action_t *a, mu_action_status_t status,
                            yyjson_val *root, mu_fact_t *f)
{
    const char *path = mu_json_string(yyjson_obj_get(yyjson_obj_get(root, "change"), "path"));
    mu_result_t rc;
    mu_json_t args = {0};
    mu_text_t detail = {s->detail, 0, sizeof(s->detail), 0};
    if (!path && mu_json_read(&args, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP))
        path = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(args.doc), "path"));
    if (!path) { mu_json_close(&args); return MU_INVALID_ARGUMENT; }
    if (strlen(path) >= sizeof(s->key)) { mu_json_close(&args); return MU_STORAGE_TOO_SMALL; }
    strcpy(s->key, path);
    mu_json_close(&args);
    mu_text_add(&detail, "applied=%s durability_confirmed=%s cleanup_pending=%s",
        flag(yyjson_obj_get(root, "applied")), flag(yyjson_obj_get(root, "durability_confirmed")),
        flag(yyjson_obj_get(root, "cleanup_pending")));
    rc = mu_mutation_detail(&detail, root, status);
    if (rc != MU_OK) return rc;
    f->key = bytes(s->key); f->value = bytes(s->detail);
    return MU_OK;
}

static mu_result_t describe(void *context, const mu_action_t *a, const mu_record_t *r, mu_fact_t *f)
{
    mu_local_decision_t *s = context;
    mu_bytes_t output = r->data.observation.output;
    mu_action_status_t status = r->data.observation.status;
    mu_json_t json = {0};
    yyjson_val *root;
    int n = 0;
    mu_result_t rc = MU_OK;
    if (status == MU_ACTION_DENIED) return MU_OK;
    if (named(a, "read_evidence")) {
        /* A lookup never reintroduces its historical body as a new result. */
        if (status == MU_ACTION_OK) f->kind = MU_FACT_OMIT;
        return MU_OK;
    }
    if (named(a, "find_paths") || named(a, "search_text") || named(a, "run_process"))
        f->key = a->arguments;
    /* Local validation failures and certain tool errors are plain diagnostics.
     * Preserve the observed error. Never classify it as an applied change. */
    if (status == MU_ACTION_ERROR && (!output.size || output.data[0] != '{')) {
        f->value = output;
        return MU_OK;
    }
    if (!mu_json_read(&json, output.data, output.size, MU_LOCAL_OUTPUT_CAP) ||
        !mu_json_object(root = yyjson_doc_get_root(json.doc))) { rc = MU_INVALID_ARGUMENT; goto done; }
    if (named(a, "read_file") && status == MU_ACTION_OK) rc = range(s, a, root, f);
    else if (named(a, "write_file") || named(a, "edit_file")) rc = mutation(s, a, status, root, f);
    else if (named(a, "run_process")) {
        yyjson_val *exit_code = yyjson_obj_get(root, "exit_code");
        const char *error;
        char code[32] = "unknown";
        if (status == MU_ACTION_OK && silent_exit(root, exit_code)) {
            f->value = bytes("child_exit=0 streams_complete=yes stdout=empty stderr=empty");
            goto done;
        }
        error = mu_json_string(yyjson_obj_get(root, "error"));
        if (yyjson_is_uint(exit_code)) (void)snprintf(code, sizeof(code), "%" PRIu64, yyjson_get_uint(exit_code));
        n = snprintf(s->detail, sizeof(s->detail),
            "child_exit=%s error=%s timed_out=%s output_incomplete=%s stdout_truncated=%s stderr_truncated=%s",
            code, error ? error : "unknown", flag(yyjson_obj_get(root, "timed_out")),
            flag(yyjson_obj_get(root, "output_incomplete")), flag(yyjson_obj_get(root, "stdout_truncated")),
            flag(yyjson_obj_get(root, "stderr_truncated")));
    } else if (status == MU_ACTION_ERROR) f->value = output;
    else n = snprintf(s->detail, sizeof(s->detail), "complete=%s", flag(yyjson_obj_get(root, "complete")));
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

static void index_names(mu_local_decision_t *owner)
{
    const char *task = owner->task, *p = task;
    /* Every name consumes at least one byte, with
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
        if (!owner->assignments && !(n > 1 && memchr(name, '_', n)) &&
            !(name != task && name[-1] == '`' && *p == '`')) continue;
        i = find_name(owner, name, &found);
        if (found) continue;
        if (i < owner->names)
            memmove(owner->starts + i + 1, owner->starts + i, (owner->names - i) * sizeof(*owner->starts));
        owner->starts[i] = (unsigned short)(name - task);
        ++owner->names;
    }
}

mu_result_t mu_local_decision_init(mu_local_decision_t *owner, const char *task)
{
    if (!owner || (task && strlen(task) > MU_CONTEXT_TASK_CAP)) return MU_INVALID_ARGUMENT;
    owner->task = task;
    owner->names = 0;
    owner->assignments = 0;
    index_names(owner);
    /* Weak matches must never consume the budget of explicit excerpts. */
    if (!owner->names && task) {
        owner->assignments = 1;
        index_names(owner);
    }
    owner->memory = (mu_decision_memory_t){.context = owner, .describe = describe};
    owner->evidence = (mu_local_evidence_t){&owner->memory, read_record};
    return MU_OK;
}
