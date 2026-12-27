#include "continue.h"
#include "decimal.h"
#include "shared/json.h"
#include "shared/text.h"
#include <stdlib.h>
#include <string.h>

void mu_tui_continue_clear(mu_tui_continue_t *s)
{
    free(s->json);
    *s = (mu_tui_continue_t){0};
}

/* Extract the operator's instructions from each envelope. Repeated
 * continuation flattens the earlier selection, never the containing USER
 * message (which could recursively import shell output, images and rules). */
static int instructions(yyjson_mut_doc *doc, yyjson_mut_val *rows, const mu_record_t *r, int first)
{
    mu_json_t json = {0};
    yyjson_val *root, *previous, *record, *records;
    yyjson_mut_val *row;
    const char *text;
    size_t i, count;
    int ok = 0;
    if (!mu_json_read(&json, r->data.user.data, r->data.user.size, MU_TASK_BYTES)) goto done;
    root = yyjson_doc_get_root(json.doc);
    text = mu_json_string(yyjson_obj_get(root, "task"));
    if (!text) goto done;
    previous = yyjson_arr_get_first(yyjson_obj_get(root, "handoff"));
    if (first && yyjson_equals_str(yyjson_obj_get(previous, "kind"), "mu_local_task")) {
        records = yyjson_obj_get(previous, "records");
        if (!yyjson_is_arr(records)) goto done;
        yyjson_arr_foreach(records, i, count, record) {
            yyjson_val *kind = yyjson_obj_get(record, "kind");
            if (!yyjson_equals_str(kind, "user") && !yyjson_equals_str(kind, "steering")) continue;
            if (!yyjson_mut_arr_append(rows, yyjson_val_mut_copy(doc, record))) goto done;
        }
    }
    row = yyjson_mut_obj(doc);
    ok = row && yyjson_mut_obj_add_str(doc, row, "kind", r->kind == MU_RECORD_STEERING ? "steering" : "user") &&
         yyjson_mut_obj_add_strcpy(doc, row, "body", text) && yyjson_mut_arr_append(rows, row);
done:
    mu_json_close(&json);
    return ok;
}

static int span(yyjson_mut_doc *doc, yyjson_mut_val *row, const char *key, mu_bytes_t data)
{
    return yyjson_mut_obj_add_strn(doc, row, key, data.size ? (const char *)data.data : "", data.size);
}

static int record(yyjson_mut_doc *doc, yyjson_mut_val *rows, const mu_record_t *r)
{
    yyjson_mut_val *row = yyjson_mut_obj(doc);
    if (!row || !yyjson_mut_obj_add_uint(doc, row, "run", r->run_id) ||
        !yyjson_mut_obj_add_uint(doc, row, "request", r->request_id) || !yyjson_mut_arr_append(rows, row)) return 0;
    if (r->kind == MU_RECORD_DECISION)
        return yyjson_mut_obj_add_str(doc, row, "kind", "decision") &&
            yyjson_mut_obj_add_uint(doc, row, "decision", r->data.decision.kind) &&
            span(doc, row, "body", r->data.decision.text);
    if (r->kind == MU_RECORD_ACTION)
        return yyjson_mut_obj_add_str(doc, row, "kind", "proposal") &&
            yyjson_mut_obj_add_uint(doc, row, "action", r->data.action.id) &&
            span(doc, row, "name", r->data.action.name) && span(doc, row, "arguments", r->data.action.arguments);
    return r->kind == MU_RECORD_OBSERVATION && yyjson_mut_obj_add_str(doc, row, "kind", "observation") &&
        yyjson_mut_obj_add_uint(doc, row, "model_request", r->data.observation.model_request_id) &&
        yyjson_mut_obj_add_uint(doc, row, "action", r->data.observation.action_id) &&
        yyjson_mut_obj_add_str(doc, row, "status", r->data.observation.status == MU_ACTION_OK ? "ok" :
            r->data.observation.status == MU_ACTION_DENIED ? "denied" : "error") &&
        span(doc, row, "body", r->data.observation.output);
}

static char *select_records(const mu_tui_snapshot_t *v, size_t from, size_t *length)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root = yyjson_mut_obj(doc), *rows = yyjson_mut_arr(doc);
    char *encoded = NULL;
    size_t i, omitted = 0;
    if (!root || !rows || !yyjson_mut_obj_add_str(doc, root, "kind", "mu_local_task") ||
        !yyjson_mut_obj_add_uint(doc, root, "source_run", v->run_id) ||
        !yyjson_mut_obj_add_int(doc, root, "finish", v->result.has_finish ? (int)v->result.finish : -1) ||
        !yyjson_mut_obj_add_uint(doc, root, "host_error", v->result.error) ||
        !yyjson_mut_obj_add_uint(doc, root, "pending_diagnostics", v->pending.count) ||
        !yyjson_mut_obj_add_str(doc, root, "coverage",
            "user text and selected published groups only; proposals without results are incomplete, never replay") ||
        !yyjson_mut_obj_add_val(doc, root, "records", rows)) goto done;
    for (i = 0; i < v->committed.count; ++i) {
        const mu_record_t *r = &v->committed.records[i];
        if (r->kind == MU_RECORD_USER || r->kind == MU_RECORD_STEERING) {
            if (!instructions(doc, rows, r, i == 0)) goto done;
        } else if (i < from) ++omitted;
        else if (!record(doc, rows, r)) goto done;
    }
    if (!yyjson_mut_obj_add_uint(doc, root, "omitted_records", omitted)) goto done;
    yyjson_mut_doc_set_root(doc, root);
    encoded = yyjson_mut_write(doc, 0, length);
done:
    yyjson_mut_doc_free(doc);
    return encoded;
}

const char *mu_tui_continue_preview(mu_tui_continue_t *s, const mu_tui_snapshot_t *v,
    const mu_receipt_t *receipt, const char *args, char *text, size_t capacity)
{
    mu_text_t out = {text, 0, capacity, 0};
    mu_budget_t b = receipt->budget;
    size_t n = 0, i, from = 0, extra = 0;
    int goal = !strcmp(args, "goal") || !strncmp(args, "goal ", 5);
    mu_tui_continue_clear(s);
    if (!v->done || !v->committed.count || v->committed.records[0].kind != MU_RECORD_USER)
        return "No stopped task with a published goal";
    if (goal) {
        args += args[4] ? 5 : 4;
        from = v->committed.count;
    }
    if (*args && (!b.granted || !mu_decimal(args, &extra) || extra > 128 || !mu_budget_add(&b, extra)))
        return "Usage: /continue [goal] [additional requests 1..128 for a metered task]";
    /* An automatic selection can omit older batches, never part of one.
     * Keep the latest observation and anything after it, even on failure. */
    for (;;) {
        s->json = select_records(v, from, &n);
        if (!s->json) return "Cannot encode current task";
        if (n <= MU_CONTEXT_ATTACHMENT_CAP) break;
        free(s->json); s->json = NULL;
        for (i = from + 1; i < v->committed.count; ++i) {
            const mu_record_t *r = &v->committed.records[i];
            if (r->kind == MU_RECORD_DECISION && r->data.decision.kind == MU_DECISION_ACTIONS) break;
        }
        if (i >= v->committed.count) return goal ? "User instructions exceed continuation capacity" :
            "Latest group exceeds continuation capacity. Review /continue goal to omit all tool groups";
        from = i;
    }
    mu_text_add(&out, "Continue task   Run %zu   %zu bytes   local preview\n", v->run_id, n);
    if (b.granted) mu_text_add(&out, "Requests   %zu charged   %zu added on confirmation   %zu available\n",
                          b.charged, extra, mu_budget_left(b));
    if (receipt->uncertain) mu_text_add(&out, "Unresolved effect. Read-only until /review\n");
    if (v->pending.count) mu_text_add(&out, "Unpublished diagnostics omitted. Inspect /activity\n");
    mu_text_add(&out, "Selected tool results may include old rules or skills.\n/continue send TASK   confirm exactly this history   Esc cancels\n%s\n", s->json);
    if (out.failed) { mu_tui_continue_clear(s); return "Cannot display continuation"; }
    s->run = v->run_id; s->extra = extra;
    return NULL;
}
