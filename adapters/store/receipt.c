#define _XOPEN_SOURCE 700
#include "internal.h"
#include "receipt.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* One row per root, not per turn. A legacy database is inspected without
 * creating a table. On first use the schema is part of the USER transaction. */
static const char schema[] =
    "CREATE TABLE task_state(task INTEGER PRIMARY KEY,granted INTEGER NOT NULL,charged INTEGER NOT NULL,"
    "held INTEGER NOT NULL,http INTEGER NOT NULL,live INTEGER NOT NULL,uncertain INTEGER NOT NULL,"
    "gap INTEGER NOT NULL,snapshot BLOB,resources TEXT NOT NULL,planning INTEGER NOT NULL) STRICT";

static int field(sqlite3_stmt *q, int column, size_t *value)
{
    sqlite3_int64 n = sqlite3_column_int64(q, column);
    if (sqlite3_column_type(q, column) != SQLITE_INTEGER || n < 0 || (uint64_t)n > SIZE_MAX) return 0;
    *value = (size_t)n;
    return 1;
}

int mu_db_receipt_load(mu_store_t *s, size_t task, mu_receipt_t *out)
{
    mu_budget_t *b = &out->budget;
    sqlite3_stmt *q;
    int rc, ok;
    size_t uncertain, gap;
    *b = (mu_budget_t){0};
    out->known = out->uncertain = 0;
    mu_receipt_reset_attempt(out);
    out->gap = 1; out->live = out->planning = 0; out->resources[0] = 0;
    if (!s->receipts) return 1;
    q = prepare(s, "SELECT granted,charged,held,http,live,uncertain,gap,snapshot,resources,planning FROM task_state WHERE task=?");
    rc = q && number(q, 1, task) ? sqlite3_step(q) : SQLITE_ERROR;
    if (rc == SQLITE_DONE) return sqlite3_finalize(q) == SQLITE_OK;
    ok = rc == SQLITE_ROW && field(q, 0, &b->granted) && field(q, 1, &b->charged) &&
        field(q, 2, &b->held) && field(q, 3, &b->http) && field(q, 4, &out->live) &&
        field(q, 9, &out->planning) && field(q, 5, &uncertain) && uncertain <= 1 && field(q, 6, &gap) && gap <= 1 &&
        b->charged <= b->granted && b->held <= b->granted - b->charged && b->http <= b->charged;
    if (ok) {
        out->known = 1;
        {
            const unsigned char *text = sqlite3_column_text(q, 8);
            size_t i, n = (size_t)sqlite3_column_bytes(q, 8);
            ok = text && n < sizeof(out->resources);
            for (i = 0; ok && i < n; ++i)
                if (text[i] != '\n' && (text[i] < 32 || text[i] >= 127)) ok = 0;
            if (ok) memcpy(out->resources, text, n + 1);
        }
        out->gap = (int)gap;
        out->uncertain = (int)uncertain;
        if (ok && !gap && out->restore) {
            const void *bytes = sqlite3_column_blob(q, 7);
            int n = sqlite3_column_bytes(q, 7);
            ok = sqlite3_column_type(q, 7) == SQLITE_BLOB && bytes && n > 0 && (size_t)n <= MU_RECEIPT_CAP &&
                 !out->restore(out->context, (mu_bytes_t){bytes, (size_t)n});
        }
        /* Without a confirmed settlement all reserved calls stay spent. */
        b->charged += b->held; b->held = 0;
    }
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}

int mu_store_receipt(mu_store_t *s, mu_receipt_t *r)
{
    sqlite3_stmt *q;
    int ok;
    if (!s || !*s->scope || s->multi || s->active || s->failed || !r) return 1;
    q = prepare(s, "SELECT 1 FROM runs LIMIT 1");
    ok = q && sqlite3_step(q) == SQLITE_ROW;
    return sqlite3_finalize(q) != SQLITE_OK || !ok || !mu_db_receipt_load(s, 1, r);
}

static int save(mu_store_t *s, size_t task, mu_receipt_t *r, int snapshot)
{
    static const char insert[] = "INSERT INTO task_state VALUES(?,?,?,?,?,?,?,?,?,?10,?11) ON CONFLICT(task) DO UPDATE SET "
        "granted=excluded.granted,charged=excluded.charged,held=excluded.held,http=excluded.http,"
        "live=excluded.live,uncertain=excluded.uncertain,gap=excluded.gap,snapshot=excluded.snapshot,"
        "resources=excluded.resources,planning=excluded.planning "
        "WHERE ?12 AND granted<=?2 AND charged<=?3 AND http<=?5";
    static const char update[] = "UPDATE task_state SET granted=?2,charged=?3,held=?4,http=?5,live=?6,"
        "uncertain=?7,resources=?10,planning=?11 WHERE task=?1 AND granted<=?2 AND charged<=?3 AND http<=?5";
    unsigned char *data = NULL;
    size_t size = 0, live = r->live;
    const char *resources = r->resources;
    char local[sizeof(r->resources)];
    mu_budget_t b = r->budget;
    sqlite3_stmt *q;
    int ok;
    if (b.charged > b.granted || b.held > b.granted - b.charged || b.http > b.charged) return 0;
    if (!s->receipts) {
        if (!snapshot || !execute(s, schema)) return 0;
        s->receipts = 1;
    }
    if (!memchr(resources,0,sizeof(r->resources))) return 0;
    /* Local transfers have no model proposal. Publish an additional
     * resource until settled, without mutating the process inventory. */
    if (r->local_request && !r->local_run) {
        int n = snprintf(local,sizeof(local),"%sWorktree operation %zu unconfirmed. Inspect target and checkout.\n",
                         resources,r->local_request);
        if (live == SIZE_MAX || n < 0 || (size_t)n >= sizeof(local)) return 0;
        resources = local;
        ++live;
    }
    if (snapshot && r->save && r->save(r->context, &data, &size)) return 0;
    q = prepare(s, snapshot ? insert : update);
    ok = changed(s, q, q && number(q, 1, task) && number(q, 2, b.granted) &&
        number(q, 3, b.charged) && number(q, 4, b.held) && number(q, 5, b.http) &&
        number(q, 6, live) && number(q, 7, (size_t)!!r->uncertain) &&
        number(q, 11, r->planning) &&
        sqlite3_bind_text(q, 10, resources, -1, SQLITE_STATIC) == SQLITE_OK &&
        (!snapshot || (size <= MU_RECEIPT_CAP && number(q, 8, !size) && number(q, 12, !!r->known) &&
            (!size || (data && sqlite3_bind_blob(q, 9, data, (int)size, SQLITE_STATIC) == SQLITE_OK)))), 1);
    if (ok) {
        r->known = 1;
        if (snapshot) r->gap = !size;
    }
    free(data);
    return ok;
}

int mu_db_active_jobs(mu_store_t *s, size_t own, size_t *task)
{
    sqlite3_stmt *q;
    int ok;
    *task = 0;
    if (!s->receipts) return 1;
    q = prepare(s, "SELECT coalesce(min(task),0) FROM task_state WHERE live>0 AND task<>?");
    ok = q && number(q, 1, own) && sqlite3_step(q) == SQLITE_ROW && field(q, 0, task);
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}
int mu_db_review_jobs(mu_store_t *s, size_t task)
{
    sqlite3_stmt *q = prepare(s, "UPDATE task_state SET live=0,uncertain=1 WHERE task=? AND live>0");
    return changed(s, q, q && number(q, 1, task), 1);
}

/* The single-task writer has matched the entire staged observation. Keep
 * its attempt effectful until this same publication transaction commits. */
static int settle_failure(mu_store_t *s, const mu_journal_entry_t *e)
{
    const mu_record_t *r = e->records.records;
    const mu_receipt_t *receipt = s->receipt;
    const char *kind;
    sqlite3_stmt *q;
    if (s->multi || e->stream || !e->first || r->data.observation.status != MU_ACTION_ERROR) return 0;
    if (receipt->checked_request || receipt->conflict_request) {
        if (receipt->confined_request || r->request_id != s->eligible_request) return 0;
        if (s->eligible == MU_STORE_EDIT && !receipt->checked_request &&
            r->request_id == receipt->conflict_request) kind = "conflict";
        else if (s->eligible == MU_STORE_CHECK && !receipt->conflict_request &&
                 r->request_id == receipt->checked_request) kind = "checked";
        else return 0;
    } else {
        if (!s->disposable || r->request_id != receipt->confined_request) return 0;
        kind = "confined";
    }
    q = prepare(s, "UPDATE attempts SET kind=?6 WHERE run=?1 AND stream=0 AND request=?2 "
        "AND first_idx=?3 AND model=?4 AND action=?5 AND kind='effect' AND reviewed=0");
    return changed(s, q, q && number(q, 1, s->run) && number(q, 2, r->request_id) && number(q, 3, e->first) &&
        number(q, 4, r->data.observation.model_request_id) && number(q, 5, r->data.observation.action_id) &&
        sqlite3_bind_text(q, 6, kind, -1, SQLITE_STATIC) == SQLITE_OK, 1);
}

/* Use the classification that admitted the attempt. A read cannot create
 * uncertainty, and it must leave any earlier unresolved effect intact. */
int mu_db_receipt_attempt(mu_store_t *s, const mu_journal_entry_t *e, int reader)
{
    mu_receipt_t *r = s->receipt;
    if (!r) return 1;
    mu_receipt_reset_attempt(r);
    s->eligible = MU_STORE_EFFECT;
    s->eligible_request = 0;
    if (reader) return 1;
    if (e->request->kind == MU_MODEL_REQUEST) {
        if (!r->budget.granted) return 1;
        if (!mu_budget_left(r->budget)) return 0;
        ++r->budget.charged;
    } else {
        if (s->classify && !e->stream) {
            s->eligible = s->classify(e->request->data.action.action.name);
            s->eligible_request = e->request->id;
            if (s->eligible == MU_STORE_EDIT) r->edit_attempt = s->eligible_request;
        }
        r->uncertain = 1;
    }
    return save(s, s->task, r, 0);
}

int mu_db_receipt_write(mu_store_t *s, size_t task, const mu_journal_entry_t *e)
{
    mu_receipt_t *r = s->receipt;
    if (!r) {
        sqlite3_stmt *q;
        int ok;
        /* A collection may contain both kinds of tasks. Check the selected
         * root at the turn boundary while holding the writer lock. */
        if (e || !s->receipts) return 1;
        q = prepare(s, "SELECT 1 FROM task_state WHERE task=?");
        ok = q && number(q, 1, task) && sqlite3_step(q) == SQLITE_DONE;
        return sqlite3_finalize(q) == SQLITE_OK && ok;
    }
    if (e) {
        const mu_record_t *record = e->records.records;
        /* The adapter must already have supplied evidence for this attempt
         * when its observation arrives. Late claims cannot promote old rows. */
        if (e->phase == MU_JOURNAL_OBSERVED && (e->stream || record->kind != MU_RECORD_OBSERVATION ||
            record->request_id != s->eligible_request ||
            (s->eligible == MU_STORE_CHECK && record->request_id != r->checked_request) ||
            (s->eligible == MU_STORE_EDIT && record->request_id != r->conflict_request)))
            s->eligible_request = 0;
        if (record->kind != MU_RECORD_OBSERVATION) return 1;
        if (e->phase == MU_JOURNAL_PUBLISHED) {
            if (r->confined_request || r->checked_request || r->conflict_request) {
                if (!r->uncertain || !settle_failure(s, e)) return 0;
                mu_receipt_reset_attempt(r);
                s->eligible_request = 0;
            } else if (record->data.observation.status != MU_ACTION_OK || !r->uncertain) return 1;
            /* Reads following an interrupted effect must not clear it. */
            sqlite3_stmt *q = prepare(s, "SELECT EXISTS(SELECT 1 FROM attempts a WHERE " UNRESOLVED ")");
            int ok = q && sqlite3_step(q) == SQLITE_ROW;
            if (ok) r->uncertain = sqlite3_column_int(q, 0) != 0;
            if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
            return save(s, task, r, 0);
        }
        if (!r->uncertain) return 1;
    }
    return save(s, task, r, 1);
}
