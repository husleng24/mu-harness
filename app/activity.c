#include "activity.h"
#include "task.h"
#include "shared/json.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    size_t offset, length, request;
} command_t;

/* Command identity is local to a turn. Never keep pointers into archive
 * scratch or expose the arguments used to associate a rerun. */
typedef struct {
    int (*emit)(void *, const char *);
    void *context;
    size_t turn, model, count;
    struct { size_t id; mu_local_operation_t op; command_t *command; } calls[MU_TASK_ACTIONS];
    unsigned char *keys;
    command_t commands[MU_TASK_RECORDS];
    size_t ncommands, used, replacement, command, rerun;
    int uncertain, exit_code, rerun_exit;
} report_t;

/* Compare cwd and the ordered string array, ignoring JSON spelling and
 * object member order. Keep at most one hot pool of distinct commands,
 * including archived ones. Unknown identity must never imply a rerun. */
static command_t *identity(report_t *s, mu_bytes_t args)
{
    mu_json_t json = {0};
    yyjson_val *root, *argv;
    const char *cwd;
    size_t i, dir, size;
    char *encoded = NULL;
    command_t *match = NULL;
    if (!mu_json_read(&json, args.data, args.size, MU_LOCAL_ARGUMENT_CAP)) goto done;
    root = yyjson_doc_get_root(json.doc);
    cwd = mu_json_string(yyjson_obj_get(root, "cwd")); argv = yyjson_obj_get(root, "argv");
    if (!mu_json_object(root) || yyjson_obj_size(root) != 2 || !cwd || !yyjson_is_arr(argv)) goto done;
    dir = strlen(cwd) + 1;
    encoded = yyjson_val_write(argv, 0, &size);
    if (!encoded || size > MU_TASK_BYTES - dir) goto done;
    for (i = 0; i < s->ncommands; ++i) {
        command_t *key = &s->commands[i];
        if (key->length == dir + size && !memcmp(s->keys + key->offset, cwd, dir) &&
            !memcmp(s->keys + key->offset + dir, encoded, size)) { match = key; goto done; }
    }
    if (s->ncommands == MU_TASK_RECORDS || dir + size > MU_TASK_BYTES - s->used) goto done;
    if (!s->keys && !(s->keys = malloc(MU_TASK_BYTES))) goto done;
    memcpy(s->keys + s->used, cwd, dir);
    memcpy(s->keys + s->used + dir, encoded, size);
    match = &s->commands[s->ncommands++];
    *match = (command_t){s->used, dir + size, 0};
    s->used += dir + size;
done:
    free(encoded);
    mu_json_close(&json);
    return match;
}

static int line(report_t *s, const char *format, ...)
{
    char text[5120];
    int n;
    va_list args;
    if (!s->emit) return 1;
    va_start(args, format);
    n = vsnprintf(text, sizeof(text), format, args);
    va_end(args);
    return n > 0 && (size_t)n < sizeof(text) && s->emit(s->context, text);
}

/* The 1023-byte local path contract fits even when every byte is escaped.
 * Never copy controls, bidi characters or argument bodies to a terminal. */
static int quote_path(char out[4096], const char *path)
{
    static const char hex[] = "0123456789abcdef";
    size_t at = 0;
    if (!path || !*path || strlen(path) > 1023) return 0;
    out[at++] = '"';
    while (*path) {
        unsigned char c = (unsigned char)*path++;
        if (c >= 32 && c < 127 && c != '"' && c != '\\') out[at++] = (char)c;
        else {
            out[at++] = '\\'; out[at++] = 'x';
            out[at++] = hex[c >> 4]; out[at++] = hex[c & 15];
        }
    }
    out[at++] = '"'; out[at] = 0;
    return 1;
}

static int summary(report_t *s)
{
    char code[32] = "unknown", repeat[32] = "unknown";
    const char *after = s->uncertain ? "unknown" : !s->replacement ? "n/a" :
        s->command > s->replacement ? "yes" : "no";
    if (s->command) (void)snprintf(code, sizeof(code), "%d", s->exit_code);
    if (s->rerun) (void)snprintf(repeat, sizeof(repeat), "%d", s->rerun_exit);
    return line(s, "activity turn=%zu committed last_replacement=%zu last_returned_command=%zu exit=%s "
                "command_after_replacement=%s last_rerun=%zu rerun_exit=%s tests=unclassified independent_verification=unknown\n",
                s->turn, s->replacement, s->command, code, after, s->rerun, repeat);
}

static int file_change(report_t *s, const char *label, yyjson_val *root, size_t id, int committed)
{
    yyjson_val *applied = yyjson_obj_get(root, "applied"), *change = yyjson_obj_get(root, "change");
    yyjson_val *durable = yyjson_obj_get(root, "durability_confirmed"), *cleanup = yyjson_obj_get(root, "cleanup_pending");
    char path[4096] = "unknown";
    if (!mu_json_object(root) || (!yyjson_is_bool(applied) && !yyjson_is_null(applied)) ||
        !yyjson_is_bool(durable) || !yyjson_is_bool(cleanup) ||
        !(yyjson_is_null(change) || (mu_json_object(change) && quote_path(path, mu_json_string(yyjson_obj_get(change, "path")))))) {
        if (committed) s->uncertain = 1;
        return line(s, "%s applied=unknown evidence=unavailable\n", label);
    }
    if (committed) {
        if (yyjson_is_true(applied)) s->replacement = id;
        if (yyjson_is_null(applied)) s->uncertain = 1;
    }
    return line(s, "%s applied=%s durable=%s cleanup_pending=%s path=%s\n", label,
        yyjson_is_null(applied) ? "unknown" : yyjson_is_true(applied) ? "yes" : "no",
        yyjson_is_true(durable) ? "yes" : "no", yyjson_is_true(cleanup) ? "yes" : "no", path);
}

static int process(report_t *s, const char *label, yyjson_val *root, size_t id, int committed, command_t *command)
{
    yyjson_val *started = yyjson_obj_get(root, "started"), *code = yyjson_obj_get(root, "exit_code");
    yyjson_val *timeout = yyjson_obj_get(root, "timed_out"), *signal = yyjson_obj_get(root, "signal");
    yyjson_val *launch = yyjson_obj_get(root, "launch_errno"), *cancel = yyjson_obj_get(root, "cancelled");
    yyjson_val *error = yyjson_obj_get(root, "error");
    char exit_text[32] = "unknown", previous[32] = "unknown";
    if (!mu_json_object(root) || !yyjson_is_bool(started) || !yyjson_is_bool(timeout) ||
        !yyjson_is_bool(cancel) || !yyjson_is_str(error) || !yyjson_is_uint(launch) ||
        !yyjson_is_uint(signal) || !(yyjson_is_null(code) || (yyjson_is_uint(code) && yyjson_get_uint(code) <= 255))) {
        if (committed) s->uncertain = 1;
        return line(s, "%s forked=unknown evidence=unavailable\n", label);
    }
    if (yyjson_is_uint(code)) (void)snprintf(exit_text, sizeof(exit_text), "%u", (unsigned)yyjson_get_uint(code));
    if (command) (void)snprintf(previous, sizeof(previous), "%zu", command->request);
    /* A failed exec also forks a child, which can exit 127. Only a normal
     * command return can be associated with a prior return of the same argv. */
    if (committed && yyjson_is_true(started) && !yyjson_get_uint(launch) && yyjson_is_uint(code) &&
        !yyjson_get_uint(signal) && yyjson_is_false(timeout) && yyjson_is_false(cancel) &&
        (yyjson_equals_str(error, "none") || yyjson_equals_str(error, "process_exit"))) {
        s->command = id; s->exit_code = (int)yyjson_get_uint(code);
        if (command) {
            if (command->request) { s->rerun = id; s->rerun_exit = s->exit_code; }
            command->request = id;
        }
    }
    return line(s, "%s forked=%s child_exit=%s launch_errno=%llu signal=%llu timed_out=%s cancelled=%s "
        "prior_same_command=%s last_replacement=%zu file_effects=unknown\n", label,
        yyjson_is_true(started) ? "yes" : "no", exit_text, (unsigned long long)yyjson_get_uint(launch),
        (unsigned long long)yyjson_get_uint(signal), yyjson_is_true(timeout) ? "yes" : "no",
        yyjson_is_true(cancel) ? "yes" : "no", previous, s->replacement);
}

static int observation(report_t *s, const mu_record_t *r, int committed)
{
    mu_json_t json = {0};
    mu_bytes_t data = r->data.observation.output;
    mu_action_status_t status = r->data.observation.status;
    mu_local_operation_t op = MU_LOCAL_UNAVAILABLE;
    yyjson_val *root = NULL;
    char label[256];
    int n, ok;
    size_t i;
    if (r->run_id != s->turn || r->data.observation.model_request_id != s->model) return 0;
    for (i = 0; i < s->count; ++i) if (s->calls[i].id == r->data.observation.action_id) break;
    if (i == s->count) return 0;
    op = s->calls[i].op;
    n = snprintf(label, sizeof(label), "activity turn=%zu %s request=%zu model=%zu action=%zu status=%s",
        s->turn, committed ? "observed" : "uncommitted", r->request_id, s->model, s->calls[i].id,
        status == MU_ACTION_OK ? "ok" : status == MU_ACTION_DENIED ? "denied" : "error");
    if (n < 0 || (size_t)n >= sizeof(label)) return 0;
    if (status == MU_ACTION_DENIED || (op != MU_LOCAL_PROCESS && op != MU_LOCAL_EDIT && op != MU_LOCAL_WRITE))
        return line(s, "%s\n", label);
    if (mu_json_read(&json, data.data, data.size, MU_LOCAL_OUTPUT_CAP)) root = yyjson_doc_get_root(json.doc);
    ok = op == MU_LOCAL_PROCESS ? process(s, label, root, r->request_id, committed, s->calls[i].command) :
        file_change(s, label, root, r->request_id, committed);
    mu_json_close(&json);
    return ok;
}

static int record(report_t *s, const mu_record_t *r, int committed)
{
    if (r->kind == MU_RECORD_USER) {
        if (s->count && !summary(s)) return 0;
        *s = (report_t){.emit = s->emit, .context = s->context, .turn = r->run_id, .keys = s->keys};
    } else if (r->kind == MU_RECORD_ACTION) {
        mu_bytes_t name = r->data.action.name;
        mu_local_operation_t op = mu_local_observed(name);
        if (s->model != r->request_id) { s->model = r->request_id; s->count = 0; }
        if (s->count == MU_TASK_ACTIONS || s->turn != r->run_id) return 0;
        s->calls[s->count].id = r->data.action.id;
        s->calls[s->count].command = s->emit && op == MU_LOCAL_PROCESS ? identity(s, r->data.action.arguments) : NULL;
        s->calls[s->count++].op = op;
        if (op == MU_LOCAL_UNAVAILABLE) name = (mu_bytes_t){(const unsigned char *)"unknown", 7};
        return line(s, "activity turn=%zu %s model=%zu action=%zu tool=%.*s\n", s->turn,
            committed ? "proposed" : "uncommitted-proposal", s->model, r->data.action.id, (int)name.size, (const char *)name.data);
    } else if (r->kind == MU_RECORD_OBSERVATION) return observation(s, r, committed);
    return 1;
}

static int visit(report_t *s, const mu_host_result_t *r, const mu_host_journal_t *journal)
{
    size_t i;
    if (r->context.count && !record(s, r->context.records, 1)) return 0;
    /* USER stays hot. Each built-in model bounds its entire decision,
     * including all actions, by MU_TASK_ACTION_BYTES. Observations use the
     * local tool bound. A whole batch must fit without a partial read. */
    if (r->archived_records) {
        enum {
            RECORD_BYTES = MU_LOCAL_OUTPUT_CAP > MU_TASK_ACTION_BYTES ? MU_LOCAL_OUTPUT_CAP : MU_TASK_ACTION_BYTES,
            BATCH = MU_TASK_BYTES / RECORD_BYTES
        };
        mu_record_t saved[BATCH];
        unsigned char *data;
        size_t count, j;
        int ok = 1;
        if (!journal || !journal->read || journal->stream || !r->context.count) return 0;
        data = malloc(MU_TASK_BYTES);
        if (!data) return 0;
        for (i = 0; ok && i < r->archived_records; i += count) {
            count = r->archived_records - i;
            if (count > BATCH) count = BATCH;
            ok = !journal->read(journal->context, i + 1, count, saved, data, MU_TASK_BYTES);
            for (j = 0; ok && j < count; ++j) ok = record(s, &saved[j], 1);
        }
        free(data);
        if (!ok) return 0;
    }
    for (i = 1; i < r->context.count; ++i) if (!record(s, r->context.records + i, 1)) return 0;
    if (s->count && !summary(s)) return 0;
    for (i = 0; i < r->pending.count; ++i) {
        const mu_record_t *item = &r->pending.records[i];
        if (item->kind == MU_RECORD_OBSERVATION && item->request_id != r->request_id) {
            if (!line(s, "activity turn=%zu uncommitted request=%zu mismatched_output=%zu\n",
                      s->turn, r->request_id, item->request_id)) return 0;
        } else if (!record(s, item, 0)) return 0;
    }
    return !r->observation_missing || line(s, "activity turn=%zu request=%zu executed=%d observation=missing\n",
        s->turn, r->request_id, r->tool_executed);
}

/* The contents of a command and the model's final text are not proof of
 * verification. Report only missing or adverse evidence from this turn. */
static const char *verification_notice(const report_t *s)
{
    if (!s->replacement) return NULL;
    if (s->uncertain)
        return "Verification unconfirmed. The main task's file or command evidence is incomplete.\n";
    if (s->command <= s->replacement)
        return "Verification unconfirmed. The main task has no recorded normal run_process exit after its last file replacement.\n";
    if (s->exit_code)
        return "Verification unconfirmed. The last normal run_process exit after the main task's file replacement was nonzero.\n";
    return NULL;
}

int mu_activity_review(const mu_host_result_t *r, const mu_host_journal_t *journal,
                       int (*emit)(void *, const char *), void *context, const char **notice)
{
    report_t s = {.emit = emit, .context = context};
    int ok = r && (emit || notice) && visit(&s, r, journal);
    free(s.keys);
    if (ok && notice) *notice = verification_notice(&s);
    return ok;
}

int mu_activity_visit(const mu_host_result_t *r, const mu_host_journal_t *journal,
                      int (*emit)(void *, const char *), void *context)
{
    return mu_activity_review(r, journal, emit, context, NULL);
}
