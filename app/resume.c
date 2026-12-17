#include "resume.h"
#include "shared/json.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const char *mu_resume_outcome(const mu_history_info_t *info)
{
    if (!info->stopped) return "interrupted";
    if (info->error != MU_HOST_NO_ERROR) return "host failed";
    switch (info->finish) {
    case MU_COMPLETED: return "completed";
    case MU_CANCELLED: return "cancelled";
    case MU_REFUSED: return "refused";
    case MU_MODEL_FAILURE: return "model failure";
    case MU_BUDGET_EXHAUSTED: return "budget exhausted";
    case MU_CAPACITY_EXHAUSTED: return "history full";
    default: return "stopped";
    }
}

typedef struct {
    mu_resume_t *out;
    size_t turn, rows;
    int overflow;
} selection_t;

static const char too_large[] =
    "History exceeds 98304 bytes. Use /resume ID FIRST LAST or /resume ID goal";

/* Store records are public facts, never provider messages. For USER and
 * STEERING take only the original task, so a second restart cannot forward
 * old root rules, Shell reports or recursively quoted previews. */
static int include_record(void *context, const char *line)
{
    selection_t *s = context;
    mu_resume_t *out = s->out;
    mu_json_t record = {0}, envelope = {0};
    yyjson_val *row, *kind, *id;
    yyjson_mut_doc *doc = NULL;
    char *encoded = NULL;
    const char *data = line;
    size_t n = strlen(data);
    int ok = 0;
    if (!mu_json_read(&record, line, n, 2u * 1024u * 1024u)) goto done;
    row = yyjson_doc_get_root(record.doc);
    if (!mu_json_tree(row)) goto done;
    kind = yyjson_obj_get(row, "kind");
    id = yyjson_obj_get(row, "turn");
    if (yyjson_equals_str(kind, "user")) ++s->turn;
    else if (!s->rows || s->turn < out->first) goto done;
    if (!s->turn || !yyjson_is_uint(id) || yyjson_get_uint(id) != s->turn) goto done;
    if (yyjson_equals_str(kind, "user") || yyjson_equals_str(kind, "steering")) {
        const char *body = mu_json_string(yyjson_obj_get(row, "body")), *task;
        yyjson_mut_val *copy;
        if (!body || !mu_json_read(&envelope, body, strlen(body), 2u * 1024u * 1024u)) goto done;
        task = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "task"));
        if (!task || !*task || !(doc = yyjson_mut_doc_new(NULL))) goto done;
        copy = yyjson_val_mut_copy(doc, row);
        if (!copy || !yyjson_mut_set_str(yyjson_mut_obj_get(copy, "body"), task)) goto done;
        encoded = yyjson_mut_val_write(copy, 0, &n);
        if (!encoded) goto done;
        data = encoded;
    }
    /* Keep room for the closing array and object. An explicit range is never
     * shortened. An automatic fallback starts from a fresh range and prefix. */
    if (n + (s->rows != 0) > MU_CONTEXT_ATTACHMENT_CAP - 2 - out->size) {
        s->overflow = 1;
        goto done;
    }
    if (s->rows++) out->json[out->size++] = ',';
    memcpy(out->json + out->size, data, n);
    out->size += n;
    ok = 1;
done:
    free(encoded);
    if (doc) yyjson_mut_doc_free(doc);
    mu_json_close(&envelope);
    mu_json_close(&record);
    return !ok;
}

static const char *build(mu_history_t *h, mu_resume_t *out, size_t first, size_t last)
{
    const mu_history_info_t *info = &out->source;
    const char *error = NULL;
    size_t index = 0, count = info->records;
    selection_t selection = {.out = out};
    int n = snprintf(out->json, sizeof(out->json),
        "{\"kind\":\"mu_session_history\",\"version\":1,\"session\":%zu,\"revision\":%zu,"
        "\"turns\":%zu,\"first\":%zu,\"last\":%zu,\"last_stop\":\"%s\","
        "\"coverage\":\"published records in range plus original task, excluding prior rules and attachments\","
        "\"records\":[", info->ref.session, info->ref.revision, info->turns, first, last, mu_resume_outcome(info));
    if (n < 0 || (size_t)n > MU_CONTEXT_ATTACHMENT_CAP - 2) return "Cannot encode session source";
    out->size = (size_t)n;
    out->first = first;
    out->last = last;
    if (first != 1) error = mu_history_read(h, info->ref, 0, 1, include_record, &selection);
    if (!error && first && (first > 1 || last != info->turns))
        error = mu_history_range(h, info->ref, first, last, &index, &count);
    if (!error && first) {
        selection.turn = first - 1;
        error = mu_history_read(h, info->ref, index, count, include_record, &selection);
    }
    if (error) return error == mu_history_sink_error && selection.overflow ? too_large : error;
    if (selection.turn != (last ? last : 1)) return "Incomplete session range";
    memcpy(out->json + out->size, "]}", 3);
    out->size += 2;
    return NULL;
}

const char *mu_resume_select(mu_history_t *h, size_t session, size_t first, size_t last,
                             int goal_only, mu_resume_t *out)
{
    int automatic = !first && !last && !goal_only;
    size_t recent;
    const char *error;
    if (!out || (!first && last) || (goal_only && (first || last))) return "Invalid resume range";
    error = mu_history_get(h, session, &out->source);
    if (error) return error;
    if (goal_only) return build(h, out, 0, 0);
    if (!last) last = out->source.turns;
    if (first > last || last > out->source.turns) return "Choose saved turn numbers in order";
    error = build(h, out, first ? first : 1, last);
    if (!automatic || error != too_large || last <= 1) return error;

    /* Keep intervening turns so later changes stay after their evidence.
     * The first and last turns already belong to the two other candidates. */
    error = mu_history_last_observation(h, out->source.ref, &recent);
    if (error) return error;
    if (recent > 1 && recent < last) {
        error = build(h, out, recent, last);
        if (error != too_large) return error;
    }
    return build(h, out, last, last);
}
