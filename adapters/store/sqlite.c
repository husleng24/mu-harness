#define _XOPEN_SOURCE 700
#include "internal.h"
#include "receipt.h"
#include "shared/json.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define PAGE_LIMIT 4096
#define PAGE_BYTES 4096u

/* One database is one linear conversation. Text stays addressable by
 * (run, stream, idx), including artifacts: no second file commit protocol.
 * A stream is the main Host (0) or one auxiliary Host, never a provider ID. */
static const char schema[] =
    "CREATE TABLE runs(id INTEGER PRIMARY KEY AUTOINCREMENT,parent INTEGER NOT NULL,scope TEXT NOT NULL,"
    "goal TEXT NOT NULL,finish INTEGER,host_error INTEGER,session_error INTEGER,"
    "generation INTEGER NOT NULL DEFAULT 0,summary TEXT) STRICT;";

static int journal_tables(mu_store_t *s)
{
    /* Only new multi-turn databases may store a compressed follow-up. The
     * first task remains directly readable by the session title query. */
    const char *body = s->multi ?
        "ANY CHECK(typeof(body)='text' OR (kind='user' AND idx>0 AND typeof(body)='blob'))" : "TEXT";
    char *sql = sqlite3_mprintf(
        "CREATE TABLE attempts(run INTEGER NOT NULL,stream INTEGER NOT NULL,request INTEGER NOT NULL,"
        "first_idx INTEGER NOT NULL,kind TEXT NOT NULL,model INTEGER,action INTEGER,reviewed INTEGER NOT NULL DEFAULT 0,"
        "PRIMARY KEY(run,stream,request)) STRICT;"
        "CREATE TABLE records(run INTEGER NOT NULL,stream INTEGER NOT NULL,idx INTEGER NOT NULL,request INTEGER NOT NULL,"
        "kind TEXT NOT NULL,decision INTEGER,model INTEGER,action INTEGER,status TEXT,name TEXT,body %s NOT NULL,"
        "published INTEGER NOT NULL,generation INTEGER NOT NULL,PRIMARY KEY(run,stream,idx)) STRICT;", body);
    int ok = sql && execute(s, sql);
    sqlite3_free(sql);
    return ok;
}

static int scalar(mu_store_t *s, const char *sql, sqlite3_int64 *out)
{
    sqlite3_stmt *q = prepare(s, sql);
    int ok = q && sqlite3_step(q) == SQLITE_ROW && sqlite3_column_type(q, 0) == SQLITE_INTEGER;
    if (ok) { *out = sqlite3_column_int64(q, 0); ok = sqlite3_step(q) == SQLITE_DONE; }
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}

static int equals(mu_store_t *s, const char *sql, sqlite3_int64 expected)
{
    sqlite3_int64 value;
    return scalar(s, sql, &value) && value == expected;
}

static int text(sqlite3_stmt *q, int n, const char *value)
{
    return sqlite3_bind_text(q, n, value, -1, SQLITE_TRANSIENT) == SQLITE_OK;
}

/* SQLite TEXT alone does not validate UTF-8. Validate through the same strict
 * JSON writer used for public evidence, including text supplied by custom tools. */
static int valid_text(const char *p, size_t size)
{
    yyjson_mut_val value = {0};
    char *encoded;
    if (!p || size > MU_STORE_TEXT_LIMIT || memchr(p, 0, size) || !yyjson_mut_set_strn(&value, p, size)) return 0;
    encoded = yyjson_mut_val_write(&value, 0, NULL);
    if (!encoded) return 0;
    free(encoded);
    return 1;
}

static int bind_payload(sqlite3_stmt *q, int n, mu_bytes_t span, int pack)
{
    const char *p = span.size ? (const char *)span.data : "";
    if (!valid_text(p, span.size)) return 0;
    if (pack && span.size >= PAGE_BYTES) {
        /* One independent stream per row. A buffer one byte shorter than the
         * source makes Z_BUF_ERROR precisely the no-saving case. */
        uLongf length = (uLongf)span.size - 1;
        unsigned char *data = malloc(span.size - 1);
        int rc;
        if (!data) return 0;
        rc = compress2(data, &length, span.data, (uLong)span.size, Z_BEST_SPEED);
        if (rc == Z_OK) return sqlite3_bind_blob(q, n, data, (int)length, free) == SQLITE_OK;
        free(data);
        if (rc != Z_BUF_ERROR) return 0;
    }
    return sqlite3_bind_text(q, n, p, (int)span.size, SQLITE_TRANSIENT) == SQLITE_OK;
}

int mu_db_payload(sqlite3_stmt *q, int n, mu_bytes_t span)
{
    return bind_payload(q, n, span, 0);
}

/* Project the task before SQLite quotes the row. A nested handoff can be
 * much larger than the task and must never enter a second attachment. */
static void task_text(sqlite3_context *ctx, const char *body, size_t size)
{
    mu_json_t json = {0};
    const char *task = NULL;
    if (mu_json_read(&json, body, size, MU_STORE_TEXT_LIMIT)) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        if (mu_json_object(root)) task = mu_json_string(yyjson_obj_get(root, "task"));
    }
    if (task && *task) sqlite3_result_text(ctx, task, -1, SQLITE_TRANSIENT);
    else sqlite3_result_error(ctx, "Invalid saved input envelope", -1);
    mu_json_close(&json);
}

/* Decode only selected inputs, before quoting or extracting the task. Never
 * allocate from an untrusted length or accept partial or concatenated streams. */
static void user_text(sqlite3_context *ctx, int argc, sqlite3_value **argv)
{
    mu_store_t *s = sqlite3_user_data(ctx);
    sqlite3_value *value = argv[0];
    const char *body = NULL;
    char *decoded = NULL;
    size_t size = 0;
    (void)argc;
    if (sqlite3_value_type(value) == SQLITE_TEXT) {
        body = (const char *)sqlite3_value_text(value);
        size = (size_t)sqlite3_value_bytes(value);
    } else if (s->pack_users && sqlite3_value_type(value) == SQLITE_BLOB) {
        const unsigned char *data = sqlite3_value_blob(value);
        uLong bytes = (uLong)sqlite3_value_bytes(value), consumed = bytes;
        uLongf length = MU_STORE_TEXT_LIMIT;
        decoded = malloc(MU_STORE_TEXT_LIMIT);
        if (!decoded) { sqlite3_result_error_nomem(ctx); return; }
        if (data && bytes < MU_STORE_TEXT_LIMIT && uncompress2((Bytef *)decoded, &length, data, &consumed) == Z_OK &&
            consumed == bytes && length > bytes && length >= PAGE_BYTES) {
            body = decoded;
            size = length;
        }
    }
    /* The task parser validates UTF-8 and the same text bound as a full read. */
    if (body && sqlite3_value_int(argv[1])) task_text(ctx, body, size);
    else if (!valid_text(body, size)) sqlite3_result_error(ctx, "Invalid saved user record", -1);
    else if (!decoded) sqlite3_result_value(ctx, value);
    else {
        sqlite3_result_text(ctx, decoded, (int)size, free);
        return;
    }
    free(decoded);
}

int mu_db_commit(mu_store_t *s, int ok)
{
    if (ok && execute(s, "COMMIT")) return 1;
    if (!sqlite3_get_autocommit(s->db)) (void)execute(s, "ROLLBACK");
    s->failed = 1;
    return 0;
}

static int private_file(int dir, const char *name, int optional, size_t pages)
{
    struct stat st;
    if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW)) return optional && errno == ENOENT;
    return S_ISREG(st.st_mode) && st.st_nlink == 1 && st.st_uid == geteuid() &&
        (st.st_mode & 07777) == 0600 && st.st_size >= 0 && (uintmax_t)st.st_size <= 2 * pages * PAGE_BYTES;
}

static int absent(int dir, const char *name)
{
    struct stat st;
    return fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) != 0 && errno == ENOENT;
}

/* SQLite opens by pathname. Require a canonical path and trusted parents;
 * directory ownership and flock do not defend against a malicious same UID. */
static int lock_directory(mu_store_t *s, const char *path)
{
    char *canonical = realpath(path, NULL);
    int valid = canonical && !strcmp(canonical, path) && strcmp(path, "/");
    struct stat st;
    if (valid) {
        char *end = canonical + strlen(canonical);
        while (end != canonical) {
            char marker[PATH_MAX];
            int n;
            *end = 0;
            n = snprintf(marker, sizeof(marker), "%s/.git", canonical);
            if (n < 0 || (size_t)n >= sizeof(marker) || !absent(AT_FDCWD, marker) ||
                stat(canonical, &st) || !S_ISDIR(st.st_mode) ||
                (st.st_uid != geteuid() && st.st_uid != 0) ||
                ((st.st_mode & 0022) && !(st.st_mode & S_ISVTX))) { valid = 0; break; }
            end = strrchr(canonical, '/');
        }
    }
    free(canonical);
    if (!valid) return 0;
    s->directory = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    return s->directory >= 0 && !fstat(s->directory, &st) && st.st_uid == geteuid() &&
        (st.st_mode & 07777) == 0700 && absent(s->directory, ".git") &&
        !flock(s->directory, LOCK_EX | LOCK_NB);
}

static int nested(const char *a, const char *b)
{
    size_t n = strlen(a);
    return !strncmp(a, b, n) && (b[n] == 0 || b[n] == '/');
}

static int workspace_scope(mu_store_t *s, const char *dir, const char *workspace, const mu_workspace_id_t *expected)
{
    struct stat st;
    char *path = realpath(workspace, NULL);
    int n = -1;
    if (workspace[0] == '/' && path && strcmp(path, "/") && !nested(path, dir) && !nested(dir, path) &&
        !stat(path, &st) && S_ISDIR(st.st_mode) &&
        (!expected || ((uintmax_t)st.st_dev == expected->device && st.st_ino == expected->inode))) {
        /* Even the original directory must never match a resumable scope. */
        n = snprintf(s->scope, sizeof(s->scope), "%s%ju:%ju:%s", s->disposable ? "disposable:" : "",
                     (uintmax_t)st.st_dev, (uintmax_t)st.st_ino, path);
    }
    free(path);
    return n > 0 && (size_t)n < sizeof(s->scope);
}

int mu_db_limit(mu_store_t *s, size_t pages)
{
    char sql[64];
    int n = snprintf(sql, sizeof(sql), "PRAGMA max_page_count=%zu", pages);
    if (n <= 0 || (size_t)n >= sizeof(sql) || !equals(s, sql, (sqlite3_int64)pages)) return 0;
    s->pages = pages;
    return 1;
}

static int initialize(mu_store_t *s, const char *directory, int create, int *fresh)
{
    sqlite3_int64 exists;
    const char *name = s->multi ? "sessions.sqlite3" : "memory.sqlite3";
    size_t pages = s->multi ? 65536u : PAGE_LIMIT;
    char file[PATH_MAX], journal[40], wal[40], shm[40];
    int n = snprintf(file, sizeof(file), "%s/%s", directory, name), dir = s->directory;
    *fresh = absent(dir, name);
    if ((s->disposable && !*fresh) || n < 0 || (size_t)n >= sizeof(file) ||
        snprintf(wal, sizeof(wal), "%s-wal", name) < 0 ||
        snprintf(shm, sizeof(shm), "%s-shm", name) < 0 ||
        snprintf(journal, sizeof(journal), "%s-journal", name) < 0 ||
        !absent(dir, wal) || !absent(dir, shm) || !private_file(dir, journal, 1, pages)) return 0;
    if (*fresh) {
        int fd;
        if (!create || !absent(dir, journal)) return 0;
        fd = openat(dir, name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        if (fd < 0 || close(fd) || fsync(dir)) return 0;
    }
    if (!private_file(dir, name, 0, pages) || sqlite3_open_v2(file, &s->db,
            SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOFOLLOW | SQLITE_OPEN_PRIVATECACHE, NULL) != SQLITE_OK) return 0;
    sqlite3_limit(s->db, SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024);
    sqlite3_limit(s->db, SQLITE_LIMIT_ATTACHED, 0);
    if (!scalar(s, "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='task_state')", &exists))
        return 0;
    s->receipts = exists == 1;
    return sqlite3_busy_timeout(s->db, 0) == SQLITE_OK &&
        sqlite3_db_config(s->db, SQLITE_DBCONFIG_DEFENSIVE, 1, NULL) == SQLITE_OK &&
        execute(s, "PRAGMA trusted_schema=OFF; PRAGMA temp_store=MEMORY; PRAGMA cache_size=-1024;"
                   "PRAGMA synchronous=EXTRA; PRAGMA secure_delete=ON;") &&
        (!*fresh || execute(s, "PRAGMA page_size=4096;PRAGMA journal_mode=DELETE;")) &&
        equals(s, "SELECT journal_mode='delete' FROM pragma_journal_mode", 1) &&
        equals(s, "PRAGMA synchronous", 3) && equals(s, "PRAGMA page_size", PAGE_BYTES) &&
        mu_db_limit(s, pages) && equals(s, "SELECT json_valid('{}')", 1) &&
        (!s->multi || sqlite3_create_function(s->db, "mu_user_text", 2, SQLITE_UTF8 | SQLITE_DIRECTONLY,
                                               s, user_text, NULL, NULL) == SQLITE_OK) &&
        (!*fresh || (execute(s, "BEGIN IMMEDIATE") && journal_tables(s) &&
            (s->multi || (execute(s, schema) && execute(s, "PRAGMA application_id=1297435956;"
                "PRAGMA user_version=1;COMMIT;") && !fsync(dir))))) &&
        (s->multi || equals(s, "PRAGMA application_id", 1297435956)) &&
        equals(s, "SELECT count(*) FROM sqlite_schema WHERE type IN ('trigger','view')", 0) &&
        equals(s, "SELECT count(*) FROM pragma_quick_check WHERE quick_check!='ok'", 0);
}

/* An empty history database returns with the schema transaction open.
 * Its owner adds the workspace binding and limits in the same commit. */
mu_store_t *mu_db_open(const char *directory, const char *workspace, const mu_workspace_id_t *expected,
                        int create, mu_db_kind_t kind, int *fresh)
{
    mu_store_t *s;
    if (!directory || directory[0] != '/' || ((create || expected || kind != MU_DB_TASK) && !workspace)) return NULL;
    s = calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->directory = -1;
    s->multi = kind == MU_DB_HISTORY;
    s->disposable = kind == MU_DB_DISPOSABLE;
    if (!lock_directory(s, directory) || (workspace && !workspace_scope(s, directory, workspace, expected)) ||
        !initialize(s, directory, create, fresh)) {
        (void)mu_store_close(s);
        return NULL;
    }
    return s;
}

int mu_store_create_disposable(const char *directory, const char *workspace,
                               const mu_workspace_id_t *identity, mu_store_t **store)
{
    int fresh;
    mu_store_t *s;
    if (!identity || !store) return 1;
    s = mu_db_open(directory, workspace, identity, 1, MU_DB_DISPOSABLE, &fresh);
    if (!s) return 1;
    *store = s;
    return 0;
}

int mu_store_open(const char *directory, const char *workspace, int create, mu_store_t **store)
{
    return mu_store_open_checked(directory, workspace, NULL, create, store);
}

int mu_store_open_checked(const char *directory, const char *workspace, const mu_workspace_id_t *expected,
                          int create, mu_store_t **store)
{
    mu_store_t *s;
    sqlite3_int64 version;
    int fresh;
    if (!store) return 1;
    s = mu_db_open(directory, workspace, expected, create, MU_DB_TASK, &fresh);
    if (!s) return 1;
    if (!scalar(s, "PRAGMA user_version", &version)) goto fail;
    if (version == 2) {
        if (!mu_notes_valid(s)) goto fail;
        s->knowledge = 1;
    } else if (version != 1 || !equals(s, "SELECT count(*) FROM sqlite_schema WHERE name IN ('collection','notes')", 0))
        goto fail;
    if (workspace) {
        sqlite3_stmt *q = prepare(s, "SELECT 1 FROM runs WHERE scope<>? LIMIT 1");
        int ok = q && text(q, 1, s->scope) && sqlite3_step(q) == SQLITE_DONE;
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) goto fail;
    }
    *store = s;
    return 0;
fail:
    (void)mu_store_close(s);
    return 1;
}

int mu_store_close(mu_store_t *s)
{
    int error;
    if (!s) return 0;
    error = sqlite3_close_v2(s->db) != SQLITE_OK;
    if (s->directory >= 0 && close(s->directory)) error = 1;
    free(s->read_only); free(s);
    return error;
}

static int latest(mu_store_t *s, size_t id)
{
    return id <= INT64_MAX && equals(s, "SELECT coalesce(max(id),0) FROM runs", (sqlite3_int64)id);
}

int mu_store_fund(mu_store_t *s, size_t parent, size_t extra, mu_receipt_t *r)
{
    if (!s || !*s->scope || s->multi || s->active || s->failed || s->run || s->receipt || !r ||
        !latest(s, parent) || (parent && !mu_db_receipt_load(s, 1, r)) || r->live ||
        !mu_budget_add(&r->budget, extra)) return 1;
    mu_receipt_reset_attempt(r);
    s->receipt = r;
    return 0;
}

/* The 16-page reserve covers small updates to the head, terminal outcome,
 * and reconciliation flags. The estimate includes index splits and another
 * copy of the payload. Actual filesystem space can still fail independently. */
static int reserve_pages(mu_store_t *s, size_t records, size_t bytes)
{
    sqlite3_int64 pages;
    if (bytes > MU_STORE_TEXT_LIMIT || !scalar(s,
        "SELECT page_count-freelist_count FROM pragma_page_count,pragma_freelist_count", &pages) ||
        pages < 0 || (uint64_t)pages > s->pages) return 0;
    if (records > s->pages / 4 || (size_t)pages + 16 + records * 4 + bytes / 2048 > s->pages) {
        s->quota = 1;
        return 0;
    }
    return 1;
}

static int attempt(mu_store_t *s, const mu_journal_entry_t *e)
{
    const mu_request_t *r = e->request;
    const char *kind = "model";
    int action = r->kind == MU_ACTION_REQUEST, reader = 0;
    sqlite3_stmt *q;
    if (!reserve_pages(s, e->max_records, e->max_bytes)) return 0;
    if (action) {
        mu_bytes_t name = r->data.action.action.name;
        reader = s->is_reader ? s->is_reader(name) == 1 :
            (s->read_only && strlen(s->read_only) == name.size && !memcmp(s->read_only, name.data, name.size));
        if (reader) kind = "read";
        else {
            sqlite3_int64 pending;
            size_t other;
            if (!mu_db_active_jobs(s, s->task, &other) || other) return 0;
            if (!scalar(s, "SELECT EXISTS(SELECT 1 FROM attempts a WHERE " UNRESOLVED ")", &pending)) return 0;
            if (pending) { s->blocked_request = r->id; return 0; }
            kind = "effect";
        }
    }
    q = prepare(s, "INSERT INTO attempts(run,stream,request,first_idx,kind,model,action) VALUES(?,?,?,?,?,?,?)");
    return changed(s, q, q && number(q, 1, s->run) && number(q, 2, e->stream) && number(q, 3, r->id) &&
        number(q, 4, e->first) && text(q, 5, kind) && (!action || (number(q, 6, r->data.action.model_request_id) &&
        number(q, 7, r->data.action.action.id))), 1) && mu_db_receipt_attempt(s, e, reader);
}

static int store_record(mu_store_t *s, const mu_journal_entry_t *e, size_t i, int publish)
{
    const mu_record_t *r = &e->records.records[i];
    /* A staged row is evidence of exactly one payload. Bind the same
     * columns on both paths so publication cannot substitute new bytes. */
    sqlite3_stmt *q = prepare(s, publish ?
        "UPDATE records SET published=?12,generation=?13 WHERE run=?1 AND stream=?2 AND idx=?3 "
        "AND request=?4 AND kind=?5 AND decision IS ?6 AND model IS ?7 AND action IS ?8 AND "
        "status IS ?9 AND name IS ?10 AND body=?11 AND published=0" :
        "INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)");
    int ok = q && number(q, 1, s->run) && number(q, 2, e->stream) && number(q, 3, e->first+i) &&
        number(q, 4, r->request_id) && number(q, 12, e->phase == MU_JOURNAL_PUBLISHED) &&
        number(q, 13, e->generation);
    if (!ok) { sqlite3_finalize(q); return 0; }
    switch (r->kind) {
    case MU_RECORD_STEERING:
        ok = s->multi && text(q, 5, "steering") && mu_db_payload(q, 11, r->data.user); break;
    case MU_RECORD_USER:
        ok = text(q, 5, "user") && bind_payload(q, 11, r->data.user, s->pack_users && e->first); break;
    case MU_RECORD_DECISION:
        ok = text(q, 5, "decision") && sqlite3_bind_int(q, 6, (int)r->data.decision.kind) == SQLITE_OK &&
            mu_db_payload(q, 11, r->data.decision.text); break;
    case MU_RECORD_ACTION:
        ok = text(q, 5, "proposal") && number(q, 8, r->data.action.id) && mu_db_payload(q, 10, r->data.action.name) &&
            mu_db_payload(q, 11, r->data.action.arguments); break;
    case MU_RECORD_OBSERVATION:
        ok = text(q, 5, "observation") && number(q, 7, r->data.observation.model_request_id) &&
            number(q, 8, r->data.observation.action_id) && text(q, 9, r->data.observation.status == MU_ACTION_OK ?
            "ok" : r->data.observation.status == MU_ACTION_DENIED ? "denied" : "error") &&
            mu_db_payload(q, 11, r->data.observation.output); break;
    default: ok = 0;
    }
    return changed(s, q, ok, 1);
}

static int proposal_matches(mu_store_t *s, const mu_journal_entry_t *e, size_t model,
                            size_t action, const mu_action_t *call)
{
    sqlite3_stmt *q = prepare(s, "SELECT 1 FROM records r WHERE r.run=?1 AND r.stream=?2 "
        "AND r.kind='proposal' AND r.published=1 AND r.request=?3 AND r.action=?4 AND "
        "(?5 IS NULL OR (r.name=?5 AND r.body=?6)) AND NOT EXISTS(SELECT 1 FROM attempts "
        "WHERE run=?1 AND stream=?2 AND model=?3 AND action=?4) AND NOT EXISTS(SELECT 1 FROM records "
        "WHERE run=?1 AND stream=?2 AND model=?3 AND action=?4 AND kind='observation')");
    int ok = q && number(q, 1, s->run) && number(q, 2, e->stream) && number(q, 3, model) &&
        number(q, 4, action) && (!call || (mu_db_payload(q, 5, call->name) && mu_db_payload(q, 6, call->arguments))) &&
        sqlite3_step(q) == SQLITE_ROW && sqlite3_step(q) == SQLITE_DONE;
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}

/* USER, steering and local refusals have no external attempt. Every other
 * published delta must match the whole observed batch in this durable turn. */
static int strict_delta(mu_store_t *s, const mu_journal_entry_t *e, size_t *inserted)
{
    const mu_record_t *r = e->records.records;
    sqlite3_stmt *q;
    size_t i;
    int rc, ok, publish = 0;
    if (r->kind == MU_RECORD_USER || r->kind == MU_RECORD_STEERING) {
        if (e->phase != MU_JOURNAL_PUBLISHED || e->records.count != 1 || !reserve_pages(s, 1, r->data.user.size) ||
            ((r->kind == MU_RECORD_USER) != (r->request_id == 0))) return 0;
    } else {
        int model = r->kind == MU_RECORD_DECISION;
        if (!model && (r->kind != MU_RECORD_OBSERVATION || e->records.count != 1)) return 0;
        for (i = 1; i < e->records.count; ++i)
            if (e->records.records[i].kind != MU_RECORD_ACTION ||
                e->records.records[i].request_id != r->request_id) return 0;
        q = prepare(s, "SELECT first_idx=?4 AND ((kind='model' AND ?5 IS NULL) OR (model=?5 AND action=?6)),"
            "(SELECT count(*) FROM records WHERE run=?1 AND stream=?2 AND request=?3 AND published=0) "
            "FROM attempts WHERE run=?1 AND stream=?2 AND request=?3");
        ok = q && number(q, 1, s->run) && number(q, 2, e->stream) && number(q, 3, r->request_id) &&
            number(q, 4, e->first) && (model || (number(q, 5, r->data.observation.model_request_id) &&
            number(q, 6, r->data.observation.action_id)));
        rc = ok ? sqlite3_step(q) : SQLITE_ERROR;
        if (rc == SQLITE_ROW) {
            publish = e->phase == MU_JOURNAL_PUBLISHED;
            ok = sqlite3_column_int(q, 0) == 1 && sqlite3_column_int64(q, 1) ==
                (publish ? (sqlite3_int64)e->records.count : 0) && sqlite3_step(q) == SQLITE_DONE;
        } else {
            ok = rc == SQLITE_DONE && !model && e->phase == MU_JOURNAL_PUBLISHED &&
                r->data.observation.status != MU_ACTION_OK && reserve_pages(s, 1, r->data.observation.output.size) &&
                proposal_matches(s, e,
                r->data.observation.model_request_id, r->data.observation.action_id, NULL);
        }
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
    }
    if (publish && inserted) *inserted = 0;
    for (i = 0; i < e->records.count; ++i) if (!store_record(s, e, i, publish)) return 0;
    return 1;
}

static int ordinary_delta(mu_store_t *s, const mu_journal_entry_t *e, size_t *inserted)
{
    size_t i;
    sqlite3_stmt *q;
    if (e->phase == MU_JOURNAL_PUBLISHED && e->first) {
        const mu_record_t *r = e->records.records;
        /* A local validation/permission rejection has no external ATTEMPT.
         * It goes directly to PUBLISHED. Never promote unrelated observations. */
        q = prepare(s, "UPDATE records SET published=1,generation=? WHERE run=? AND stream=? "
                       "AND request=? AND idx>=? AND idx<? AND published=0");
        if (!q || !number(q, 1, e->generation) || !number(q, 2, s->run) || !number(q, 3, e->stream) ||
            !number(q, 4, r->request_id) || !number(q, 5, e->first) || !number(q, 6, e->first+e->records.count) ||
            sqlite3_step(q) != SQLITE_DONE) { sqlite3_finalize(q); return 0; }
        if (sqlite3_finalize(q) != SQLITE_OK) return 0;
        if (sqlite3_changes(s->db)) {
            if (inserted) *inserted = 0;
            return (size_t)sqlite3_changes(s->db) == e->records.count;
        }
        if (r->kind != MU_RECORD_OBSERVATION || r->data.observation.status == MU_ACTION_OK) return 0;
    }
    for (i = 0; i < e->records.count; ++i) if (!store_record(s, e, i, 0)) return 0;
    return 1;
}

/* Keep each journal delta and its receipt together in the caller's
 * transaction. Settling an error requires exact proposal and payload
 * matching before publication. */
int mu_db_record_delta(mu_store_t *s, const mu_journal_entry_t *e, size_t *inserted)
{
    int strict = s->multi || s->disposable || s->classify;
    if (inserted) *inserted = e->phase == MU_JOURNAL_ATTEMPT ? 1 : e->records.count;
    if (e->phase == MU_JOURNAL_ATTEMPT) {
        const mu_request_t *request = e->request;
        if (strict && request->kind == MU_ACTION_REQUEST && !proposal_matches(s, e,
            request->data.action.model_request_id, request->data.action.action.id,
            &request->data.action.action)) return 0;
        return attempt(s, e);
    }
    if (strict) {
        if (!strict_delta(s, e, inserted)) return 0;
    } else if (!ordinary_delta(s, e, inserted)) return 0;
    /* The first user record opens a durable turn and saves its task state. */
    if (s->multi && e->records.records->kind == MU_RECORD_USER)
        return mu_db_receipt_write(s, s->task, NULL);
    return mu_db_receipt_write(s, s->task, e);
}

static int write_entry(void *context, const mu_journal_entry_t *e)
{
    mu_store_t *s = context;
    int uncertain = s->receipt && s->receipt->uncertain;
    if (!s->active || s->failed) return 1;
    if (!execute(s, "BEGIN IMMEDIATE")) { s->failed = 1; return 1; }
    /* Auxiliary COMPLETE precedes policy validation. Hand off only the exact
     * text activated by a later committed main decision, in its transaction. */
    int ok = mu_db_record_delta(s, e, NULL);
    if (ok && !e->stream && e->phase == MU_JOURNAL_PUBLISHED && e->generation != s->generation) {
        sqlite3_stmt *q = prepare(s, "UPDATE runs SET generation=?,summary=? WHERE id=? AND generation=?");
        ok = changed(s, q, q && number(q, 1, e->generation) && (!e->summary.size || mu_db_payload(q, 2, e->summary)) &&
                     number(q, 3, s->run) && number(q, 4, s->generation), 1);
    }
    if (!mu_db_commit(s, ok)) {
        /* A computed receipt cannot certify a publication that failed. */
        if (uncertain) s->receipt->uncertain = 1;
        return 1;
    }
    if (!e->stream) s->generation = e->generation;
    return 0;
}

static int get_number(sqlite3_stmt *q, int column, size_t *value)
{
    sqlite3_int64 n;
    if (sqlite3_column_type(q, column) != SQLITE_INTEGER) return 0;
    n = sqlite3_column_int64(q, column);
    if (n < 0 || (uint64_t)n > SIZE_MAX) return 0;
    *value = (size_t)n;
    return 1;
}

static int get_text(sqlite3_stmt *q, int column, mu_bytes_t *span, unsigned char **bytes, size_t *cap)
{
    const unsigned char *data = sqlite3_column_text(q, column);
    size_t size = (size_t)sqlite3_column_bytes(q, column);
    if (!data || size > *cap || memchr(data, 0, size)) return 0;
    *span = (mu_bytes_t){size ? *bytes : NULL, size};
    if (size) { memcpy(*bytes, data, size); *bytes += size; *cap -= size; }
    return 1;
}

static int decode(sqlite3_stmt *q, mu_record_t *r, unsigned char **bytes, size_t *cap)
{
    const char *kind = (const char *)sqlite3_column_text(q, 2);
    *r = (mu_record_t){0};
    if (!kind || !get_number(q, 1, &r->request_id)) return 0;
    if (!strcmp(kind, "proposal")) {
        r->kind = MU_RECORD_ACTION;
        return get_number(q, 5, &r->data.action.id) && get_text(q, 7, &r->data.action.name, bytes, cap) &&
            get_text(q, 8, &r->data.action.arguments, bytes, cap);
    }
    if (!strcmp(kind, "decision")) {
        size_t type;
        if (!get_number(q, 3, &type) || type > MU_DECISION_FAILURE) return 0;
        r->kind = MU_RECORD_DECISION;
        r->data.decision.kind = (mu_decision_kind_t)type;
        return get_text(q, 8, &r->data.decision.text, bytes, cap);
    }
    if (!strcmp(kind, "observation")) {
        const char *status = (const char *)sqlite3_column_text(q, 6);
        if (!status) return 0;
        r->kind = MU_RECORD_OBSERVATION;
        if (!strcmp(status, "ok")) r->data.observation.status = MU_ACTION_OK;
        else if (!strcmp(status, "error")) r->data.observation.status = MU_ACTION_ERROR;
        else if (!strcmp(status, "denied")) r->data.observation.status = MU_ACTION_DENIED;
        else return 0;
        return get_number(q, 4, &r->data.observation.model_request_id) && get_number(q, 5, &r->data.observation.action_id) &&
            get_text(q, 8, &r->data.observation.output, bytes, cap);
    }
    return 0;
}

/* A policy block ends the writer. Once the attempt has rolled back and
 * the Host has stopped, diagnosis can still use the published prefix.
 * Other write failures leave the owner's view untrusted. */
static int diagnostic_readable(mu_store_t *s)
{
    return !s->active && (!s->failed || s->blocked_request) && sqlite3_get_autocommit(s->db);
}

static int read_records(void *context, size_t first, size_t count, mu_record_t *records,
                        unsigned char *bytes, size_t capacity)
{
    mu_store_t *s = context;
    sqlite3_stmt *q;
    size_t i, idx;
    int ok;
    if (!s->run || (s->failed && !diagnostic_readable(s)) || !first || !records || !bytes ||
        count > SIZE_MAX-first || count > SIZE_MAX/sizeof(*records)) return 1;
    q = prepare(s, "SELECT idx,request,kind,decision,model,action,status,name,body FROM records "
                   "WHERE run=? AND stream=0 AND published=1 AND idx>=? AND idx<? ORDER BY idx");
    ok = q && number(q, 1, s->run) && number(q, 2, first) && number(q, 3, first+count);
    for (i = 0; ok && i < count; ++i)
        ok = sqlite3_step(q) == SQLITE_ROW && get_number(q, 0, &idx) && idx == first+i &&
            decode(q, records+i, &bytes, &capacity);
    ok = ok && sqlite3_step(q) == SQLITE_DONE;
    return sqlite3_finalize(q) != SQLITE_OK || !ok;
}

/* The disposable database is always fresh. A copy of its first journal
 * must never address the next Run, where request and record IDs restart. */
static int first_write(void *context, const mu_journal_entry_t *e)
{
    mu_store_t *s = context;
    return s->run != 1 || write_entry(s, e);
}

static int first_read(void *context, size_t first, size_t count, mu_record_t *records,
                      unsigned char *bytes, size_t capacity)
{
    mu_store_t *s = context;
    return s->run != 1 || read_records(s, first, count, records, bytes, capacity);
}

static int start_run(mu_store_t *s, size_t parent, const char *goal, const char *read_only_tool,
                     mu_host_journal_t *journal, size_t *run)
{
    sqlite3_stmt *q;
    sqlite3_int64 id;
    int ok;
    if (!*s->scope || s->failed || s->recalling || !goal || !journal || !run ||
        (read_only_tool && (!*read_only_tool || strlen(read_only_tool) > MU_STORE_TEXT_LIMIT)) ||
        !execute(s, "BEGIN IMMEDIATE")) return 1;
    if (s->receipt) mu_receipt_reset_attempt(s->receipt);
    if (read_only_tool) s->read_only = strdup(read_only_tool);
    q = prepare(s, "INSERT INTO runs(parent,scope,goal) VALUES(?,?,?)");
    ok = changed(s, q, q && (!read_only_tool || s->read_only) && latest(s, parent) && number(q, 1, parent) &&
                 text(q, 2, s->scope) && mu_db_payload(q, 3, (mu_bytes_t){(const unsigned char *)goal, strlen(goal)}), 1);
    id = sqlite3_last_insert_rowid(s->db);
    if (!mu_db_commit(s, ok && id > 0 && (uint64_t)id <= SIZE_MAX && mu_db_receipt_write(s, 1, NULL))) return 1;
    s->active = 1;
    s->task = 1;
    s->generation = s->eligible_request = 0;
    s->eligible = MU_RECEIPT_EFFECT;
    s->observed_failure = NULL;
    *run = s->run = (size_t)id;
    *journal = s->disposable && !parent ? (mu_host_journal_t){s, 0, first_write, first_read} :
                                         (mu_host_journal_t){s, 0, write_entry, read_records};
    return 0;
}

int mu_store_start(mu_store_t *s, size_t parent, const char *goal, const char *read_only_tool,
                   mu_host_journal_t *journal, size_t *run)
{
    return !s || s->run || start_run(s, parent, goal, read_only_tool, journal, run);
}

int mu_store_continue_disposable(mu_store_t *s, size_t parent, const char *goal,
                                 mu_host_journal_t *journal, size_t *run)
{
    mu_receipt_t *r;
    mu_store_pending_t pending;
    sqlite3_stmt *q;
    int ok;
    if (!s || !s->disposable || s->failed || s->active || parent != 1 || s->run != parent ||
        !s->classify || !(r = s->receipt) || !r->native || !r->known || r->live || r->uncertain ||
        r->budget.held || !mu_budget_left(r->budget) || mu_store_pending(s, &pending) || pending.run) return 1;
    /* The directory lock is held from creation. Check the actual terminal
     * publication and the saved allowance before reusing the borrowed receipt. */
    q = prepare(s, "SELECT 1 FROM runs r JOIN task_state t ON t.task=r.id WHERE r.id=1 AND r.parent=0 "
        "AND r.finish=? AND r.host_error=0 AND r.session_error=0 AND t.live=0 AND t.uncertain=0 "
        "AND t.held=0 AND t.granted=? AND t.charged=? AND t.http=? AND "
        "(SELECT decision FROM records WHERE run=r.id AND stream=0 AND published=1 ORDER BY idx DESC LIMIT 1)=?");
    ok = q && number(q, 1, MU_MODEL_FAILURE) && number(q, 2, r->budget.granted) &&
        number(q, 3, r->budget.charged) && number(q, 4, r->budget.http) && number(q, 5, MU_DECISION_FAILURE) &&
        sqlite3_step(q) == SQLITE_ROW && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 1;
    return start_run(s, parent, goal, NULL, journal, run);
}

int mu_store_start_classified(mu_store_t *s, size_t parent, const char *goal,
    int (*is_reader)(mu_bytes_t name), mu_host_journal_t *journal, size_t *run)
{
    return mu_store_start_task(s, parent, goal, is_reader, NULL, journal, run);
}

int mu_store_start_task(mu_store_t *s, size_t parent, const char *goal,
    int (*is_reader)(mu_bytes_t), mu_receipt_effect_t (*classify)(mu_bytes_t),
    mu_host_journal_t *journal, size_t *run)
{
    if (classify && (!s || !s->receipt || s->multi || (s->disposable && !s->receipt->native))) return 1;
    if (mu_store_start(s, parent, goal, NULL, journal, run)) return 1;
    s->is_reader = is_reader;
    s->classify = classify;
    return 0;
}

int mu_store_checkpoint(mu_store_t *s)
{
    return !s || !s->active || s->multi || s->failed || !s->receipt || !execute(s, "BEGIN IMMEDIATE") ||
        !mu_db_commit(s, mu_db_receipt_write(s, 1, NULL));
}

int mu_store_finish(mu_store_t *s, const mu_session_result_t *result)
{
    sqlite3_stmt *q;
    if (!s || !s->active || !result) return 1;
    s->active = 0;
    if (s->failed || !result->has_main || !execute(s, "BEGIN IMMEDIATE")) return 1;
    q = prepare(s, "UPDATE runs SET finish=?,host_error=?,session_error=? WHERE id=? AND finish IS NULL");
    return !mu_db_commit(s, changed(s, q, q && sqlite3_bind_int(q, 1,
        result->main.has_finish ? (int)result->main.finish : -1) == SQLITE_OK &&
        number(q, 2, result->main.error) && number(q, 3, result->error) && number(q, 4, s->run), 1) &&
        mu_db_receipt_write(s, 1, NULL));
}

/* JSON is a transport for data, never reconstructed instructions. Do not use
 * a database-wide JSON aggregate: streaming gives each item its own bound. */
#define RUN_FIELDS "'kind','run','run',id,'parent',parent,'finish',finish,'host_error',host_error,'session_error',session_error"
#define SUMMARIES "SELECT json_object('kind','derived_summary','run',id,'generation',generation,'body',summary) " \
    "FROM runs WHERE summary IS NOT NULL "
#define ATTEMPTS "SELECT json_object('kind','attempt','run',run,'stream',stream,'request',request," \
    "'operation',kind,'model_request',model,'action',action,'first_record',first_idx,'reviewed',reviewed," \
    "'unresolved',(" UNRESOLVED "),'observed',EXISTS(SELECT 1 FROM records r WHERE r.run=a.run " \
    "AND r.stream=a.stream AND r.idx=a.first_idx AND r.request=a.request)) FROM attempts a "
#define RECORDS "SELECT json_object('kind',kind,'run',run,'stream',stream,'record',idx,'request',request," \
    "'generation',generation,'published',published,'decision',decision,'model_request',model,'action',action," \
    "'status',status,'name',name,'body',body) FROM records "

typedef struct {
    mu_store_t *store;
    size_t run, record;
    int (*emit)(void *, const char *);
    void *context;
} reader_t;

static int rows(reader_t *reader, const char *sql)
{
    sqlite3_stmt *q = prepare(reader->store, sql);
    int fields = q ? sqlite3_bind_parameter_count(q) : 0;
    int ok = q && (fields < 1 || number(q, 1, reader->run)) && (fields < 2 || number(q, 2, reader->record));
    int rc = SQLITE_ERROR, found = 0;
    while (ok && (rc = sqlite3_step(q)) == SQLITE_ROW) {
        const char *line = (const char *)sqlite3_column_text(q, 0);
        found = 1;
        ok = line && strlen(line) == (size_t)sqlite3_column_bytes(q, 0) && !reader->emit(reader->context, line);
    }
    return sqlite3_finalize(q) == SQLITE_OK && ok && rc == SQLITE_DONE && (!reader->record || found);
}

int mu_store_changes(void *source, int (*emit)(void *, const char *), void *context)
{
    mu_store_t *s = source;
    reader_t r = {s, 0, 0, emit, context};
    if (!s || !*s->scope || s->active || s->failed || !emit) return 1;
    return !rows(&r, RECORDS "WHERE stream=0 AND kind='observation' AND published=1 AND status IN ('ok','error') "
        "AND EXISTS(SELECT 1 FROM records p WHERE p.run=records.run AND p.stream=0 AND p.request=records.model "
        "AND p.action=records.action AND p.kind='proposal' AND p.published=1 AND p.name IN ('apply_edits','write_file')) "
        "ORDER BY run,idx");
}

int mu_store_visit(mu_store_t *s, mu_store_view_t view, size_t run, size_t record,
                   int (*emit)(void *, const char *), void *context)
{
    reader_t r = {s, run, record, emit, context};
    if (!s || !emit || s->active || s->failed) return 1;
    switch (view) {
    case MU_STORE_INSPECT:
        return run || record || !rows(&r, "SELECT json_object(" RUN_FIELDS ") FROM runs ORDER BY id") ||
            (s->receipts && !rows(&r, "SELECT json_object('kind','task_state','granted',granted,'charged',charged,"
                "'reserved',held,'http_known',http,'live',live,'resources',resources,'planning',planning,"
                "'uncertain',uncertain,'missing_snapshots',gap) FROM task_state")) ||
            !rows(&r, ATTEMPTS "ORDER BY run,stream,request");
    case MU_STORE_EXPORT:
        return run || record || !rows(&r, "SELECT json_object(" RUN_FIELDS ",'goal',goal) FROM runs ORDER BY id") ||
            !rows(&r, ATTEMPTS "ORDER BY run,stream,request") || !rows(&r, RECORDS "ORDER BY run,stream,idx") ||
            !rows(&r, SUMMARIES "ORDER BY id");
    case MU_STORE_ARTIFACT:
        return !run || !record || !rows(&r, RECORDS "WHERE run=? AND stream=0 AND idx=? AND kind='observation'");
    case MU_STORE_HANDOFF:
        /* Preserve the last action batch, even if interrupted, plus any terminal
         * decision. Do not recursively inject prior envelopes or old rules. */
        return !*s->scope || !run || record || !latest(s, run) ||
            !rows(&r, "SELECT json_object(" RUN_FIELDS ",'goal',goal,'original_goal',(SELECT goal FROM runs WHERE parent=0),"
                      "'coverage','last action group and terminal decision only; may be incomplete') FROM runs WHERE id=?") ||
            !rows(&r, ATTEMPTS "WHERE (" UNRESOLVED ") OR (run=?1 AND stream=0 AND first_idx>=coalesce("
                      "(SELECT max(idx) FROM records WHERE run=?1 AND stream=0 AND decision=0),1)) ORDER BY run,request") ||
            !rows(&r, RECORDS "WHERE run=?1 AND stream=0 AND idx>=coalesce((SELECT max(idx) FROM records WHERE "
                      "run=?1 AND stream=0 AND decision=0),1) ORDER BY idx") ||
            !rows(&r, SUMMARIES "AND id=?");
    }
    return 1;
}

int mu_store_pending(mu_store_t *s, mu_store_pending_t *pending)
{
    sqlite3_stmt *q;
    mu_store_pending_t p = {0};
    int rc;
    if (!s || !pending || !diagnostic_readable(s)) return 1;
    /* Keep the lock through diagnosis. The same predicate blocks attempts
     * and selects evidence, including effects from an older task. */
    q = prepare(s, "SELECT a.run,a.request,o.published FROM attempts a LEFT JOIN records o ON "
        "o.run=a.run AND o.stream=a.stream AND o.idx=a.first_idx AND o.request=a.request "
        "WHERE a.stream=0 AND " UNRESOLVED " ORDER BY a.run,a.request LIMIT 1");
    if (!q) return 1;
    rc = sqlite3_step(q);
    if (rc == SQLITE_ROW && get_number(q, 0, &p.run) && p.run && get_number(q, 1, &p.request) && p.request) {
        p.observed = sqlite3_column_type(q, 2) != SQLITE_NULL;
        p.published = p.observed && sqlite3_column_int(q, 2) == 1;
        p.blocked_request = s->blocked_request;
        rc = sqlite3_step(q);
    }
    if (sqlite3_finalize(q) != SQLITE_OK || rc != SQLITE_DONE || (s->blocked_request && !p.run)) return 1;
    *pending = p;
    return 0;
}

int mu_store_review(mu_store_t *s, size_t run, size_t request)
{
    sqlite3_stmt *q;
    if (!s || *s->scope || s->failed || !run || !request) return 1;
    q = prepare(s, "UPDATE attempts AS a SET reviewed=1 WHERE run=? AND stream=0 AND request=? AND " UNRESOLVED);
    return !changed(s, q, q && number(q, 1, run) && number(q, 2, request), 1);
}

int mu_store_review_jobs(mu_store_t *s, size_t id)
{
    return !s || *s->scope || s->failed || !s->receipts || !id || !latest(s, id) || !mu_db_review_jobs(s, 1);
}

int mu_store_delete(mu_store_t *s, size_t id)
{
    size_t live;
    if (!s || *s->scope || s->failed || !id || !execute(s, "BEGIN IMMEDIATE")) return 1;
    return !mu_db_commit(s, latest(s, id) && mu_db_active_jobs(s, 0, &live) && !live &&
        (!s->knowledge || mu_notes_revoke_sources(s)) &&
        (!s->receipts || execute(s, "DELETE FROM task_state")) &&
        execute(s, "DELETE FROM records;DELETE FROM attempts;DELETE FROM runs;"));
}
