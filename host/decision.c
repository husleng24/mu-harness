#include "decision.h"
#include "shared/recheck.h"
#include <string.h>

typedef struct result {
    mu_bytes_t value, version;
    size_t record;
    struct result *older;
} result_t;

/* Every candidate counts towards the group budget. Only a candidate
 * that could appear in the summary needs its own copy of the text. */
typedef struct {
    const char *text;
    size_t size;
} display_t;

/* Historical access is independent of version matching. An observation
 * need not prove its inputs are still current to describe what was read. */
typedef struct retained {
    size_t record;
    const struct retained *older;
} retained_t;

typedef struct mu_decision_state {
    mu_bytes_t key, input;
    display_t full_value, excerpt;
    size_t input_record;
    /* A withdrawal clears the input. Only a known input can have an
     * interrupted recheck. The two never coexist, even on rollback. */
    union {
        size_t revoked;                         /* input.size == 0 */
        const mu_decision_evidence_t *attempt;  /* input.size != 0 */
    } block;
    result_t last;
    const retained_t *retained;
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
    size_t i;
    if (f->source_count && (!f->sources || f->source_count > (size_t)-1 / sizeof(*f->sources) ||
        status == MU_ACTION_DENIED || (f->kind != MU_FACT_EVENT && f->kind != MU_FACT_RESULT))) return 0;
    for (i = 0; i < f->source_count; ++i) {
        const mu_fact_source_t *source = &f->sources[i];
        if (!source->name.size || !text(source->name) || !text(source->content)) return 0;
    }
    if (!text(f->key) || !text(f->value) || (f->version.size && !f->version.data)) return 0;
    if (f->full_value.size && (f->kind != MU_FACT_RESULT || !f->value.size || !text(f->full_value))) return 0;
    if (f->excerpt.size && (!f->full_value.size || !text(f->excerpt))) return 0;
    if (f->kind == MU_FACT_EVENT)
        return !f->version.size || (status == MU_ACTION_ERROR && f->key.size);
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

static int display(yyjson_alc *pool, mu_bytes_t src, size_t limit, display_t *out)
{
    mu_bytes_t body = {0};
    if (src.size <= limit && !copy(pool, src, &body)) return 0;
    *out = (display_t){(const char *)body.data, src.size};
    return 1;
}

/* Each same-key update supersedes the private interruption. The public
 * events own their copies, and no query can borrow ours during the fold. */
static int update_attempt(yyjson_alc *pool, state_t *s, const mu_fact_t *f, size_t i)
{
    static const mu_decision_evidence_t unknown = {0};
    const mu_decision_evidence_t *old = s->block.attempt;
    mu_decision_evidence_t *error;
    if (old && old != &unknown) {
        if (old->value.size) pool->free(pool->ctx, (void *)old->value.data);
        pool->free(pool->ctx, (void *)old);
    }
    s->block.attempt = NULL;
    if (f->kind != MU_FACT_EVENT) return 1;
    /* Only a keyed error may supply a version. Other attempts still
     * prevent falling back to an earlier result for this interval. */
    if (!equal(s->input, f->version)) {
        s->block.attempt = &unknown;
        return 1;
    }
    error = pool->malloc(pool->ctx, sizeof(*error));
    if (!error) return 0;
    *error = (mu_decision_evidence_t){.kind = MU_EVIDENCE_ERROR, .record = i};
    s->block.attempt = error;
    return copy(pool, f->value, &error->value);
}

static int update(yyjson_alc *pool, state_t *states, size_t *count, const mu_fact_t *f,
                  size_t i, size_t display_limit, int retain)
{
    size_t j;
    state_t *s;
    for (j = 0; j < *count; ++j) if (equal(states[j].key, f->key)) break;
    s = &states[j];
    if (j < *count && s->input.size && !update_attempt(pool, s, f, i)) return 0;
    if (f->kind == MU_FACT_EVENT) return 1;
    if (j == *count) {
        *s = (state_t){0};
        if (!copy(pool, f->key, &s->key)) return 0;
        ++*count;
    }
    if (f->kind == MU_FACT_REVOKE) {
        *s = (state_t){.key = s->key, .block.revoked = i};
        return 1;
    }
    if (f->kind == MU_FACT_INPUT) {
        s->input_record = i;
        if (!copy(pool, f->version, &s->input)) return 0;
    }
    if (s->input.size) s->block.attempt = NULL;
    else s->block.revoked = 0;
    if (f->kind == MU_FACT_INPUT) return 1;

    if (retain) {
        retained_t *entry = pool->malloc(pool->ctx, sizeof(*entry));
        if (!entry) return 0;
        *entry = (retained_t){i, s->retained};
        s->retained = entry;
    }

    /* A subsequent INPUT can return to a previously tested version. Retain
     * the already copied spans only when switching between known versions.
     * A result without a version might supersede any of them. */
    if (!f->version.size) s->last.older = NULL;
    else if (s->last.version.size && !equal(s->last.version, f->version)) {
        result_t *prior = pool->malloc(pool->ctx, sizeof(*prior));
        if (!prior) return 0;
        *prior = s->last;
        s->last.older = prior;
    }
    s->last.record = i;
    return copy(pool, f->value, &s->last.value) && copy(pool, f->version, &s->last.version) &&
        display(pool, f->full_value, display_limit, &s->full_value) &&
        display(pool, f->excerpt, display_limit, &s->excerpt);
}

static int field(yyjson_mut_doc *d, yyjson_mut_val *row, const char *name, mu_bytes_t value)
{
    return !value.size || yyjson_mut_obj_add_strncpy(d, row, name, (const char *)value.data, value.size);
}

/* Fold documents separately from results. Newer raw observations suppress
 * the older document too, but need no second copy in the summary. */
static int update_sources(yyjson_mut_doc *d, yyjson_mut_val **map, const mu_fact_t *f, size_t record, size_t cut)
{
    size_t i;
    for (i = 0; i < f->source_count; ++i) {
        const mu_fact_source_t *s = &f->sources[i];
        const char *name = (const char *)s->name.data;
        yyjson_mut_val *key, *entry;
        if (record >= cut) {
            if (*map) (void)yyjson_mut_obj_remove_keyn(*map, name, s->name.size);
            continue;
        }
        if (!*map && !(*map = yyjson_mut_obj(d))) return 0;
        key = yyjson_mut_strncpy(d, name, s->name.size);
        entry = yyjson_mut_obj(d);
        if (!key || !entry || !yyjson_mut_obj_add_uint(d, entry, "observed_at", (uint64_t)record) ||
            !(s->content.data ? yyjson_mut_obj_add_strncpy(d, entry, "content",
                (const char *)s->content.data, s->content.size) : yyjson_mut_obj_add_null(d, entry, "content")) ||
            !yyjson_mut_obj_put(*map, key, entry)) return 0;
    }
    return 1;
}

/* Only expose named observations, never proposals or an entire
 * journal range. A non-NULL reference can point to a zero-byte output. */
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

static mu_decision_evidence_t observed(const result_t *r)
{
    if (!r->record) return (mu_decision_evidence_t){0};
    return (mu_decision_evidence_t){.kind = MU_EVIDENCE_RESULT, .record = r->record, .value = r->value};
}

/* The public row and a CURRENT query share the rollback search. A strict
 * recheck must stop at the latest attempt, even when an older version fits. */
static mu_decision_evidence_t select_result(const state_t *s, mu_evidence_time_t when)
{
    const result_t *r = &s->last;
    if (when == MU_EVIDENCE_LATEST) return observed(r);
    if (!s->input.size) return (mu_decision_evidence_t){0};
    if (when == MU_EVIDENCE_AFTER_INPUT) {
        mu_evidence_kind_t kind;
        if (s->block.attempt) return *s->block.attempt;
        kind = mu_recheck_kind(s->input_record, r->record, r->version.size != 0, equal(r->version, s->input));
        if (kind == MU_EVIDENCE_RESULT) return observed(r);
        return (mu_decision_evidence_t){.kind = kind, .record = kind == MU_EVIDENCE_UNKNOWN ? 0 : s->input_record};
    }
    if (!r->version.size) return (mu_decision_evidence_t){0};
    do {
        if (equal(r->version, s->input)) return observed(r);
        r = r->older;
    } while (r);
    return (mu_decision_evidence_t){.kind = MU_EVIDENCE_CHANGED, .record = s->input_record};
}

/* Only the final fold may publish references. Keep one key and an ordered
 * list of observation IDs, sharing identical bytes across consecutive reads. */
static int history(struct mu_decision_snapshot *view, const mu_record_t *records,
                   const state_t *s, yyjson_mut_val *row)
{
    const retained_t *entry = s->retained;
    yyjson_mut_doc *d = view->writer.doc;
    yyjson_mut_val *ids;
    size_t next = s->last.record;
    if (entry && entry->record == next) entry = entry->older;
    if (!entry) return 1;
    ids = yyjson_mut_arr(d);
    if (!ids || !yyjson_mut_obj_add_val(d, row, "prior_records", ids)) return 0;
    for (; entry; entry = entry->older) {
        size_t i = entry->record;
        mu_bytes_t output = records[i].data.observation.output;
        if (!yyjson_mut_arr_prepend(ids, yyjson_mut_uint(d, (uint64_t)i))) return 0;
        if (equal(output, view->references[next])) view->references[i] = view->references[next];
        else if (!copy(&view->writer.allocator, output, &view->references[i])) return 0;
        next = i;
    }
    return 1;
}

static int state(struct mu_decision_snapshot *view, const mu_record_t *records,
                 const state_t *s, yyjson_mut_val *rows)
{
    yyjson_mut_doc *d = view->writer.doc;
    yyjson_mut_val *row = yyjson_mut_obj(d);
    const result_t *last = &s->last;
    mu_decision_evidence_t match = select_result(s, MU_EVIDENCE_CURRENT);
    size_t revoked = s->input.size ? 0 : s->block.revoked;
    const char *applies = revoked ? "revoked" : match.kind == MU_EVIDENCE_UNKNOWN ? "unknown" :
        match.record == last->record ? "match" : "changed";
    if (!row || !field(d, row, "key", s->key) || !field(d, row, "last", last->value) ||
        !yyjson_mut_obj_add_str(d, row, "applicability", applies) ||
        !reference(view, records, row, "record", last->record) || !history(view, records, s, row) ||
        !reference(view, records, row, "input_record", s->input_record) ||
        !reference(view, records, row, "revoked_record", revoked)) return 0;
    /* Applicability still describes last. Expose only the newest different
     * match, never the intermediate results in the private chain. */
    if (match.kind == MU_EVIDENCE_RESULT && match.record != last->record) {
        yyjson_mut_val *current = yyjson_mut_obj(d);
        if (!current || !field(d, current, "value", match.value) ||
            !reference(view, records, current, "record", match.record) ||
            !yyjson_mut_obj_add_val(d, row, "current", current)) return 0;
    }
    return yyjson_mut_arr_append(rows, row);
}

/* A valid but oversized rendering is different from an encoding failure.
 * Keep the previous serialized bytes intact until a whole alternative fits. */
static mu_session_error_t render(yyjson_alc *pool, yyjson_mut_val *root, size_t limit,
                                 mu_bytes_t *out, size_t *rejected)
{
    yyjson_write_err error;
    size_t length;
    char *encoded = yyjson_mut_val_write_opts(root, 0, pool, &length, &error);
    if (rejected) *rejected = 0;
    if (!encoded) return error.code == YYJSON_WRITE_ERROR_INVALID_STRING ? MU_SESSION_POLICY : MU_SESSION_RESOURCE;
    if (length > limit) {
        if (rejected) *rejected = length;
        pool->free(pool->ctx, encoded);
    } else *out = (mu_bytes_t){(const unsigned char *)encoded, length};
    return MU_SESSION_OK;
}

/* Only a fully encoded, oversized index needs this pass. A repeated key
 * says nothing about the result of another execution. Share its spelling
 * with the earliest explicit occurrence, never its detail or lookup.
 * Zero means no shareable key. A negative result means allocation failed. */
static int share_event_keys(yyjson_mut_doc *doc, yyjson_mut_val *events)
{
    yyjson_mut_val *row, *first;
    size_t i, n, j, count;
    int changed = 0;
    yyjson_mut_arr_foreach(events, i, n, row) {
        yyjson_mut_val *key = yyjson_mut_obj_get(row, "key");
        /* Even a 20-digit record plus the longer field name must fit
         * inside the old string field, independent of JSON escaping. */
        if (!key || yyjson_mut_get_len(key) < sizeof("key_from_record") - sizeof("key") + 20u) continue;
        yyjson_mut_arr_foreach(events, j, count, first) {
            if (j == i) break;
            if (!yyjson_mut_equals(key, yyjson_mut_obj_get(first, "key")) ||
                !yyjson_mut_equals(yyjson_mut_obj_get(row, "tool"), yyjson_mut_obj_get(first, "tool"))) continue;
            if (!yyjson_mut_obj_rename_key(doc, row, "key", "key_from_record") ||
                !yyjson_mut_set_uint(key, yyjson_mut_get_uint(yyjson_mut_obj_get(first, "record")))) return -1;
            changed = 1;
            break;
        }
    }
    return changed;
}

/* A source body may be larger than the detail budget on its own. Either
 * show all of them or leave exact names for rereading. Never collapse a
 * deletion, an empty file and a body withheld for size into one value. */
static mu_session_error_t compact_view(struct mu_decision_snapshot *view, yyjson_mut_val *root, size_t capacity,
                                       size_t limit, mu_bytes_t *out)
{
    mu_json_writer_t *writer = &view->writer;
    yyjson_alc *pool = &writer->allocator;
    yyjson_mut_val *map = yyjson_mut_obj_get(root, "sources"), *key, *entry;
    mu_bytes_t bodies = {0};
    mu_session_error_t rc;
    size_t i, count;
    int shared;
    if (map) {
        rc = render(pool, map, limit, &bodies, NULL);
        if (rc != MU_SESSION_OK) return rc;
        if (bodies.size) {
            pool->free(pool->ctx, (void *)bodies.data);
            rc = render(pool, root, capacity, out, NULL);
            if (rc != MU_SESSION_OK || out->size) return rc;
        }
        yyjson_mut_obj_foreach(map, i, count, key, entry) {
            yyjson_mut_val *content = yyjson_mut_obj_get(entry, "content");
            if (!yyjson_mut_is_str(content) || !yyjson_mut_get_len(content)) continue;
            if (!yyjson_mut_obj_remove_key(entry, "content") ||
                !yyjson_mut_obj_add_bool(writer->doc, entry, "omitted", 1)) return MU_SESSION_RESOURCE;
        }
    }
    rc = render(pool, root, capacity, out, &view->rejected_index_bytes);
    if (rc != MU_SESSION_OK || out->size) return rc;
    shared = share_event_keys(writer->doc, yyjson_mut_obj_get(root, "events"));
    if (shared < 0) view->rejected_index_bytes = 0;
    if (shared <= 0) return MU_SESSION_RESOURCE;
    return render(pool, root, capacity, out, &view->rejected_index_bytes);
}

static mu_session_error_t encode(struct mu_decision_snapshot *view, yyjson_mut_val *root, yyjson_mut_val *rows,
                                  const state_t *states, size_t capacity, size_t limit, size_t cut, mu_bytes_t *summary)
{
    yyjson_alc *pool = &view->writer.allocator;
    yyjson_mut_val *row;
    size_t i, count, remaining = limit;
    int expand = 0, selected = 0;
    mu_bytes_t compact = {0}, full_view = {0};
    mu_session_error_t rc = compact_view(view, root, capacity, limit, &compact);
    if (rc != MU_SESSION_OK) return rc;
    if (!compact.size) return MU_SESSION_RESOURCE;
    *summary = compact;

    /* Include the raw suffix in the full-text budget. This avoids repeatedly
     * sending a short-lived subset as long ranges leave the window. */
    if (compact.size > limit) remaining = 0;
    yyjson_mut_arr_foreach(rows, i, count, row) {
        display_t full = states[i].full_value;
        if (full.size > remaining) { expand = 0; break; }
        remaining -= full.size;
        if (full.size && states[i].last.record < cut) expand = 1;
    }
    if (expand) {
        yyjson_mut_arr_foreach(rows, i, count, row) {
            display_t full = states[i].full_value;
            if (!full.size || states[i].last.record >= cut) continue;
            if (!yyjson_mut_set_strn(yyjson_mut_obj_get(row, "last"), full.text, full.size))
                return MU_SESSION_POLICY;
        }
        rc = render(pool, root, limit, &full_view, NULL);
        if (rc != MU_SESSION_OK) return rc;
        if (full_view.size) { *summary = full_view; return MU_SESSION_OK; }
    }

    /* Restore compact last values after a miss caused by JSON escaping.
     * An excerpt stays beside its original reference, never in place of a
     * complete result. Charge only the encoded increment for selected lines:
     * unrelated keys may fill the index without making those lines irrelevant.
     * Bound before addition. Do not pick winners by insertion order. */
    remaining = capacity - compact.size;
    if (remaining > limit) remaining = limit;
    limit = compact.size + remaining;
    yyjson_mut_arr_foreach(rows, i, count, row) {
        const state_t *s = &states[i];
        if (!s->full_value.size || s->last.record >= cut) continue;
        if (expand && !yyjson_mut_set_strn(yyjson_mut_obj_get(row, "last"),
                                          (const char *)s->last.value.data, s->last.value.size))
            return MU_SESSION_POLICY;
        if (!s->excerpt.size) continue;
        if (s->excerpt.size > remaining) return MU_SESSION_OK;
        remaining -= s->excerpt.size;
        if (!yyjson_mut_obj_add_strn(view->writer.doc, row, "excerpt", s->excerpt.text, s->excerpt.size))
            return MU_SESSION_RESOURCE;
        selected = 1;
    }
    return selected ? render(pool, root, limit, summary, NULL) : MU_SESSION_OK;
}

mu_session_error_t mu_decision_build(struct mu_decision_snapshot *view,
    const mu_session_config_t *c, mu_memory_mode_t mode, const mu_context_t *source, size_t cut,
    mu_bytes_t *summary)
{
    const mu_record_t *records = source->records;
    const mu_decision_memory_t *memory = c->decision;
    size_t i, action = 0, count = 0, n = source->count;
    size_t detail = memory->detail_bytes;
    int have_inputs = 0;
    yyjson_alc *pool = &view->writer.allocator;
    yyjson_mut_doc *d;
    yyjson_mut_val *root, *events, *rows, *sources = NULL;
    state_t *states;
    view->rejected_index_bytes = 0;
    if (!detail || detail > c->summary_bytes) detail = c->summary_bytes;
    /* Each observation has a distinct preceding action. Even with one large
     * batch, at most n/2 observations can introduce a new key. */
    if ((size_t)(uint64_t)n != n || n > (size_t)-1 / sizeof(*view->references) ||
        n/2 > (size_t)-1 / sizeof(*states) ||
        !mu_json_writer_open(&view->writer, c->json_workspace_bytes)) return MU_SESSION_RESOURCE;
    d = view->writer.doc;
    root = yyjson_mut_obj(d); events = yyjson_mut_arr(d); rows = yyjson_mut_arr(d);
    view->historical = mode == MU_MEMORY_CHECKPOINT || mode == MU_MEMORY_NATIVE;
    view->revision = n;
    view->references = pool->malloc(pool->ctx, n * sizeof(*view->references));
    states = pool->malloc(pool->ctx, (n/2) * sizeof(*states));
    /* Events only append as the window advances. A repeated read can
     * replace even the first state, so put it after that stable prefix.
     * Keep both changing coordinates last, as in the envelope. */
    if (!states || !view->references || !root || !events || !rows ||
        !yyjson_mut_obj_add_str(d, root, "kind", "mu_decision") ||
        !yyjson_mut_obj_add_val(d, root, "events", events) ||
        !yyjson_mut_obj_add_val(d, root, "states", rows)) return MU_SESSION_RESOURCE;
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
        if (rc != MU_OK || !valid(&f, records[i].data.observation.status) ||
            (mode == MU_MEMORY_NATIVE && f.retain_history && f.kind != MU_FACT_RESULT)) return MU_SESSION_POLICY;
        if (f.source_count && !update_sources(d, &sources, &f, i, cut)) return MU_SESSION_RESOURCE;
        if (f.kind == MU_FACT_OMIT) continue;
        /* A frozen view cannot track changes in validity or revocation. */
        if (view->historical && (f.version.size || f.kind == MU_FACT_INPUT || f.kind == MU_FACT_REVOKE))
            return MU_SESSION_POLICY;
        /* Unversioned readers (including the CLI) never need a state
         * lookup for each independent event. */
        if (f.kind == MU_FACT_INPUT && f.version.size) have_inputs = 1;
        if (f.kind == MU_FACT_EVENT) {
            if (i < cut && !event(view, records, a, i, &f, events)) return MU_SESSION_RESOURCE;
            if (!f.key.size || !have_inputs) continue;
        }
        if (!update(pool, states, &count, &f, i, i < cut ? detail : 0,
                    mode == MU_MEMORY_NATIVE && i < cut && f.retain_history)) {
            return MU_SESSION_RESOURCE;
        }
    }
    for (i = 0; i < count; ++i)
        if (!state(view, records, &states[i], rows)) return MU_SESSION_RESOURCE;
    if ((sources && yyjson_mut_obj_size(sources) && !yyjson_mut_obj_add_val(d, root, "sources", sources)) ||
        !yyjson_mut_obj_add_uint(d, root, "source_revision", (uint64_t)n) ||
        !yyjson_mut_obj_add_uint(d, root, "first_record", (uint64_t)cut)) return MU_SESSION_RESOURCE;
    view->sources = sources;
    view->states = states;
    view->state_count = count;
    return encode(view, root, rows, states, c->summary_bytes, detail, cut, summary);
}

mu_result_t mu_decision_query(const mu_decision_memory_t *memory, const mu_request_t *request,
                              mu_bytes_t key, mu_evidence_time_t when, mu_decision_evidence_t *output)
{
    const struct mu_decision_snapshot *view;
    mu_decision_evidence_t selected = {0};
    size_t i;
    if (!memory || !request || !output || request->kind != MU_MODEL_REQUEST || !request->id ||
        !key.size || !text(key) || (when != MU_EVIDENCE_LATEST && when != MU_EVIDENCE_CURRENT &&
                                   when != MU_EVIDENCE_AFTER_INPUT))
        return MU_INVALID_ARGUMENT;
    view = memory->private_snapshot;
    if (!view || view->historical) return MU_INVALID_STATE;
    if (request->id != view->model) return MU_REQUEST_MISMATCH;
    for (i = 0; i < view->state_count; ++i) {
        if (!equal(view->states[i].key, key)) continue;
        selected = select_result(&view->states[i], when);
        break;
    }
    selected.source_revision = view->revision;
    *output = selected;
    return MU_OK;
}

int mu_decision_source_visible(const mu_decision_memory_t *memory, size_t model_id,
                               mu_bytes_t name, mu_bytes_t content)
{
    const struct mu_decision_snapshot *view = memory ? memory->private_snapshot : NULL;
    yyjson_mut_val *row, *body;
    if (!view || !view->sources || !model_id || model_id != view->model ||
        !name.size || !text(name) || !text(content)) return 0;
    row = yyjson_mut_obj_getn(view->sources, (const char *)name.data, name.size);
    body = yyjson_mut_obj_get(row, "content");
    return content.data ? yyjson_mut_equals_strn(body, (const char *)content.data, content.size)
                        : yyjson_mut_is_null(body);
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
