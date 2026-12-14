#ifndef MU_STORE_INTERNAL_H
#define MU_STORE_INTERNAL_H

#include "mu_store.h"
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
    size_t run, generation, blocked_request;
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

int mu_db_payload(sqlite3_stmt *q, int n, mu_bytes_t span);
int mu_db_commit(mu_store_t *s, int ok);
int mu_notes_valid(mu_store_t *s);
int mu_notes_revoke_sources(mu_store_t *s);
#endif
