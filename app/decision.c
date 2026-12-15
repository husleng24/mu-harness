#include "decision.h"
#include <string.h>

typedef struct {
    mu_bytes_t key, value, tested, input;
    size_t result_record, input_record, revoked;
} state_t;

static int equal(mu_bytes_t a, mu_bytes_t b)
{
    return a.size == b.size && (!a.size || !memcmp(a.data, b.data, a.size));
}

static int text(mu_bytes_t s)
{
    return !s.size || (s.data && !memchr(s.data, 0, s.size));
}

static int valid(const mu_fact_t *f, mu_action_status_t status)
{
    if (!text(f->key) || !text(f->value) || (f->version.size && !f->version.data)) return 0;
    if (f->kind == MU_FACT_EVENT) return !f->version.size;
    if (status != MU_ACTION_OK) return 0;
    switch (f->kind) {
    case MU_FACT_RESULT: return f->key.size != 0;
    case MU_FACT_INPUT: return f->key.size && !f->value.size;
    case MU_FACT_REVOKE: return f->key.size && !f->value.size && !f->version.size;
    case MU_FACT_OMIT: return !f->key.size && !f->value.size && !f->version.size;
    default: return 0;
    }
}

/* The extractor may reuse its scratch for the very next observation. Versions
 * stay in the local pool, even though they do not appear in the projection. */
static int copy(yyjson_alc *pool, mu_bytes_t src, mu_bytes_t *dst)
{
    unsigned char *p;
    if (!src.size) { *dst = (mu_bytes_t){(const unsigned char *)"", 0}; return 1; }
    p = pool->malloc(pool->ctx, src.size);
    if (!p) return 0;
    memcpy(p, src.data, src.size);
    *dst = (mu_bytes_t){p, src.size};
    return 1;
}

static int update(yyjson_alc *pool, state_t *states, size_t *count, const mu_fact_t *f, size_t i)
{
    size_t j;
    state_t *s;
    for (j = 0; j < *count; ++j) if (equal(states[j].key, f->key)) break;
    s = &states[j];
    if (j == *count) {
        *s = (state_t){0};
        if (!copy(pool, f->key, &s->key)) return 0;
        ++*count;
    }
    if (f->kind == MU_FACT_REVOKE) {
        *s = (state_t){.key = s->key, .revoked = i};
        return 1;
    }
    s->revoked = 0;
    if (f->kind == MU_FACT_INPUT) {
        s->input_record = i;
        return copy(pool, f->version, &s->input);
    }
    s->result_record = i;
    return copy(pool, f->value, &s->value) && copy(pool, f->version, &s->tested);
}

static int field(yyjson_mut_doc *d, yyjson_mut_val *row, const char *name, mu_bytes_t value)
{
    return !value.size || yyjson_mut_obj_add_strncpy(d, row, name, (const char *)value.data, value.size);
}

/* Only expose named observations, never proposals, superseded results or an
 * entire journal range. A non-NULL reference can point to a zero-byte output. */
static int reference(struct mu_decision_snapshot *view, const mu_record_t *records,
                     yyjson_mut_val *row, const char *name, size_t i)
{
    return !i || (yyjson_mut_obj_add_uint(view->writer.doc, row, name, (uint64_t)i) &&
        copy(&view->writer.allocator, records[i].data.observation.output, &view->references[i]));
}

static int event(struct mu_decision_snapshot *view, const mu_record_t *records, const mu_action_t *action,
                 size_t i, const mu_fact_t *f, yyjson_mut_val *events)
{
    yyjson_mut_doc *d = view->writer.doc;
    yyjson_mut_val *row = yyjson_mut_obj(d);
    mu_action_status_t status = records[i].data.observation.status;
    return row && field(d, row, "tool", action->name) && field(d, row, "key", f->key) &&
        yyjson_mut_obj_add_str(d, row, "status", status == MU_ACTION_OK ? "ok" :
            status == MU_ACTION_ERROR ? "error" : "denied") &&
        field(d, row, "detail", f->value) && reference(view, records, row, "record", i) &&
        yyjson_mut_arr_append(events, row);
}

static int state(struct mu_decision_snapshot *view, const mu_record_t *records,
                 const state_t *s, yyjson_mut_val *rows)
{
    yyjson_mut_doc *d = view->writer.doc;
    yyjson_mut_val *row = yyjson_mut_obj(d);
    const char *applies = s->revoked ? "revoked" : !s->tested.size || !s->input.size ? "unknown" :
        equal(s->tested, s->input) ? "match" : "changed";
    return row && field(d, row, "key", s->key) && field(d, row, "last", s->value) &&
        yyjson_mut_obj_add_str(d, row, "applicability", applies) &&
        reference(view, records, row, "record", s->result_record) &&
        reference(view, records, row, "input_record", s->input_record) &&
        reference(view, records, row, "revoked_record", s->revoked) &&
        yyjson_mut_arr_append(rows, row);
}

mu_session_error_t mu_decision_build(struct mu_decision_snapshot *view,
    const mu_session_config_t *c, size_t model, const mu_context_t *source, size_t cut,
    mu_bytes_t *summary)
{
    const mu_record_t *records = source->records;
    const mu_decision_memory_t *memory = c->decision;
    size_t i, action = 0, count = 0, length, n = source->count;
    yyjson_alc *pool = &view->writer.allocator;
    yyjson_mut_doc *d;
    yyjson_mut_val *root, *events, *rows;
    yyjson_write_err error;
    state_t *states;
    char *encoded;
    /* Each observation has a distinct preceding action. Even with one large
     * batch, at most n/2 observations can introduce a new key. */
    if ((size_t)(uint64_t)n != n || n > (size_t)-1 / sizeof(*view->references) ||
        n/2 > (size_t)-1 / sizeof(*states) ||
        !mu_json_writer_open(&view->writer, c->json_workspace_bytes)) return MU_SESSION_RESOURCE;
    d = view->writer.doc;
    root = yyjson_mut_obj(d); events = yyjson_mut_arr(d); rows = yyjson_mut_arr(d);
    view->model = model; view->revision = n;
    view->references = pool->malloc(pool->ctx, n * sizeof(*view->references));
    states = pool->malloc(pool->ctx, (n/2) * sizeof(*states));
    if (!states || !view->references || !root || !events || !rows ||
        !yyjson_mut_obj_add_str(d, root, "kind", "mu_decision") ||
        !yyjson_mut_obj_add_uint(d, root, "source_revision", (uint64_t)n) ||
        !yyjson_mut_obj_add_uint(d, root, "first_record", (uint64_t)cut) ||
        !yyjson_mut_obj_add_val(d, root, "states", rows) ||
        !yyjson_mut_obj_add_val(d, root, "events", events)) return MU_SESSION_RESOURCE;
    for (i = 0; i < n; ++i) view->references[i] = (mu_bytes_t){0};

    /* mu_memory_check already proved positional pairing, including unequal
     * batches. Fold the raw suffix as well: it can change applicability or
     * revoke a fact. Independent suffix events already appear verbatim. */
    for (i = 1; i < n; ++i) {
        const mu_action_t *a;
        mu_fact_t f = {0};
        mu_result_t rc;
        if (records[i].kind == MU_RECORD_DECISION) action = i + 1;
        if (records[i].kind != MU_RECORD_OBSERVATION) continue;
        a = &records[action++].data.action;
        rc = memory->describe(memory->context, a, &records[i], &f);
        if (rc == MU_STORAGE_TOO_SMALL || rc == MU_SIZE_OVERFLOW) return MU_SESSION_RESOURCE;
        if (rc != MU_OK || !valid(&f, records[i].data.observation.status)) return MU_SESSION_POLICY;
        if (f.kind == MU_FACT_OMIT) continue;
        if (f.kind == MU_FACT_EVENT) {
            if (i < cut && !event(view, records, a, i, &f, events)) return MU_SESSION_RESOURCE;
        } else if (!update(pool, states, &count, &f, i)) return MU_SESSION_RESOURCE;
    }
    for (i = 0; i < count; ++i)
        if (!state(view, records, &states[i], rows)) return MU_SESSION_RESOURCE;
    encoded = yyjson_mut_val_write_opts(root, 0, pool, &length, &error);
    if (!encoded && error.code == YYJSON_WRITE_ERROR_INVALID_STRING) return MU_SESSION_POLICY;
    if (!encoded || length > c->summary_bytes) return MU_SESSION_RESOURCE;
    *summary = (mu_bytes_t){(const unsigned char *)encoded, length};
    return MU_SESSION_OK;
}

mu_result_t mu_decision_resolve(const mu_decision_memory_t *memory, const mu_request_t *request,
                                size_t revision, size_t record, mu_bytes_t *output)
{
    const struct mu_decision_snapshot *view;
    if (!memory || !request || !output || request->kind != MU_ACTION_REQUEST || !request->id)
        return MU_INVALID_ARGUMENT;
    view = memory->private_snapshot;
    if (!view) return MU_INVALID_STATE;
    if (request->data.action.model_request_id != view->model || revision != view->revision ||
        record >= revision || !view->references[record].data) return MU_REQUEST_MISMATCH;
    *output = view->references[record];
    return MU_OK;
}
