#ifndef MU_STORE_INTERNAL_H
#define MU_STORE_INTERNAL_H

#include "receipt.h"
#include <limits.h>
#include <sqlite3.h>
#include <stdint.h>

/* Both tables share one owner, directory lock and transaction boundary. */
struct mu_store {
    sqlite3 *db;
    int directory, active, failed, knowledge, recalling;
    char scope[PATH_MAX + 64];
    char *read_only;
    int (*is_reader)(mu_bytes_t);
    size_t run, generation, blocked_request, pages;
    int multi, disposable, quota, pack_users;
    mu_receipt_effect_t (*classify)(mu_bytes_t);
    mu_receipt_effect_t eligible;
    size_t eligible_request;
    const char *observed_failure; /* Static proof kind held through exact publication. */
    int receipts;
    mu_receipt_t *receipt;
    size_t task;
};

static inline int execute(mu_store_t *s, const char *sql)
{
    return sqlite3_exec(s->db, sql, NULL, NULL, NULL) == SQLITE_OK;
}

static inline sqlite3_stmt *prepare(mu_store_t *s, const char *sql)
{
    sqlite3_stmt *q = NULL;
    if (sqlite3_prepare_v2(s->db, sql, -1, &q, NULL) != SQLITE_OK) return NULL;
    return q;
}

static inline int number(sqlite3_stmt *q, int n, size_t value)
{
    return value <= INT64_MAX && sqlite3_bind_int64(q, n, (sqlite3_int64)value) == SQLITE_OK;
}

static inline int changed(mu_store_t *s, sqlite3_stmt *q, int bound, size_t count)
{
    int ok = bound && sqlite3_step(q) == SQLITE_DONE && (size_t)sqlite3_changes(s->db) == count;
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}

/* A failed, missing or unpublished effectful result needs external review.
 * A read-only follow-up may collect evidence, but never clears this predicate. */
#define UNRESOLVED "a.kind='effect' AND a.reviewed=0 AND NOT EXISTS (SELECT 1 FROM records r " \
    "WHERE r.run=a.run AND r.stream=a.stream AND r.idx=a.first_idx AND r.request=a.request " \
    "AND r.status='ok' AND r.published=1)"

typedef enum { MU_DB_TASK, MU_DB_DISPOSABLE, MU_DB_HISTORY } mu_db_kind_t;
mu_store_t *mu_db_open(const char *directory, const char *workspace, const mu_workspace_id_t *expected,
                       int create, mu_db_kind_t kind, int *fresh);
int mu_db_limit(mu_store_t *s, size_t pages);
int mu_db_record_delta(mu_store_t *s, const mu_journal_entry_t *e, size_t *inserted);
int mu_db_payload(sqlite3_stmt *q, int n, mu_bytes_t span);
int mu_db_commit(mu_store_t *s, int ok);
int mu_db_receipt_load(mu_store_t *s, size_t task, mu_receipt_t *out);
int mu_db_receipt_attempt(mu_store_t *s, const mu_journal_entry_t *entry, int reader);
int mu_db_receipt_write(mu_store_t *s, size_t task, const mu_journal_entry_t *entry);
int mu_db_active_jobs(mu_store_t *s, size_t own, size_t *task);
int mu_db_review_jobs(mu_store_t *s, size_t task);
int mu_notes_valid(mu_store_t *s);
int mu_notes_revoke_sources(mu_store_t *s);
#endif
