#define _XOPEN_SOURCE 700
#include "internal.h"
#include "mu_knowledge.h"
#include <string.h>
#include <unistd.h>

/* A private collection has one principal and workspace. Store references, not
 * duplicate tool output. The main journal and notes share the deletion commit. */
static const char schema[] =
    "CREATE TABLE collection(id INTEGER PRIMARY KEY CHECK(id=1),owner INTEGER NOT NULL,"
    "scope TEXT NOT NULL,revision INTEGER NOT NULL CHECK(revision>=0)) STRICT;"
    "CREATE TABLE notes(key TEXT PRIMARY KEY,version TEXT NOT NULL,revision INTEGER NOT NULL,"
    "accepted INTEGER NOT NULL,expires INTEGER NOT NULL,body TEXT,source_run INTEGER,source_idx INTEGER,"
    "CHECK((body IS NOT NULL AND source_run IS NULL AND source_idx IS NULL) OR "
    "(body IS NULL AND source_run IS NOT NULL AND source_run>0 AND source_idx IS NOT NULL AND source_idx>0))) STRICT;";

#define SOURCE " FROM notes n LEFT JOIN records r ON r.run=n.source_run AND r.stream=0 AND r.idx=n.source_idx " \
    "AND r.kind='observation' AND r.published=1 AND r.status='ok' "
#define META "'key',n.key,'version',n.version,'revision',n.revision,'accepted_at',n.accepted,'expires_at',n.expires," \
    "'source',CASE WHEN n.body IS NULL THEN 'observation' ELSE 'user' END," \
    "'source_run',n.source_run,'source_record',n.source_idx"
#define ELIGIBLE "SELECT json_object('kind','knowledge'," META ", 'verified',json('false'),'text',coalesce(n.body,r.body))" \
    SOURCE "WHERE n.version=?1 AND n.accepted<=?2 AND (n.expires=0 OR n.expires>?2) "

static int bind_string(sqlite3_stmt *q, int n, const char *value)
{
    return mu_db_payload(q, n, (mu_bytes_t){(const unsigned char *)value, strlen(value)});
}

static int label(const char *value)
{
    return value && *value && strlen(value) <= 128;
}

static int usable(const mu_store_t *s)
{
    return s && *s->scope && !s->failed && !s->run && !s->recalling;
}

int mu_notes_valid(mu_store_t *s)
{
    sqlite3_int64 revision = -1;
    sqlite3_stmt *q = prepare(s, "SELECT revision FROM collection WHERE id=1 AND owner=?1 AND (?2='' OR scope=?2)");
    int ok = q && number(q, 1, geteuid()) && bind_string(q, 2, s->scope) && sqlite3_step(q) == SQLITE_ROW &&
        sqlite3_column_type(q, 0) == SQLITE_INTEGER;
    if (ok) {
        revision = sqlite3_column_int64(q, 0);
        ok = revision >= 0 && sqlite3_step(q) == SQLITE_DONE;
    }
    if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
    /* Missing sources are corruption, not an innocent empty search. */
    q = prepare(s, "SELECT count(*),count(coalesce(n.body,r.body)),coalesce(max(n.revision),0)" SOURCE);
    ok = q && sqlite3_step(q) == SQLITE_ROW && sqlite3_column_int64(q, 0) <= 64 &&
        sqlite3_column_int64(q, 0) == sqlite3_column_int64(q, 1) && sqlite3_column_int64(q, 2) <= revision &&
        sqlite3_step(q) == SQLITE_DONE;
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}

int mu_notes_revoke_sources(mu_store_t *s)
{
    /* The operator revoked the execution lineage, not independent user text. */
    return execute(s, "DELETE FROM notes WHERE source_run IS NOT NULL;"
                      "UPDATE collection SET revision=revision+1 WHERE id=1") &&
           sqlite3_changes(s->db) == 1;
}

mu_knowledge_result_t mu_knowledge_enable(mu_store_t *s)
{
    sqlite3_stmt *q;
    int ok;
    if (!usable(s) || s->knowledge) return MU_KNOWLEDGE_INVALID;
    if (!execute(s, "BEGIN IMMEDIATE")) return MU_KNOWLEDGE_ERROR;
    q = execute(s, schema) ? prepare(s, "INSERT INTO collection VALUES(1,?,?,0)") : NULL;
    ok = changed(s, q, q && number(q, 1, geteuid()) && bind_string(q, 2, s->scope), 1);
    if (!mu_db_commit(s, ok && mu_notes_valid(s) && execute(s, "PRAGMA user_version=2"))) return MU_KNOWLEDGE_ERROR;
    s->knowledge = 1;
    return MU_KNOWLEDGE_OK;
}

/* Compare a collection revision rather than an entry counter. Deleting a key
 * never resets its conflict fence, even for a delayed first insertion. An
 * unrelated update can cause a visible conflict; there is no merge or retry. */
static mu_knowledge_result_t replace(mu_store_t *s, const char *key, size_t expected,
                                     size_t now, const mu_knowledge_note_t *note)
{
    sqlite3_stmt *q;
    int ok;
    mu_knowledge_result_t result = MU_KNOWLEDGE_ERROR;
    if (!usable(s) || !s->knowledge || !label(key) || expected >= INT64_MAX || expected == SIZE_MAX)
        return MU_KNOWLEDGE_INVALID;
    if (!execute(s, "BEGIN IMMEDIATE")) return MU_KNOWLEDGE_ERROR;
    q = prepare(s, "UPDATE collection SET revision=revision+1 WHERE id=1 AND revision=?");
    ok = q && number(q, 1, expected) && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK || !ok) goto rollback;
    if (!sqlite3_changes(s->db)) { result = MU_KNOWLEDGE_CONFLICT; goto rollback; }
    if (!note) {
        q = prepare(s, "DELETE FROM notes WHERE key=?");
        ok = q && bind_string(q, 1, key) && sqlite3_step(q) == SQLITE_DONE;
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) goto rollback;
        if (!sqlite3_changes(s->db)) { result = MU_KNOWLEDGE_MISSING; goto rollback; }
    } else {
        q = prepare(s, "SELECT count(*) FROM notes WHERE key<>?");
        ok = q && bind_string(q, 1, key) && sqlite3_step(q) == SQLITE_ROW;
        if (ok && sqlite3_column_int64(q, 0) >= 64) result = MU_KNOWLEDGE_FULL;
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) { result = MU_KNOWLEDGE_ERROR; goto rollback; }
        if (result == MU_KNOWLEDGE_FULL) goto rollback;
        /* Never accept a proposal, denial, auxiliary output or staged result
         * as observation evidence. The text must be retained in its entirety. */
        q = prepare(s, "INSERT INTO notes SELECT ?1,?2,?3,?4,?5,?6,?7,?8 WHERE ?6 IS NOT NULL OR EXISTS("
                       "SELECT 1 FROM records WHERE run=?7 AND stream=0 AND idx=?8 AND published=1 "
                       "AND kind='observation' AND status='ok' AND length(CAST(body AS BLOB)) BETWEEN 1 AND 8192) "
                       "ON CONFLICT(key) DO UPDATE SET version=excluded.version,revision=excluded.revision,"
                       "accepted=excluded.accepted,expires=excluded.expires,body=excluded.body,"
                       "source_run=excluded.source_run,source_idx=excluded.source_idx");
        ok = q && bind_string(q, 1, key) && bind_string(q, 2, note->version) && number(q, 3, expected+1) &&
            number(q, 4, now) && number(q, 5, note->expires_at) &&
            (note->text ? bind_string(q, 6, note->text) : number(q, 7, note->run) && number(q, 8, note->record)) &&
            sqlite3_step(q) == SQLITE_DONE;
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) goto rollback;
        if (!sqlite3_changes(s->db)) { result = MU_KNOWLEDGE_INVALID; goto rollback; }
    }
    return mu_db_commit(s, 1) ? MU_KNOWLEDGE_OK : MU_KNOWLEDGE_ERROR;
rollback:
    if (!execute(s, "ROLLBACK")) { s->failed = 1; return MU_KNOWLEDGE_ERROR; }
    return result;
}

mu_knowledge_result_t mu_knowledge_save(mu_store_t *s, size_t expected, size_t now,
                                         const mu_knowledge_note_t *note)
{
    if (!note || !label(note->version) || now > INT64_MAX || note->expires_at > INT64_MAX ||
        (note->expires_at && note->expires_at <= now)) return MU_KNOWLEDGE_INVALID;
    if (note->text) {
        if (!*note->text || strlen(note->text) > 8192 || note->run || note->record) return MU_KNOWLEDGE_INVALID;
    } else if (!note->run || !note->record) return MU_KNOWLEDGE_INVALID;
    return replace(s, note->key, expected, now, note);
}

mu_knowledge_result_t mu_knowledge_forget(mu_store_t *s, size_t expected, const char *key)
{
    return replace(s, key, expected, 0, NULL);
}

static mu_knowledge_result_t deliver(sqlite3_stmt *q, mu_knowledge_emit_t emit, void *context, int exact)
{
    int rc, found = 0;
    if (!q) return MU_KNOWLEDGE_ERROR;
    while ((rc = sqlite3_step(q)) == SQLITE_ROW) {
        const char *json = (const char *)sqlite3_column_text(q, 0);
        if (!json || (exact && found) || emit(context, json)) break;
        found = 1;
    }
    if (sqlite3_finalize(q) != SQLITE_OK || rc != SQLITE_DONE) return MU_KNOWLEDGE_ERROR;
    return exact && !found ? MU_KNOWLEDGE_MISSING : MU_KNOWLEDGE_OK;
}

mu_knowledge_result_t mu_knowledge_keys(mu_store_t *s, mu_knowledge_emit_t emit, void *context)
{
    if (!usable(s) || !s->knowledge || !emit) return MU_KNOWLEDGE_INVALID;
    if (deliver(prepare(s, "SELECT json_object('kind','collection','revision',revision) FROM collection WHERE id=1"),
                emit, context, 1) != MU_KNOWLEDGE_OK) return MU_KNOWLEDGE_ERROR;
    return deliver(prepare(s, "SELECT json_object('kind','key'," META ") FROM notes n ORDER BY key"), emit, context, 0);
}

typedef enum { SEARCH, RECALL, EXAMPLES } selection_t;

static mu_knowledge_result_t select_notes(mu_store_t *s, const char *version, const char *query,
                                          size_t now, mu_knowledge_emit_t emit, void *context, selection_t selection)
{
    sqlite3_stmt *q;
    if (!usable(s) || !s->knowledge || !emit || !label(version) || !label(query) || now > INT64_MAX)
        return MU_KNOWLEDGE_INVALID;
    if (selection == RECALL) q = prepare(s, ELIGIBLE "AND n.key=?3");
    else if (selection == SEARCH) q = prepare(s,
        ELIGIBLE "AND (instr(n.key,?3)>0 OR instr(coalesce(n.body,r.body),?3)>0) ORDER BY n.key");
    else {
        /* An output that looks like a file is insufficient. Match both the
         * published proposal and its authorized read attempt, including batch ID. */
        q = prepare(s, ELIGIBLE "AND n.body IS NULL AND EXISTS ("
            "SELECT 1 FROM attempts a JOIN records p ON p.run=a.run AND p.stream=a.stream "
            "AND p.request=a.model AND p.action=a.action AND p.kind='proposal' AND p.published=1 "
            "WHERE a.run=r.run AND a.stream=0 AND a.request=r.request AND a.first_idx=r.idx "
            "AND a.model=r.model AND a.action=r.action AND a.kind='read' AND p.name=?3) ORDER BY n.key");
    }
    if (!q || !bind_string(q, 1, version) || !number(q, 2, now) || !bind_string(q, 3, query)) {
        sqlite3_finalize(q); return MU_KNOWLEDGE_ERROR;
    }
    /* The directory lock also excludes deletion while a model can still see
     * borrowed material. This same owner cannot persist its derived history. */
    mu_knowledge_result_t result;
    if (selection != SEARCH) s->recalling = 1;
    result = deliver(q, emit, context, selection == RECALL);
    if (result == MU_KNOWLEDGE_MISSING) s->recalling = 0;
    return result;
}

mu_knowledge_result_t mu_knowledge_find(mu_store_t *s, const char *version, const char *query,
                                        size_t now, mu_knowledge_emit_t emit, void *context)
{
    return select_notes(s, version, query, now, emit, context, SEARCH);
}

mu_knowledge_result_t mu_knowledge_recall(mu_store_t *s, const char *key, const char *version,
                                          size_t now, mu_knowledge_emit_t emit, void *context)
{
    return select_notes(s, version, key, now, emit, context, RECALL);
}

mu_knowledge_result_t mu_knowledge_examples(mu_store_t *s, const char *tool, const char *version,
                                            size_t now, mu_knowledge_emit_t emit, void *context)
{
    return select_notes(s, version, tool, now, emit, context, EXAMPLES);
}
