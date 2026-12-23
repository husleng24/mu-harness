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
    mu_tui_tool_source_t source;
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
static int known_change(yyjson_val *change)
{
    yyjson_val *offset = yyjson_obj_get(change, "preview_offset");
    yyjson_val *before = yyjson_obj_get(change, "before_preview"), *after = yyjson_obj_get(change, "after_preview");
    yyjson_val *left = yyjson_obj_get(change, "before_bytes"), *right = yyjson_obj_get(change, "after_bytes");
    yyjson_val *clipped = yyjson_obj_get(change, "preview_truncated");
    uint64_t start = yyjson_get_uint(offset);
    uint64_t a = yyjson_get_uint(left), b = yyjson_get_uint(right);
    return mu_json_object(change) && yyjson_obj_size(change) == (offset ? 7u : 6u) &&
        (!offset || yyjson_is_uint(offset)) && yyjson_is_uint(left) && yyjson_is_uint(right) &&
        mu_json_string(yyjson_obj_get(change, "path")) && mu_json_string(before) && mu_json_string(after) &&
        start <= a && start <= b &&
        yyjson_get_len(before) <= a - start && yyjson_get_len(after) <= b - start &&
        yyjson_is_bool(clipped) && yyjson_is_true(clipped) == (yyjson_get_len(before) < a || yyjson_get_len(after) < b);
}
static int diff_lines(display_t *d, const char *prefix, const char *s, size_t size, int truncated)
{
    while (size) {
        const char *lf = memchr(s, '\n', size);
        size_t n = lf ? (size_t)(lf - s) + 1 : size;
        if (!literal(d, prefix) || !add(d, (mu_bytes_t){(const unsigned char *)s, n})) return 0;
        if (!lf) return literal(d, truncated ? "\n\\ Preview ends here\n" : "\n\\ No final LF\n");
        s += n; size -= n;
    }
    return 1;
}
/* Left clipping makes a preview partial, but only right clipping hides
 * the final newline. Never consult the live workspace. */
static int preview_diff(display_t *d, yyjson_val *change)
{
    const char *a = mu_json_string(yyjson_obj_get(change, "before_preview"));
    const char *b = mu_json_string(yyjson_obj_get(change, "after_preview"));
    size_t left = strlen(a), right = strlen(b), start = 0, end = 0, i;
    uint64_t offset = yyjson_get_uint(yyjson_obj_get(change, "preview_offset"));
    int clipped = yyjson_is_true(yyjson_obj_get(change, "preview_truncated"));
    int a_cut = yyjson_get_uint(yyjson_obj_get(change, "before_bytes")) - offset > left;
    int b_cut = yyjson_get_uint(yyjson_obj_get(change, "after_bytes")) - offset > right;
    if (!literal(d, clipped ? "Preview diff (truncated)\n" : "Preview diff\n") ||
        !literal(d, offset || a_cut ? "--- before_preview (partial)\n" : "--- before_preview\n") ||
        !literal(d, offset || b_cut ? "+++ after_preview (partial)\n" : "+++ after_preview\n")) return 0;
    if (!strcmp(a, b))
        return literal(d, "No difference in stored previews\n") && diff_lines(d, "  ", a, left, a_cut || b_cut);
    for (i = 0; i < left && i < right && a[i] == b[i]; ++i)
        if (a[i] == '\n') start = i + 1;
    if (!a_cut && !b_cut) {
        for (i = 1; i <= left - start && i <= right - start && a[left - i] == b[right - i]; ++i)
            if ((i == left || a[left - i - 1] == '\n') && (i == right || b[right - i - 1] == '\n')) end = i;
    }
    return diff_lines(d, "  ", a, start, 0) &&
        diff_lines(d, "- ", a + start, left - start - end, a_cut) &&
        diff_lines(d, "+ ", b + start, right - start - end, b_cut) &&
        diff_lines(d, "  ", a + left - end, end, 0);
}
static int object(display_t *d, yyjson_val *root, yyjson_val *parent)
{
    yyjson_val *key, *value;
    size_t i, count;
    int metadata = 0;
    /* Show every metadata field before content, including future fields. Do not
     * infer success from applied, exit_code or anything inside an opaque result.
     * Only the known change object is expanded one level; other structures keep
     * their complete JSON representation, avoiding an unbounded UI tree walker. */
    yyjson_obj_foreach(root, i, count, key, value) {
        if (text_field(key, value) || change_field(key, value, parent != NULL)) continue;
        if ((metadata && !literal(d, " ")) || !json_value(d, key) || !literal(d, ":") || !json_value(d, value)) return 0;
        metadata = 1;
    }
    if (metadata && !literal(d, "\n")) return 0;
    if (parent && d->mode == MU_TUI_TOOLS_FULL && d->source == MU_TUI_COMMITTED &&
        yyjson_is_true(yyjson_obj_get(parent, "applied")) && known_change(root)) return preview_diff(d, root);
    if (yyjson_obj_size(root) == 0 && !literal(d, "{}\n")) return 0;
    yyjson_obj_foreach(root, i, count, key, value) {
        if (text_field(key, value)) {
            if (!json_value(d, key) || !literal(d, ":\n") ||
                !body(d, (mu_bytes_t){(const unsigned char *)yyjson_get_str(value), yyjson_get_len(value)})) return 0;
        } else if (change_field(key, value, parent != NULL)) {
            if (!literal(d, "\"change\":\n") || !object(d, value, root)) return 0;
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
    /* Preserve the distinction between literal paths, the exact Bash
     * script and its starting directory, including embedded newlines. */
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
    } else if (named(action->name, "bash") && yyjson_obj_size(root) == 2 &&
        yyjson_is_str(yyjson_obj_get(root, "command")) && yyjson_is_str(yyjson_obj_get(root, "cwd")) &&
        args.size <= PREVIEW_SCALARS) {
        ok = literal(d, "Bash (pipefail)  ") && json_value(d, yyjson_obj_get(root, "command")) &&
            literal(d, "   in ") && json_value(d, yyjson_obj_get(root, "cwd")) && literal(d, "\n");
    } else if (named(action->name, "apply_edits") && yyjson_obj_size(root) == 2 && yyjson_is_str(path) &&
        yyjson_is_arr(yyjson_obj_get(root, "edits"))) {
        ok = literal(d, "Apply edits  ") && json_value(d, path) && literal(d, folded);
    } else if (named(action->name, "write_file") && yyjson_is_str(path) && yyjson_obj_size(root) == 3 &&
        yyjson_is_str(content) && yyjson_is_bool(yyjson_obj_get(root, "overwrite"))) {
        ok = literal(d, yyjson_is_true(yyjson_obj_get(root, "overwrite")) ? "Write  " : "Create  ") &&
            json_value(d, path) && literal(d, folded);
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
static int known_stream(yyjson_val *value, yyjson_val *truncated, yyjson_val *suffix)
{
    if (suffix) return yyjson_is_str(value) && yyjson_is_true(truncated) && mu_json_object(suffix) &&
        yyjson_obj_size(suffix) == 2 && yyjson_is_str(yyjson_obj_get(suffix, "text")) &&
        yyjson_is_uint(yyjson_obj_get(suffix, "omitted_bytes"));
    return yyjson_is_str(value) || (yyjson_is_true(truncated) && mu_json_object(value) && yyjson_obj_size(value) == 3 &&
        yyjson_is_str(yyjson_obj_get(value, "head")) && yyjson_is_str(yyjson_obj_get(value, "tail")) &&
        yyjson_is_uint(yyjson_obj_get(value, "omitted_bytes")) && yyjson_get_uint(yyjson_obj_get(value, "omitted_bytes")) > 0);
}
static int preview_tail(display_t *d, yyjson_val *tail)
{
    const unsigned char *text = (const unsigned char *)yyjson_get_str(tail);
    size_t end = yyjson_get_len(tail), at = end, lines = 0, left = PREVIEW_SCALARS;
    /* A suffix is kept for its last lines. Count back over escaped-bytes
     * output, including the display escapes for raw tabs and CR. */
    while (at && left) {
        unsigned char ch = text[at - 1];
        size_t width = ch == '\t' || ch == '\r' ? 4u : 1u;
        if (ch == '\n' && at < end && ++lines == PREVIEW_LINES) break;
        if (width > left) break;
        left -= width;
        --at;
    }
    return (!at || literal(d, "  … display folded   /tools full\n")) && body(d, (mu_bytes_t){text + at, end - at});
}
static int preview_stream(display_t *d, yyjson_val *value, yyjson_val *suffix)
{
    yyjson_val *head, *tail, *gap;
    if (!suffix && yyjson_is_str(value)) return !yyjson_get_len(value) || preview(d, value);
    head = suffix ? value : yyjson_obj_get(value, "head");
    tail = suffix ? yyjson_obj_get(suffix, "text") : yyjson_obj_get(value, "tail");
    gap = yyjson_obj_get(suffix ? suffix : value, "omitted_bytes");
    return (!yyjson_get_len(head) || preview(d, head)) &&
        literal(d, "  … ") && json_value(d, gap) && literal(d, " bytes omitted\n") &&
        (!yyjson_get_len(tail) || preview_tail(d, tail));
}
static int process_summary(display_t *d, yyjson_val *root)
{
    yyjson_val *code = yyjson_obj_get(root, "exit_code"), *signal = yyjson_obj_get(root, "signal");
    yyjson_val *out = yyjson_obj_get(root, "stdout"), *err = yyjson_obj_get(root, "stderr");
    yyjson_val *error = yyjson_obj_get(root, "error"), *launch = yyjson_obj_get(root, "launch_errno");
    yyjson_val *timeout = yyjson_obj_get(root, "timed_out"), *cancelled = yyjson_obj_get(root, "cancelled");
    yyjson_val *incomplete = yyjson_obj_get(root, "output_incomplete");
    yyjson_val *short_out = yyjson_obj_get(root, "stdout_truncated"), *short_err = yyjson_obj_get(root, "stderr_truncated");
    yyjson_val *out_tail = yyjson_obj_get(root, "stdout_tail"), *err_tail = yyjson_obj_get(root, "stderr_tail");
    yyjson_val *job = yyjson_obj_get(root, "log_job");
    int utf8 = yyjson_equals_str(yyjson_obj_get(root, "encoding"), "utf-8");
    if ((job && !mu_json_string(job)) ||
        yyjson_obj_size(root) != 13u + (out_tail ? 1u : 0u) + (err_tail ? 1u : 0u) + (job ? 1u : 0u))
        return object(d, root, NULL);
    if (!yyjson_is_true(yyjson_obj_get(root, "started")) || !yyjson_is_uint(launch) || yyjson_get_uint(launch) != 0 ||
        !(yyjson_is_int(code) || yyjson_is_null(code)) || !yyjson_is_uint(signal) || !yyjson_is_str(error) ||
        !yyjson_is_bool(timeout) || !yyjson_is_bool(cancelled) || !yyjson_is_bool(incomplete) ||
        !yyjson_is_bool(short_out) || !yyjson_is_bool(short_err) ||
        !known_stream(out, short_out, out_tail) || !known_stream(err, short_err, err_tail) ||
        (!utf8 && !yyjson_equals_str(yyjson_obj_get(root, "encoding"), "escaped-bytes"))) return object(d, root, NULL);
    /* UTF-8 is only a complete-stream representation. Unknown combinations
     * retain their full JSON instead of entering the byte-oriented tail view. */
    if (utf8 && (!yyjson_is_str(out) || !yyjson_is_str(err) || out_tail || err_tail ||
        yyjson_is_true(short_out) || yyjson_is_true(short_err) || yyjson_is_true(incomplete))) return object(d, root, NULL);
    if (!literal(d, "exit ") || !json_value(d, code) || !literal(d, "   signal ") || !json_value(d, signal)) return 0;
    if (yyjson_is_true(timeout) && !literal(d, "   timed out")) return 0;
    if (yyjson_is_true(cancelled) && !literal(d, "   cancelled")) return 0;
    if (!yyjson_equals_str(error, "none") && !(yyjson_is_true(cancelled) && yyjson_equals_str(error, "cancelled")) &&
        (!literal(d, "   ") || !json_value(d, error))) return 0;
    if (!literal(d, yyjson_is_true(incomplete) ? "   output incomplete" : "   captured")) return 0;
    if (yyjson_is_true(short_out) && !literal(d, "   stdout truncated")) return 0;
    if (yyjson_is_true(short_err) && !literal(d, "   stderr truncated")) return 0;
    if (job && (!literal(d, "   log ") || !json_value(d, job))) return 0;
    return literal(d, utf8 ? " (utf-8)\n" : " (escaped-bytes)\n") && preview_stream(d, out, out_tail) &&
        ((!err_tail && yyjson_equals_str(err, "")) || (literal(d, "  stderr\n") && preview_stream(d, err, err_tail)));
}
static int known_matches(yyjson_val *rows)
{
    yyjson_val *row;
    size_t i, count;
    if (!yyjson_is_arr(rows)) return 0;
    yyjson_arr_foreach(rows, i, count, row) {
        yyjson_val *type = yyjson_obj_get(row, "type");
        int file = yyjson_equals_str(type, "file");
        if (!mu_json_object(row) || !mu_json_string(yyjson_obj_get(row, "path"))) return 0;
        if (yyjson_obj_size(row) == 2 && (file || yyjson_equals_str(type, "directory"))) continue;
        if (!file || yyjson_obj_size(row) != 7 || !yyjson_is_uint(yyjson_obj_get(row, "line")) ||
            !yyjson_is_uint(yyjson_obj_get(row, "match_offset")) || !yyjson_is_uint(yyjson_obj_get(row, "offset")) ||
            !yyjson_is_uint(yyjson_obj_get(row, "length")) || !mu_json_string(yyjson_obj_get(row, "snippet"))) return 0;
    }
    return 1;
}
/* Only exact known shapes have short forms. Added fields or ambiguous
 * file changes keep the complete field-by-field representation. */
static int summary(display_t *d, yyjson_val *root)
{
    size_t count = yyjson_obj_size(root);
    yyjson_val *content = yyjson_obj_get(root, "content"), *change = yyjson_obj_get(root, "change");
    yyjson_val *matches = yyjson_obj_get(root, "matches"), *gap = yyjson_obj_get(root, "first_gap");
    yyjson_val *pruned = yyjson_obj_get(root, "node_modules_pruned");
    yyjson_val *next = yyjson_obj_get(root, "next_offset"), *more = yyjson_obj_get(root, "more");
    yyjson_val *offset = yyjson_obj_get(root, "offset"), *bytes = yyjson_obj_get(root, "bytes");
    if (count == (pruned ? 11u : 10u) && (!pruned || yyjson_is_uint(pruned)) &&
        known_matches(matches) && yyjson_is_bool(yyjson_obj_get(root, "complete")) &&
        yyjson_is_uint(yyjson_obj_get(root, "scanned")) && yyjson_is_uint(yyjson_obj_get(root, "skipped")) &&
        yyjson_is_uint(yyjson_obj_get(root, "excluded")) && yyjson_is_bool(yyjson_obj_get(root, "entry_limit")) &&
        yyjson_is_bool(yyjson_obj_get(root, "depth_limit")) && yyjson_is_bool(yyjson_obj_get(root, "byte_limit")) &&
        yyjson_is_bool(yyjson_obj_get(root, "truncated")) && (yyjson_is_null(gap) || mu_json_object(gap))) {
        yyjson_val *key, *value;
        size_t i;
        char label[64];
        (void)snprintf(label, sizeof(label), "Matches %zu   %s\n", yyjson_arr_size(matches),
            yyjson_is_true(yyjson_obj_get(root, "complete")) ? "complete" : "partial");
        if (!literal(d, label)) return 0;
        /* Only the rows fold. Keep all limits and the first gap visible. */
        yyjson_obj_foreach(root, i, count, key, value) {
            if (value == matches || yyjson_equals_str(key, "complete")) continue;
            if (!json_value(d, key) || !literal(d, ":") || !json_value(d, value) || !literal(d, " ")) return 0;
        }
        return literal(d, yyjson_arr_size(matches) ? "\n  Matches folded   /tools full\n" : "\n");
    }
    if (count >= 13 && count <= 16) return process_summary(d, root);
    if (count == (next ? 6u : 5u) && yyjson_is_str(yyjson_obj_get(root, "path")) && yyjson_is_str(content) &&
        yyjson_is_uint(bytes) && yyjson_is_uint(offset) && yyjson_is_bool(more) &&
        (!next || (yyjson_is_true(more) && yyjson_is_uint(next) && yyjson_get_uint(next) > yyjson_get_uint(offset) &&
                   yyjson_get_uint(next) - yyjson_get_uint(offset) == yyjson_get_uint(bytes)))) {
        return json_value(d, yyjson_obj_get(root, "path")) && literal(d, "   ") && json_value(d, bytes) &&
            literal(d, " bytes at ") && json_value(d, offset) &&
            literal(d, yyjson_is_true(more) ? "   more available" : "   end of file") &&
            (!next || (literal(d, " at ") && json_value(d, next))) && literal(d, "\n") && preview(d, content);
    }
    if (count == 6 && known_change(change) &&
        yyjson_is_true(yyjson_obj_get(root, "applied")) && yyjson_is_true(yyjson_obj_get(root, "durability_confirmed")) &&
        yyjson_is_false(yyjson_obj_get(root, "cleanup_pending")) && yyjson_equals_str(yyjson_obj_get(root, "error"), "none") &&
        yyjson_equals_str(yyjson_obj_get(root, "cleanup_error"), "none")) {
        return literal(d, "Applied  ") && json_value(d, yyjson_obj_get(change, "path")) && literal(d, "   ") &&
            json_value(d, yyjson_obj_get(change, "before_bytes")) && literal(d, " → ") && json_value(d, yyjson_obj_get(change, "after_bytes")) &&
            literal(d, " bytes   durable, cleanup complete\n") &&
            literal(d, yyjson_is_true(yyjson_obj_get(change, "preview_truncated")) ? "  Preview truncated; display folded   /tools full\n" : "  Preview folded   /tools full\n");
    }
    return object(d, root, NULL);
}
static int observation(display_t *d, mu_bytes_t output)
{
    mu_json_t json = {0};
    int ok;
    if (d->mode == MU_TUI_TOOLS_RAW) return add(d, output) && literal(d, "\n");
    if (mu_json_read(&json, output.data, output.size, MU_TASK_BYTES) &&
        mu_json_object(yyjson_doc_get_root(json.doc))) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        ok = d->mode == MU_TUI_TOOLS_COMPACT ? summary(d, root) : object(d, root, NULL);
        mu_json_close(&json); return ok;
    }
    mu_json_close(&json);
    /* Opaque diagnostics may contain important facts anywhere. If parsing is
     * unavailable or the shape is unknown, do not fold an unclassified result. */
    return literal(d, "[raw payload; no structured projection]\n") &&
        (output.size == 0 ? literal(d, "(empty)\n") : add(d, output) && literal(d, "\n"));
}
int mu_tui_shell_present(wchar_t *out, size_t capacity, size_t *used,
    mu_bytes_t report, mu_tui_tool_view_t mode)
{
    display_t d = {out, capacity, used, mode == MU_TUI_TOOLS_RAW ? mode : MU_TUI_TOOLS_FULL, MU_TUI_DIAGNOSTIC};
    return report.size <= MU_TASK_BYTES && observation(&d, report);
}
int mu_tui_tool_present(wchar_t *out, size_t capacity, size_t *used,
    const mu_record_t *r, mu_tui_tool_view_t mode, mu_tui_tool_source_t source)
{
    display_t d = {out, capacity, used, mode, source};
    int reviewing = source == MU_TUI_REVIEWING;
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
