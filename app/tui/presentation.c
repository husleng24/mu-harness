#include "presentation.h"
#include "editor.h"
#include "task.h"
#include "shared/json.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* This is a reading budget, not a terminal-row or tool-capture limit: roughly
 * six conventional 80-column lines, with a separate cap on explicit newlines. */
#define PREVIEW_SCALARS 480u
#define PREVIEW_LINES 6u
typedef struct {
    wchar_t *out;
    size_t capacity, *used;
    mu_tui_tool_view_t mode;
} display_t;
static int add(display_t *d, mu_bytes_t text) { return mu_tui_text(d->out, d->capacity, d->used, text); }
static int literal(display_t *d, const char *text)
{
    return add(d, (mu_bytes_t){(const unsigned char *)text, strlen(text)});
}
static int scalar(display_t *d, wchar_t ch)
{
    if (*d->used >= d->capacity || d->capacity - *d->used <= 1) return 0;
    d->out[(*d->used)++] = ch; d->out[*d->used] = 0; return 1;
}
static int body(display_t *d, mu_bytes_t text)
{
    size_t at = 0;
    if (text.size == 0) return literal(d, "  | (empty)\n");
    if (d->mode == MU_TUI_TOOLS_COMPACT) {
        wchar_t preview[PREVIEW_SCALARS + 1u];
        size_t used = 0, lines = 0;
        int complete = mu_tui_text(preview, PREVIEW_SCALARS + 1u, &used, text);
        /* A partial safe projection is allowed only with the explicit folding
         * marker. It never substitutes for the original stored payload. */
        while (at < used && lines < PREVIEW_LINES) {
            if (!literal(d, "  | ")) return 0;
            while (at < used && preview[at] != L'\n') if (!scalar(d, preview[at++])) return 0;
            if (at < used) ++at;
            if (!literal(d, "\n")) return 0;
            ++lines;
        }
        return (complete && at == used) || literal(d, "  … display folded   /tools full\n");
    }
    while (at < text.size) {
        const unsigned char *end = memchr(text.data + at, '\n', text.size - at);
        size_t size = end == NULL ? text.size - at : (size_t)(end - (text.data + at)) + 1;
        if (!literal(d, "  | ") || !add(d, (mu_bytes_t){text.data + at, size}) ||
            (end == NULL && !literal(d, "\n"))) return 0;
        at += size;
    }
    return 1;
}
static int json_value(display_t *d, yyjson_val *value)
{
    size_t size;
    char *text = yyjson_val_write(value, 0, &size);
    int ok;
    if (text == NULL) return 0;
    ok = add(d, (mu_bytes_t){(const unsigned char *)text, size}); free(text); return ok;
}
static int text_field(yyjson_val *key, yyjson_val *value)
{
    const char *name = mu_json_string(key);
    return yyjson_is_str(value) && name != NULL &&
        (strcmp(name, "content") == 0 || strcmp(name, "stdout") == 0 || strcmp(name, "stderr") == 0 ||
         strcmp(name, "before_preview") == 0 || strcmp(name, "after_preview") == 0);
}
static int change_field(yyjson_val *key, yyjson_val *value, int nested)
{
    return !nested && yyjson_equals_str(key, "change") && mu_json_object(value);
}
static int object(display_t *d, yyjson_val *root, int nested)
{
    yyjson_val *key, *value;
    size_t i, count;
    int metadata = 0;
    /* Show every metadata field before content, including future fields. Do not
     * infer success from applied, exit_code or anything inside an opaque result.
     * Only the known change object is expanded one level; other structures keep
     * their complete JSON representation, avoiding an unbounded UI tree walker. */
    yyjson_obj_foreach(root, i, count, key, value) {
        if (text_field(key, value) || change_field(key, value, nested)) continue;
        if ((metadata && !literal(d, " ")) || !json_value(d, key) || !literal(d, ":") || !json_value(d, value)) return 0;
        metadata = 1;
    }
    if (metadata && !literal(d, "\n")) return 0;
    if (yyjson_obj_size(root) == 0 && !literal(d, "{}\n")) return 0;
    yyjson_obj_foreach(root, i, count, key, value) {
        if (text_field(key, value)) {
            if (!json_value(d, key) || !literal(d, ":\n") ||
                !body(d, (mu_bytes_t){(const unsigned char *)yyjson_get_str(value), yyjson_get_len(value)})) return 0;
        } else if (change_field(key, value, nested)) {
            if (!literal(d, "\"change\":\n") || !object(d, value, 1)) return 0;
        }
    }
    return 1;
}
static int named(mu_bytes_t name, const char *word)
{
    return name.size == strlen(word) && memcmp(name.data, word, name.size) == 0;
}
static int request(display_t *d, const mu_action_t *action, int reviewing)
{
    mu_json_t json = {0};
    yyjson_val *root, *path, *content;
    mu_bytes_t args = action->arguments;
    const char *folded = reviewing ? "   display folded   See review below\n" : "   display folded   /tools full\n";
    int ok;
    /* JSON-quote paths and argv elements. A space in a filename must not
     * look like an argument separator, and argv is not a shell command. */
    if (!mu_json_read(&json, args.data, args.size, MU_TASK_BYTES)) goto fallback;
    root = yyjson_doc_get_root(json.doc);
    if (!mu_json_object(root)) goto fallback;
    path = yyjson_obj_get(root, "path"); content = yyjson_obj_get(root, "content");
    if (yyjson_get_len(path) > PREVIEW_SCALARS) goto fallback;
    if (named(action->name, "read_file") && yyjson_is_str(path) && yyjson_obj_size(root) == 3 &&
        yyjson_is_uint(yyjson_obj_get(root, "offset")) && yyjson_is_uint(yyjson_obj_get(root, "length"))) {
        ok = literal(d, "Read  ") && json_value(d, path) && literal(d, "   offset ") &&
            json_value(d, yyjson_obj_get(root, "offset")) && literal(d, "   limit ") &&
            json_value(d, yyjson_obj_get(root, "length")) && literal(d, "\n");
    } else if (named(action->name, "run_process") && yyjson_obj_size(root) == 2 &&
        yyjson_is_arr(yyjson_obj_get(root, "argv")) && yyjson_is_str(yyjson_obj_get(root, "cwd")) && args.size <= PREVIEW_SCALARS) {
        ok = literal(d, "Run  ") && json_value(d, yyjson_obj_get(root, "argv")) &&
            literal(d, "   in ") && json_value(d, yyjson_obj_get(root, "cwd")) && literal(d, "\n");
    } else if (named(action->name, "write_file") && yyjson_is_str(path) && yyjson_obj_size(root) == 3 &&
        yyjson_is_str(content) && yyjson_is_bool(yyjson_obj_get(root, "overwrite"))) {
        ok = literal(d, yyjson_is_true(yyjson_obj_get(root, "overwrite")) ? "Write  " : "Create  ") &&
            json_value(d, path) && literal(d, folded);
    } else if (named(action->name, "edit_file") && yyjson_is_str(path) && yyjson_obj_size(root) == 3 &&
        yyjson_is_str(yyjson_obj_get(root, "old_text")) && yyjson_is_str(yyjson_obj_get(root, "new_text"))) {
        ok = literal(d, "Edit  ") && json_value(d, path) && literal(d, folded);
    } else goto fallback;
    mu_json_close(&json); return ok;
fallback:
    mu_json_close(&json);
    if (!add(d, action->name)) return 0;
    return reviewing ? literal(d, folded) : literal(d, "\n") && body(d, args);
}
static int preview(display_t *d, yyjson_val *value)
{
    return body(d, (mu_bytes_t){(const unsigned char *)yyjson_get_str(value), yyjson_get_len(value)});
}
static int process_summary(display_t *d, yyjson_val *root)
{
    yyjson_val *code = yyjson_obj_get(root, "exit_code"), *signal = yyjson_obj_get(root, "signal");
    yyjson_val *out = yyjson_obj_get(root, "stdout"), *err = yyjson_obj_get(root, "stderr");
    yyjson_val *error = yyjson_obj_get(root, "error"), *launch = yyjson_obj_get(root, "launch_errno");
    yyjson_val *timeout = yyjson_obj_get(root, "timed_out"), *cancelled = yyjson_obj_get(root, "cancelled");
    yyjson_val *incomplete = yyjson_obj_get(root, "output_incomplete");
    yyjson_val *short_out = yyjson_obj_get(root, "stdout_truncated"), *short_err = yyjson_obj_get(root, "stderr_truncated");
    if (!yyjson_is_true(yyjson_obj_get(root, "started")) || !yyjson_is_uint(launch) || yyjson_get_uint(launch) != 0 ||
        !(yyjson_is_int(code) || yyjson_is_null(code)) || !yyjson_is_uint(signal) || !yyjson_is_str(error) ||
        !yyjson_is_bool(timeout) || !yyjson_is_bool(cancelled) || !yyjson_is_bool(incomplete) ||
        !yyjson_is_bool(short_out) || !yyjson_is_bool(short_err) || !yyjson_is_str(out) || !yyjson_is_str(err) ||
        !yyjson_equals_str(yyjson_obj_get(root, "encoding"), "escaped-bytes")) return object(d, root, 0);
    if (!literal(d, "exit ") || !json_value(d, code) || !literal(d, "   signal ") || !json_value(d, signal)) return 0;
    if (yyjson_is_true(timeout) && !literal(d, "   timed out")) return 0;
    if (yyjson_is_true(cancelled) && !literal(d, "   cancelled")) return 0;
    if (!yyjson_equals_str(error, "none") && !(yyjson_is_true(cancelled) && yyjson_equals_str(error, "cancelled")) &&
        (!literal(d, "   ") || !json_value(d, error))) return 0;
    if (!literal(d, yyjson_is_true(incomplete) ? "   output incomplete" : "   captured")) return 0;
    if (yyjson_is_true(short_out) && !literal(d, "   stdout truncated")) return 0;
    if (yyjson_is_true(short_err) && !literal(d, "   stderr truncated")) return 0;
    return literal(d, " (escaped-bytes)\n") && (!yyjson_get_len(out) || preview(d, out)) &&
        (!yyjson_get_len(err) || (literal(d, "  stderr\n") && preview(d, err)));
}
/* Only exact known shapes have short forms. Added fields or ambiguous
 * file changes keep the complete field-by-field representation. */
static int summary(display_t *d, yyjson_val *root)
{
    size_t count = yyjson_obj_size(root);
    yyjson_val *content = yyjson_obj_get(root, "content"), *change = yyjson_obj_get(root, "change");
    if (count == 13) return process_summary(d, root);
    if (count == 5 && yyjson_is_str(yyjson_obj_get(root, "path")) && yyjson_is_str(content) &&
        yyjson_is_uint(yyjson_obj_get(root, "bytes")) && yyjson_is_uint(yyjson_obj_get(root, "offset")) &&
        yyjson_is_bool(yyjson_obj_get(root, "more"))) {
        return json_value(d, yyjson_obj_get(root, "path")) && literal(d, "   ") && json_value(d, yyjson_obj_get(root, "bytes")) &&
            literal(d, " bytes at ") && json_value(d, yyjson_obj_get(root, "offset")) &&
            literal(d, yyjson_is_true(yyjson_obj_get(root, "more")) ? "   more available\n" : "   end of file\n") && preview(d, content);
    }
    if (count == 6 && mu_json_object(change) && yyjson_obj_size(change) == 6 &&
        yyjson_is_true(yyjson_obj_get(root, "applied")) && yyjson_is_true(yyjson_obj_get(root, "durability_confirmed")) &&
        yyjson_is_false(yyjson_obj_get(root, "cleanup_pending")) && yyjson_equals_str(yyjson_obj_get(root, "error"), "none") &&
        yyjson_equals_str(yyjson_obj_get(root, "cleanup_error"), "none") && yyjson_is_str(yyjson_obj_get(change, "path")) &&
        yyjson_is_uint(yyjson_obj_get(change, "before_bytes")) && yyjson_is_uint(yyjson_obj_get(change, "after_bytes")) &&
        yyjson_is_str(yyjson_obj_get(change, "before_preview")) && yyjson_is_str(yyjson_obj_get(change, "after_preview")) &&
        yyjson_is_bool(yyjson_obj_get(change, "preview_truncated"))) {
        return literal(d, "Applied  ") && json_value(d, yyjson_obj_get(change, "path")) && literal(d, "   ") &&
            json_value(d, yyjson_obj_get(change, "before_bytes")) && literal(d, " → ") && json_value(d, yyjson_obj_get(change, "after_bytes")) &&
            literal(d, " bytes   durable, cleanup complete\n") &&
            literal(d, yyjson_is_true(yyjson_obj_get(change, "preview_truncated")) ? "  Preview truncated; display folded   /tools full\n" : "  Preview folded   /tools full\n");
    }
    return object(d, root, 0);
}
static int observation(display_t *d, mu_bytes_t output)
{
    mu_json_t json = {0};
    int ok;
    if (d->mode == MU_TUI_TOOLS_RAW) return add(d, output) && literal(d, "\n");
    if (mu_json_read(&json, output.data, output.size, MU_TASK_BYTES) &&
        mu_json_object(yyjson_doc_get_root(json.doc))) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        ok = d->mode == MU_TUI_TOOLS_COMPACT ? summary(d, root) : object(d, root, 0);
        mu_json_close(&json); return ok;
    }
    mu_json_close(&json);
    /* Opaque diagnostics may contain important facts anywhere. If parsing is
     * unavailable or the shape is unknown, do not fold an unclassified result. */
    return literal(d, "[raw payload; no structured projection]\n") &&
        (output.size == 0 ? literal(d, "(empty)\n") : add(d, output) && literal(d, "\n"));
}
int mu_tui_tool_present(wchar_t *out, size_t capacity, size_t *used,
    const mu_record_t *r, mu_tui_tool_view_t mode, int reviewing)
{
    display_t d = {out, capacity, used, mode};
    char label[160];
    const char *status;
    if (mode < MU_TUI_TOOLS_COMPACT || mode > MU_TUI_TOOLS_RAW) return 0;
    if (r->kind == MU_RECORD_ACTION) {
        if (r->data.action.arguments.size > MU_TASK_BYTES || r->data.action.name.size > MU_TASK_BYTES) return 0;
        if (mode == MU_TUI_TOOLS_COMPACT) return request(&d, &r->data.action, reviewing);
        (void)snprintf(label, sizeof(label), "[proposed turn=%zu model=%zu action=%zu] ", r->run_id, r->request_id, r->data.action.id);
        if (!literal(&d, label) || !add(&d, r->data.action.name)) return 0;
        if (reviewing) return literal(&d, "   See review below\n");
        return literal(&d, "\n") && add(&d, r->data.action.arguments) && literal(&d, "\n");
    }
    if (r->kind != MU_RECORD_OBSERVATION || r->data.observation.output.size > MU_TASK_BYTES) return 0;
    status = r->data.observation.status == MU_ACTION_OK ? "OK" : r->data.observation.status == MU_ACTION_DENIED ? "DENIED" : "ERROR";
    if (mode == MU_TUI_TOOLS_COMPACT) (void)snprintf(label, sizeof(label), "%s   ", status);
    else (void)snprintf(label, sizeof(label), "[observation turn=%zu request=%zu %s]\n", r->run_id, r->request_id, status);
    return literal(&d, label) && observation(&d, r->data.observation.output);
}
