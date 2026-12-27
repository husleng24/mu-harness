#define _XOPEN_SOURCE 700
#include "internal.h"
#include "history.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* A turn's rowid is the unique foreign key called 'run' in the shared
 * attempts/records tables. It never comes from a Host or the UI. idx is
 * absolute in the logical session. Unpublished suffixes stay in their
 * original turn, even if a new instance later publishes at the same idx. */
static const char schema[] =
    "PRAGMA application_id=1297437509;PRAGMA user_version=2;"
    "CREATE TABLE history(id INTEGER PRIMARY KEY CHECK(id=1),owner INTEGER NOT NULL,"
    "scope TEXT NOT NULL,identity TEXT NOT NULL,enabled INTEGER NOT NULL,"
    "sessions INTEGER NOT NULL,records INTEGER NOT NULL,mib INTEGER NOT NULL,days INTEGER NOT NULL) STRICT;"
    "CREATE TABLE sessions(id INTEGER PRIMARY KEY AUTOINCREMENT,revision INTEGER NOT NULL,"
    "turns INTEGER NOT NULL,records INTEGER NOT NULL,expires INTEGER NOT NULL,"
    "input INTEGER NOT NULL DEFAULT 0,output INTEGER NOT NULL DEFAULT 0,unknown INTEGER NOT NULL DEFAULT 0) STRICT;"
    "CREATE TABLE turns(id INTEGER PRIMARY KEY AUTOINCREMENT,session INTEGER NOT NULL,"
    "turn INTEGER NOT NULL,created INTEGER NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,"
    "finish INTEGER,error INTEGER,UNIQUE(session,turn)) STRICT;";

struct mu_history {
    mu_history_scope_t scope;
    mu_history_limits_t limits;
    char collection[33];
    int enabled;
    /* The bound cursor outlives one exclusive per-turn writer. */
    mu_history_info_t head;
    mu_store_t *writer;
    mu_receipt_t *receipt;
    int (*reader)(mu_bytes_t);
    char provider[32], model[128];
    size_t local_run, local_records, used;
    const char *failure;
};

static const char unavailable[] = "Session storage unavailable. Check workspace, private path, lock and database";
static const char stale[] = "Session changed, expired or missing. Open /resume again";
static const char full[] = "Session quota reached. Inspect /sessions before continuing";
static const char failed[] = "Session journal failed. Stop and inspect saved history before continuing";
const char mu_history_sink_error[] = "Cannot process selected history record";

static int bind_text(sqlite3_stmt *q, int index, const char *s)
{
    return mu_db_payload(q, index, (mu_bytes_t){(const unsigned char *)s, strlen(s)});
}

static int string_column(sqlite3_stmt *q, int column, char *out, size_t capacity)
{
    const unsigned char *s = sqlite3_column_text(q, column);
    size_t size = (size_t)sqlite3_column_bytes(q, column);
    if (!s || !size || size >= capacity || memchr(s, 0, size)) return 0;
    memcpy(out, s, size);
    out[size] = 0;
    return 1;
}

static int size_column(sqlite3_stmt *q, int column, size_t *out)
{
    sqlite3_int64 n = sqlite3_column_int64(q, column);
    if (sqlite3_column_type(q, column) != SQLITE_INTEGER || n < 0 || (uint64_t)n > SIZE_MAX) return 0;
    *out = (size_t)n;
    return 1;
}

static int utc(size_t *out)
{
    time_t t = time(NULL);
    if (t < 0 || (uintmax_t)t > SIZE_MAX) return 0;
    *out = (size_t)t;
    return 1;
}

static int valid_limits(const mu_history_limits_t *limits)
{
    return limits->sessions && limits->records && limits->mib && limits->mib <= 256 &&
        limits->sessions <= INT64_MAX && limits->records <= INT64_MAX &&
        limits->days <= SIZE_MAX / 86400u;
}

int mu_history_limits_valid(const mu_history_limits_t *limits)
{
    size_t now;
    const uintmax_t max = SIZE_MAX < INT64_MAX ? SIZE_MAX : INT64_MAX;
    return limits && valid_limits(limits) && utc(&now) && now <= max && limits->days <= (max - now) / 86400u;
}

static int setup(mu_store_t *s, const mu_history_limits_t *limits)
{
    sqlite3_stmt *q;
    if (!execute(s, schema)) return 0;
    q = prepare(s, "INSERT INTO history VALUES(1,?,?,hex(randomblob(16)),1,?,?,?,?)");
    return mu_db_commit(s, changed(s, q, q && number(q, 1, geteuid()) && bind_text(q, 2, s->scope) &&
        number(q, 3, limits->sessions) && number(q, 4, limits->records) && number(q, 5, limits->mib) &&
        number(q, 6, limits->days), 1)) && !fsync(s->directory);
}

/* A path is only a locator. Check the collection incarnation and opened
 * workspace on every acquisition, including the one immediately before USER. */
static mu_store_t *acquire(mu_history_t *h, const mu_history_limits_t *create)
{
    const mu_history_scope_t *scope = &h->scope;
    mu_store_t *s;
    sqlite3_stmt *q;
    mu_history_limits_t limits;
    char identity[33];
    int fresh, ok;
    size_t enabled = 0, version = 0;
    if (h->writer) return NULL;
    s = mu_db_open(scope->directory, scope->workspace, &scope->identity, create != NULL, MU_DB_HISTORY, &fresh);
    if (!s) return NULL;
    if (fresh != (create != NULL) || (fresh && !setup(s, create))) goto fail;
    q = prepare(s, "SELECT identity,enabled,sessions,records,mib,days,(SELECT user_version FROM pragma_user_version) "
        "FROM history WHERE id=1 AND owner=? AND scope=? AND (SELECT application_id FROM pragma_application_id)=1297437509");
    ok = q && number(q, 1, geteuid()) && bind_text(q, 2, s->scope) && sqlite3_step(q) == SQLITE_ROW &&
        string_column(q, 0, identity, sizeof(identity)) && strlen(identity) == 32 &&
        (!h->collection[0] || !strcmp(h->collection, identity)) &&
        size_column(q, 1, &enabled) && enabled <= 1 &&
        size_column(q, 2, &limits.sessions) && size_column(q, 3, &limits.records) &&
        size_column(q, 4, &limits.mib) && size_column(q, 5, &limits.days) && valid_limits(&limits) &&
        size_column(q, 6, &version) && (version == 1 || version == 2) && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK || !ok || !mu_db_limit(s, limits.mib * 256)) goto fail;
    s->pack_users = version == 2;
    h->limits = limits;
    h->enabled = enabled == 1;
    strcpy(h->collection, identity);
    return s;
fail:
    (void)mu_store_close(s);
    return NULL;
}

const char *mu_history_open(const mu_history_scope_t *scope, const mu_history_limits_t *create,
                            mu_history_t **out)
{
    mu_store_t *s;
    mu_history_t *h;
    if (!scope || !scope->workspace || !scope->directory || !out || (create && !mu_history_limits_valid(create)))
        return "Invalid session scope or limits";
    h = calloc(1, sizeof(*h));
    if (!h) return unavailable;
    h->scope = *scope;
    s = acquire(h, create);
    if (!s || mu_store_close(s)) { free(h); return unavailable; }
    *out = h;
    return NULL;
}

const mu_workspace_id_t *mu_history_workspace(const mu_history_t *h, const char *workspace,
                                              const mu_workspace_id_t *expected)
{
    if (!h || !workspace || strcmp(workspace, h->scope.workspace)) return NULL;
    if (expected && (expected->device != h->scope.identity.device ||
                     expected->inode != h->scope.identity.inode)) return NULL;
    return &h->scope.identity;
}

int mu_history_close(mu_history_t *h)
{
    int error;
    if (!h) return 0;
    error = mu_store_close(h->writer);
    free(h);
    return error;
}

int mu_history_enabled(const mu_history_t *h)
{
    return h && h->enabled;
}

mu_history_limits_t mu_history_limits(const mu_history_t *h)
{
    return h ? h->limits : (mu_history_limits_t){0};
}

const char *mu_history_set_enabled(mu_history_t *h, int enabled)
{
    size_t live;
    mu_store_t *s = h ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    int ok;
    if (!s) return unavailable;
    q = prepare(s, "UPDATE history SET enabled=?1 WHERE id=1 AND (?1=1 OR "
                   "NOT EXISTS(SELECT 1 FROM attempts a WHERE " UNRESOLVED "))");
    ok = changed(s, q, q && (enabled || (mu_db_active_jobs(s, 0, &live) && !live)) &&
        sqlite3_bind_int(q, 1, !!enabled) == SQLITE_OK, 1);
    if (mu_store_close(s)) return unavailable;
    if (!ok) return "Cannot change saving. Reconcile pending effects or check storage";
    h->enabled = !!enabled;
    return NULL;
}

#define SESSION_FIELDS "s.id,s.revision,s.turns,s.records,s.expires,t.created,t.provider,t.model," \
    "t.finish,t.error,s.input,s.output,s.unknown"
#define SESSION_LATEST " FROM sessions s JOIN turns t ON t.session=s.id AND t.turn=s.turns "

static int decode_session(mu_history_t *h, sqlite3_stmt *q, mu_history_info_t *v)
{
    size_t error;
    *v = (mu_history_info_t){0};
    if (!size_column(q, 0, &v->ref.session) || !size_column(q, 1, &v->ref.revision) ||
        !size_column(q, 2, &v->turns) || !size_column(q, 3, &v->records) ||
        !size_column(q, 4, &v->expires) || !size_column(q, 5, &v->updated) ||
        !string_column(q, 6, v->provider, sizeof(v->provider)) ||
        !string_column(q, 7, v->model, sizeof(v->model)) || !size_column(q, 10, &v->input) ||
        !size_column(q, 11, &v->output) || !size_column(q, 12, &v->unknown) ||
        !v->ref.session || !v->ref.revision || !v->turns || v->turns > v->records ||
        v->records > h->limits.records || v->unknown > v->records) return 0;
    v->finish = -1;
    if (sqlite3_column_type(q, 8) == SQLITE_INTEGER) {
        sqlite3_int64 reason = sqlite3_column_int64(q, 8);
        if (!size_column(q, 9, &error) || error > MU_HOST_BUDGET ||
            reason < -1 || reason > MU_RUNTIME_ERROR) return 0;
        v->stopped = 1;
        v->finish = (int)reason;
        v->error = (mu_host_error_t)error;
        v->completed = v->finish == MU_COMPLETED && v->error == MU_HOST_NO_ERROR;
    }
    strcpy(v->ref.collection, h->collection);
    return 1;
}

const char *mu_history_list(mu_history_t *h, size_t offset, mu_history_item_t *items,
                           size_t capacity, size_t *count, int *more)
{
    mu_store_t *s = h && items && capacity && count && more ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    size_t i = 0, now = 0;
    int rc = SQLITE_ERROR, ok;
    if (!s) return unavailable;
    q = prepare(s, "SELECT " SESSION_FIELDS ",CASE WHEN s.expires=0 OR s.expires>?1 THEN "
        "(SELECT substr(CASE WHEN json_valid(r.body) THEN coalesce(json_extract(r.body,'$.task'),r.body) "
        "ELSE r.body END,1,64) FROM turns o JOIN records r ON r.run=o.id WHERE o.session=s.id AND "
        "o.turn=1 AND r.stream=0 AND r.idx=0 AND r.published=1 AND r.kind='user') END"
        SESSION_LATEST "ORDER BY t.id DESC LIMIT ?2 OFFSET ?3");
    ok = q && utc(&now) && number(q, 1, now) && capacity < SIZE_MAX &&
        number(q, 2, capacity + 1) && number(q, 3, offset);
    while (ok && (rc = sqlite3_step(q)) == SQLITE_ROW && i < capacity) {
        mu_history_item_t *item = &items[i++];
        mu_history_info_t info;
        if (!decode_session(h, q, &info)) { ok = 0; break; }
        *item = (mu_history_item_t){0};
        if (info.expires && now >= info.expires) {
            item->expired = 1;
            item->info.ref = info.ref;
            item->info.expires = info.expires;
        } else {
            item->info = info;
            ok = string_column(q, 13, item->title, sizeof(item->title));
        }
    }
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s) || !ok || (rc != SQLITE_ROW && rc != SQLITE_DONE)) return unavailable;
    *count = i;
    *more = rc == SQLITE_ROW;
    return NULL;
}

static int describe(mu_history_t *h, mu_store_t *s, size_t id, mu_history_info_t *out)
{
    size_t now;
    sqlite3_stmt *q = prepare(s, "SELECT " SESSION_FIELDS SESSION_LATEST
        "WHERE (?1=0 OR s.id=?1) ORDER BY t.id DESC LIMIT 1");
    int ok = q && utc(&now) && number(q, 1, id) && sqlite3_step(q) == SQLITE_ROW &&
        decode_session(h, q, out) && (!out->expires || now < out->expires) && sqlite3_step(q) == SQLITE_DONE;
    return sqlite3_finalize(q) == SQLITE_OK && ok;
}


const char *mu_history_get(mu_history_t *h, size_t id, mu_history_info_t *out)
{
    mu_history_info_t v;
    mu_store_t *s = h && out ? acquire(h, NULL) : NULL;
    int ok;
    if (!s) return unavailable;
    ok = describe(h, s, id, &v);
    if (mu_store_close(s)) return unavailable;
    if (!ok) return stale;
    *out = v;
    return NULL;
}

static int matches(mu_history_ref_t a, mu_history_ref_t b)
{
    return a.session && a.session == b.session && a.revision == b.revision &&
        !memcmp(a.collection, b.collection, sizeof(a.collection));
}

const char *mu_history_receipt(mu_history_t *h, mu_history_ref_t ref, mu_receipt_t *out)
{
    mu_history_info_t info;
    mu_store_t *s = h && out ? acquire(h, NULL) : NULL;
    int ok;
    if (!s) return unavailable;
    ok = describe(h, s, ref.session, &info) && matches(info.ref, ref) &&
        mu_db_receipt_load(s, ref.session, out);
    if (mu_store_close(s)) return unavailable;
    return ok ? NULL : "Session changed or invalid task receipt. Refresh /resume";
}

const char *mu_history_check(mu_history_t *h, mu_history_ref_t ref)
{
    mu_history_info_t current;
    const char *error = mu_history_get(h, ref.session, &current);
    if (error) return error;
    if (!h->enabled) return "Saving changed. Use /new to review /sessions. Draft retained";
    return matches(ref, current.ref) ? NULL : "Session changed. Open /resume again. Draft retained";
}

const char *mu_history_last_observation(mu_history_t *h, mu_history_ref_t ref, size_t *turn)
{
    mu_history_info_t info;
    mu_store_t *s = h && turn ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    size_t latest;
    int ok;
    if (!s) return unavailable;
    ok = describe(h, s, ref.session, &info) && matches(info.ref, ref);
    /* Walk the session's turn index backwards. A staged result cannot be
     * quoted, even when it shares an index with a later published record. */
    q = ok ? prepare(s, "SELECT coalesce((SELECT t.turn FROM turns t WHERE t.session=? AND EXISTS("
        "SELECT 1 FROM records r WHERE r.run=t.id AND r.stream=0 AND r.published=1 AND r.kind='observation') "
        "ORDER BY t.turn DESC LIMIT 1),0)") : NULL;
    ok = q && number(q, 1, ref.session) && sqlite3_step(q) == SQLITE_ROW &&
        size_column(q, 0, &latest) && latest <= info.turns && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s)) return unavailable;
    if (!ok) return "Cannot locate session observation. Check revision and expiry";
    *turn = latest;
    return NULL;
}

const char *mu_history_range(mu_history_t *h, mu_history_ref_t ref, size_t from, size_t through,
                             size_t *first, size_t *count)
{
    mu_history_info_t info;
    mu_store_t *s = h && first && count ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    size_t start = 0, end = 0;
    int ok;
    if (!s) return unavailable;
    ok = describe(h, s, ref.session, &info) && matches(info.ref, ref) &&
        from && from <= through && through <= info.turns && through < SIZE_MAX;
    q = ok ? prepare(s, "SELECT r.idx FROM turns t JOIN records r ON r.run=t.id WHERE t.session=? "
        "AND t.turn IN (?,?) AND r.stream=0 AND r.kind='user' AND r.published=1 ORDER BY t.turn") : NULL;
    ok = q && number(q, 1, ref.session) && number(q, 2, from) && number(q, 3, through + 1) &&
        sqlite3_step(q) == SQLITE_ROW && size_column(q, 0, &start);
    if (ok && through == info.turns) end = info.records;
    else if (ok) ok = sqlite3_step(q) == SQLITE_ROW && size_column(q, 0, &end);
    ok = ok && start < end && end <= info.records && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s)) return unavailable;
    if (!ok) return "Invalid turn range or stale selection. Open /resume again";
    *first = start;
    *count = end - start;
    return NULL;
}

const char *mu_history_steering(mu_history_t *h, mu_history_ref_t ref, size_t before,
    int (*emit)(void *, const char *), void *context)
{
    mu_history_info_t info;
    mu_store_t *s = h && emit ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    int ok, rejected = 0, rc = SQLITE_DONE;
    if (!s) return unavailable;
    ok = describe(h, s, ref.session, &info) && matches(info.ref, ref) && before && before <= info.turns;
    q = ok ? prepare(s, "SELECT json_object('turn',t.turn,'record',r.idx,'kind',r.kind,'request',r.request,"
        "'body',mu_user_text(r.body,1)) FROM turns t JOIN records r ON r.run=t.id WHERE t.session=? "
        "AND t.turn<? AND r.stream=0 AND r.published=1 AND r.kind='steering' ORDER BY t.turn,r.idx") : NULL;
    ok = q && number(q, 1, ref.session) && number(q, 2, before);
    while (ok && (rc = sqlite3_step(q)) == SQLITE_ROW) {
        const char *line = (const char *)sqlite3_column_text(q, 0);
        if (!line || strlen(line) != (size_t)sqlite3_column_bytes(q, 0)) { ok = 0; break; }
        if (emit(context, line)) { rejected = 1; break; }
    }
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s) || !ok || (!rejected && rc != SQLITE_DONE)) return unavailable;
    return rejected ? mu_history_sink_error : NULL;
}

const char *mu_history_read(mu_history_t *h, mu_history_ref_t ref, size_t first, size_t count,
                            mu_history_view_t view, int (*emit)(void *, const char *), void *context)
{
    mu_history_info_t info;
    mu_store_t *s = h && emit && (view == MU_HISTORY_FULL || view == MU_HISTORY_TASK_TEXT) ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    int ok, rejected = 0;
    size_t n, index;
    if (!s) return unavailable;
    ok = describe(h, s, ref.session, &info) && matches(info.ref, ref) && first <= info.records &&
        count <= info.records - first;
    /* Join by the complete proposal identity. Local rejections have an
     * observation but no attempt. A staged result is diagnostic only.
     * Turns append contiguous indices. Ordering by turn first lets SQLite
     * stream both indexes instead of sorting every JSON body before emit. */
    q = ok ? prepare(s, "SELECT r.idx,CASE r.kind "
        "WHEN 'user' THEN json_object('turn',t.turn,'record',r.idx,'kind',r.kind,'provider',t.provider,"
        "'model',t.model,'finish',t.finish,'host_error',t.error,'body',mu_user_text(r.body,?4)) "
        "WHEN 'decision' THEN json_object('turn',t.turn,'record',r.idx,'kind',r.kind,'request',r.request,"
        "'decision',r.decision,'body',r.body,'group',CASE WHEN r.decision<>0 THEN 'terminal' "
        "WHEN EXISTS(SELECT 1 FROM records p WHERE p.run=r.run AND p.stream=r.stream AND p.kind='proposal' "
        "AND p.request=r.request AND p.published=1 AND NOT EXISTS(SELECT 1 FROM records result "
        "WHERE result.run=p.run AND result.stream=p.stream AND result.kind='observation' "
        "AND result.model=p.request AND result.action=p.action AND result.published=1)) "
        "THEN 'incomplete' ELSE 'closed' END) "
        "WHEN 'proposal' THEN json_object('turn',t.turn,'record',r.idx,'kind',r.kind,"
        "'request',r.request,'action',r.action,'name',r.name,'body',r.body,"
        "'attempt',a.request,'reviewed',a.reviewed,'state',CASE "
        "WHEN o.published=1 AND a.request IS NULL THEN 'local_'||o.status "
        "WHEN o.published=1 THEN o.status WHEN o.published=0 THEN 'unpublished' "
        "WHEN a.request IS NULL THEN 'not_attempted' ELSE 'outcome_unknown' END) "
        "WHEN 'observation' THEN json_object('turn',t.turn,'record',r.idx,'kind',r.kind,"
        "'request',r.request,'model_request',r.model,'action',r.action,'status',r.status,'body',r.body) "
        "WHEN 'steering' THEN json_object('turn',t.turn,'record',r.idx,'kind',r.kind,'request',r.request,"
        "'body',mu_user_text(r.body,?4)) END FROM turns t JOIN records r ON r.run=t.id "
        "LEFT JOIN attempts a ON r.kind='proposal' AND a.run=r.run AND a.stream=r.stream "
        "AND a.model=r.request AND a.action=r.action "
        "LEFT JOIN records o ON r.kind='proposal' AND o.run=r.run AND o.stream=r.stream "
        "AND o.kind='observation' AND o.model=r.request AND o.action=r.action "
        "WHERE t.session=?1 AND r.stream=0 AND r.published=1 AND r.idx>=?2 AND r.idx<?3 ORDER BY t.turn,r.idx") : NULL;
    ok = q && number(q, 1, ref.session) && number(q, 2, first) && number(q, 3, first + count) &&
        number(q, 4, view == MU_HISTORY_TASK_TEXT);
    for (n = 0; ok && n < count; ++n) {
        const char *line;
        ok = sqlite3_step(q) == SQLITE_ROW && size_column(q, 0, &index) && index == first+n;
        if (!ok) break;
        line = (const char *)sqlite3_column_text(q, 1);
        ok = line && strlen(line) == (size_t)sqlite3_column_bytes(q, 1);
        if (ok && emit(context, line)) {
            rejected = 1;
            break;
        }
    }
    if (ok && !rejected) ok = sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s)) return unavailable;
    if (!ok) return "Cannot read complete selection. Check revision, expiry and capacity";
    return rejected ? mu_history_sink_error : NULL;
}

mu_history_info_t mu_history_position(const mu_history_t *h)
{
    return h ? h->head : (mu_history_info_t){0};
}

static int start_turn(mu_history_t *h, mu_history_info_t *head, size_t now)
{
    mu_store_t *s = h->writer;
    sqlite3_stmt *q = prepare(s, "SELECT (SELECT count(*) FROM records)+(SELECT count(*) FROM attempts),"
        "(SELECT count(*) FROM sessions)");
    size_t count;
    int ok = q && sqlite3_step(q) == SQLITE_ROW && size_column(q, 0, &h->used) && size_column(q, 1, &count)
        && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
    if (head->ref.session) {
        mu_history_info_t disk;
        if (!describe(h, s, head->ref.session, &disk) || !matches(disk.ref, head->ref)) {
            h->failure = stale;
            return 0;
        }
        *head = disk;
    } else {
        if (count >= h->limits.sessions) { h->failure = full; return 0; }
        if (h->limits.days > (SIZE_MAX - now) / 86400u) return 0;
        head->expires = h->limits.days ? now + h->limits.days * 86400u : 0;
        q = prepare(s, "INSERT INTO sessions(revision,turns,records,expires) VALUES(0,0,0,?)");
        if (!changed(s, q, q && number(q, 1, head->expires), 1)) return 0;
        head->ref.session = (size_t)sqlite3_last_insert_rowid(s->db);
        strcpy(head->ref.collection, h->collection);
    }
    if (head->turns == SIZE_MAX || head->turns >= INT64_MAX) return 0;
    ++head->turns;
    head->updated = now;
    head->completed = head->stopped = 0;
    head->finish = -1;
    head->error = MU_HOST_NO_ERROR;
    strcpy(head->provider, h->provider);
    strcpy(head->model, h->model);
    q = prepare(s, "INSERT INTO turns(session,turn,created,provider,model) VALUES(?,?,?,?,?)");
    if (!changed(s, q, q && number(q, 1, head->ref.session) && number(q, 2, head->turns) &&
        number(q, 3, now) && bind_text(q, 4, head->provider) && bind_text(q, 5, head->model), 1)) return 0;
    s->run = (size_t)sqlite3_last_insert_rowid(s->db);
    s->is_reader = h->reader;
    s->receipt = h->receipt;
    s->task = head->ref.session;
    return 1;
}

static int advance(mu_store_t *s, mu_history_info_t *v)
{
    sqlite3_stmt *q;
    if (v->ref.revision >= INT64_MAX || v->ref.revision == SIZE_MAX) return 0;
    q = prepare(s, "UPDATE sessions SET turns=?,records=?,revision=revision+1,input=?,output=?,unknown=? "
                   "WHERE id=? AND revision=?");
    if (!changed(s, q, q && number(q, 1, v->turns) && number(q, 2, v->records) &&
        number(q, 3, v->input) && number(q, 4, v->output) && number(q, 5, v->unknown) &&
        number(q, 6, v->ref.session) && number(q, 7, v->ref.revision), 1)) return 0;
    ++v->ref.revision;
    return 1;
}
void mu_history_track(mu_history_t *h, mu_receipt_t *receipt)
{
    h->receipt = receipt;
}
static int save_locked(mu_history_t *h, mu_store_t *s)
{
    mu_history_info_t current;
    int ok;
    s->receipt = h->receipt;
    ok = h->enabled && describe(h, s, h->head.ref.session, &current) && matches(h->head.ref, current.ref);
    if (ok) ok = execute(s, "BEGIN IMMEDIATE") && mu_db_commit(s,
        mu_db_receipt_write(s, current.ref.session, NULL) && advance(s, &current));
    if (ok) h->head = current;
    return ok;
}
const char *mu_history_save(mu_history_t *h)
{
    mu_store_t *s = h && !h->failure && h->receipt ? acquire(h, NULL) : NULL;
    int ok;
    if (!s) return unavailable;
    ok = save_locked(h, s);
    if (mu_store_close(s)) return unavailable;
    return ok ? NULL : "Cannot save task status. Inspect /sessions and refresh the revision";
}
const char *mu_history_reserve_local(mu_history_t *h)
{
    if (!h || !h->writer || h->writer->run || !h->enabled || h->failure || !h->receipt ||
        !h->head.ref.session || !h->receipt->local_request || h->receipt->local_run)
        return "Start a saved task before accepting a worktree change";
    return save_locked(h,h->writer) ? NULL : "Cannot record the pending transfer. Refresh /sessions";
}
const char *mu_history_reserve_job(mu_history_t *h)
{
    if (!h || !h->writer || h->writer->run || !h->enabled || h->failure || !h->receipt ||
        !h->head.ref.session || h->receipt->live == SIZE_MAX) return "Start a saved task before launching a job";
    ++h->receipt->live;
    if (!save_locked(h, h->writer)) {
        --h->receipt->live;
        return "Cannot record pending launch. Refresh /sessions";
    }
    return NULL;
}

static int write_turn(void *context, size_t run, const mu_journal_entry_t *entry)
{
    mu_history_t *h = context;
    mu_history_info_t next = h->head;
    mu_journal_entry_t e;
    int ok, user;
    size_t i, now, added = 0, published = 0;
    mu_store_t *s;
    if (!entry) goto fail;
    e = *entry;
    if (!run || h->failure || e.first != h->local_records || e.stream || e.generation || !utc(&now)) goto fail;
    if (e.phase == MU_JOURNAL_ATTEMPT) {
        if (!e.request || !e.request->id || (e.request->kind != MU_ACTION_REQUEST &&
            e.request->kind != MU_MODEL_REQUEST) || e.records.count) goto fail;
    } else if ((e.phase != MU_JOURNAL_PUBLISHED && e.phase != MU_JOURNAL_OBSERVED) || e.request ||
               !e.records.count || !e.records.records || e.records.count > SIZE_MAX - next.records ||
               e.records.count > SIZE_MAX / sizeof(*e.records.records)) goto fail;
    user = e.phase == MU_JOURNAL_PUBLISHED && e.records.count == 1 &&
        e.records.records[0].kind == MU_RECORD_USER;
    for (i = 0; i < e.records.count; ++i) if (e.records.records[i].run_id != run) goto fail;
    if (user) {
        if (h->writer || h->local_run == SIZE_MAX || run != h->local_run + 1) goto fail;
        h->writer = acquire(h, NULL);
        if (!h->writer || !h->enabled) { h->failure = unavailable; goto fail; }
    } else if (!h->writer || run != h->local_run) goto fail;
    s = h->writer;
    if (!execute(s, "BEGIN IMMEDIATE")) goto fail;
    ok = !user || start_turn(h, &next, now);
    if (ok && next.expires && now >= next.expires) { h->failure = stale; ok = 0; }
    e.first = next.records;
    /* Reserve for the entire response before any external dispatch. Locally
     * denied tools have no attempt and must pay for their observation here. */
    if (ok) {
        size_t remaining = h->used <= h->limits.records ? h->limits.records - h->used : 0;
        if ((e.phase == MU_JOURNAL_ATTEMPT && e.max_records >= remaining) ||
            (e.phase == MU_JOURNAL_OBSERVED && e.records.count > remaining)) {
            h->failure = full;
            ok = 0;
        }
    }
    if (ok) ok = mu_db_record_delta(s, &e, &added);
    if (ok) ok = mu_db_receipt_write(s, next.ref.session, user ? NULL : &e);
    if (!ok && s->quota) h->failure = full;
    if (!ok && s->blocked_request) h->failure = "Reconcile pending effects in /sessions before writing or executing";
    if (e.phase == MU_JOURNAL_PUBLISHED) published = e.records.count;
    if (ok && (h->used > h->limits.records || added > h->limits.records - h->used)) {
        h->failure = full;
        ok = 0;
    }
    if (ok && published <= SIZE_MAX - next.records) next.records += published;
    else ok = 0;
    if (ok && published && e.records.records[0].kind == MU_RECORD_DECISION) {
        const mu_token_usage_t usage = e.records.records[0].data.decision.usage;
        if (!usage.known) ++next.unknown;
        else if (usage.input > SIZE_MAX - next.input || usage.output > SIZE_MAX - next.output) ok = 0;
        else { next.input += usage.input; next.output += usage.output; }
    }
    if (!mu_db_commit(s, ok && advance(s, &next))) goto fail;
    h->used += added;
    h->head = next;
    h->local_run = run;
    h->local_records += published;
    return 0;
fail:
    if (!h->failure) h->failure = failed;
    return 1;
}

const char *mu_history_bind(mu_history_t *h, const mu_history_ref_t *ref, const char *provider,
    const char *model, int (*is_reader)(mu_bytes_t), mu_turn_journal_t *journal)
{
    mu_history_info_t info = {0};
    if (!h || h->writer || !journal || !provider || !*provider || !model || !*model ||
        strlen(provider) >= sizeof(h->provider) || strlen(model) >= sizeof(h->model)) return unavailable;
    if (ref && (mu_history_get(h, ref->session, &info) || !matches(*ref, info.ref))) return stale;
    if (!h->enabled) return "Session saving is off";
    h->head = info;
    h->receipt = NULL;
    h->reader = is_reader;
    h->local_run = h->local_records = 0;
    h->failure = NULL;
    strcpy(h->provider, provider);
    strcpy(h->model, model);
    *journal = (mu_turn_journal_t){h, write_turn};
    return NULL;
}

const char *mu_history_finish(mu_history_t *h, const mu_host_result_t *result)
{
    mu_store_t *s;
    if (!h || !result) return failed;
    s = h->writer;
    if (s && !h->failure) {
        mu_history_info_t next = h->head;
        sqlite3_stmt *q = NULL;
        int ok = execute(s, "BEGIN IMMEDIATE");
        next.finish = result->has_finish ? (int)result->finish : -1;
        next.error = result->error;
        next.stopped = 1;
        next.completed = next.finish == MU_COMPLETED && next.error == MU_HOST_NO_ERROR;
        if (ok) q = prepare(s, "UPDATE turns SET finish=?,error=? WHERE id=? AND finish IS NULL");
        ok = changed(s, q, q && sqlite3_bind_int(q, 1, next.finish) == SQLITE_OK &&
            number(q, 2, next.error) && number(q, 3, s->run), 1);
        if (!mu_db_commit(s, ok && mu_db_receipt_write(s, next.ref.session, NULL) && advance(s, &next))) h->failure = failed;
        else h->head = next;
    }
    if (mu_store_close(s) && !h->failure) h->failure = failed;
    h->writer = NULL;
    return h->failure;
}

static int pending_effect(mu_history_t *h, mu_store_t *s, mu_history_pending_t *out)
{
    mu_store_pending_t pending;
    sqlite3_stmt *q;
    int ok;
    *out = (mu_history_pending_t){0};
    if (mu_store_pending(s, &pending)) return 0;
    if (!pending.run) {
        size_t task;
        size_t own = h->receipt ? h->head.ref.session : 0;
        if (!mu_db_active_jobs(s, own, &task)) return 0;
        if (!task) return 1;
        q = prepare(s, "SELECT revision,turns FROM sessions WHERE id=?");
        ok = q && number(q, 1, task) && sqlite3_step(q) == SQLITE_ROW &&
             size_column(q, 0, &out->ref.revision) && size_column(q, 1, &out->turn);
        if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
        out->ref.session = task;
        strcpy(out->ref.collection, h->collection);
        return 1;
    }
    q = prepare(s, "SELECT s.id,s.revision,t.turn,r.idx FROM turns t JOIN sessions s ON s.id=t.session "
        "JOIN attempts a ON a.run=t.id AND a.stream=0 JOIN records r ON r.run=t.id AND r.stream=a.stream "
        "AND r.kind='proposal' AND r.published=1 AND r.request=a.model AND r.action=a.action "
        "WHERE t.id=? AND a.request=?");
    ok = q && number(q, 1, pending.run) && number(q, 2, pending.request) && sqlite3_step(q) == SQLITE_ROW &&
        size_column(q, 0, &out->ref.session) && size_column(q, 1, &out->ref.revision) &&
        size_column(q, 2, &out->turn) && size_column(q, 3, &out->proposal) && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK || !ok) return 0;
    strcpy(out->ref.collection, h->collection);
    out->request = pending.request;
    out->observed = pending.observed;
    out->published = pending.published;
    return 1;
}

const char *mu_history_pending(mu_history_t *h, mu_history_pending_t *out)
{
    mu_history_pending_t p;
    mu_store_t *s;
    int ok;
    if (!h || !out) return unavailable;
    /* The worker may inspect the current collection between journal writes,
     * before asking for approval. Its turn already owns the exclusive lock. */
    s = h->writer ? h->writer : acquire(h, NULL);
    if (!s) return unavailable;
    ok = pending_effect(h, s, &p);
    if ((!h->writer && mu_store_close(s)) || !ok) return unavailable;
    *out = p;
    return NULL;
}

const char *mu_history_shell_begin(mu_history_t *h)
{
    mu_store_t *s = h ? acquire(h, NULL) : NULL;
    mu_history_pending_t pending;
    if (!s) return unavailable;
    if (!pending_effect(h, s, &pending)) { (void)mu_store_close(s); return unavailable; }
    if (pending.ref.session) {
        if (mu_store_close(s)) return unavailable;
        return "Reconcile pending effects in /sessions before shell commands";
    }
    h->writer = s;
    return NULL;
}

const char *mu_history_shell_end(mu_history_t *h)
{
    int failed_close;
    if (!h || !h->writer || h->writer->run) return unavailable;
    failed_close = mu_store_close(h->writer);
    h->writer = NULL;
    return failed_close ? unavailable : NULL;
}

const char *mu_history_deletion_ref(mu_history_t *h, size_t id, mu_history_ref_t *ref)
{
    mu_store_t *s = h && id && ref ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    size_t revision = 0;
    int ok;
    if (!s) return unavailable;
    q = prepare(s, "SELECT revision FROM sessions WHERE id=?");
    ok = q && number(q, 1, id) && sqlite3_step(q) == SQLITE_ROW && size_column(q, 0, &revision) &&
        revision && sqlite3_step(q) == SQLITE_DONE;
    if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
    if (mu_store_close(s)) return unavailable;
    if (!ok) return "No matching saved session";
    *ref = (mu_history_ref_t){.session = id, .revision = revision};
    strcpy(ref->collection, h->collection);
    return NULL;
}

const char *mu_history_review(mu_history_t *h, mu_history_pending_t p)
{
    mu_store_t *s = h ? acquire(h, NULL) : NULL;
    mu_history_pending_t current;
    sqlite3_stmt *q;
    int ok;
    if (!s) return unavailable;
    ok = pending_effect(h, s, &current) && matches(p.ref, current.ref) &&
         current.turn == p.turn && current.request == p.request && execute(s, "BEGIN IMMEDIATE");
    if (ok) {
        if (!p.request) ok = mu_db_review_jobs(s, p.ref.session);
        else {
            q = prepare(s, "UPDATE attempts AS a SET reviewed=1 WHERE stream=0 AND request=? AND "
                "run=(SELECT id FROM turns WHERE session=? AND turn=?) AND " UNRESOLVED);
            ok = changed(s, q, q && number(q, 1, p.request) && number(q, 2, p.ref.session) && number(q, 3, p.turn), 1);
        }
        q = ok ? prepare(s, "UPDATE sessions SET revision=revision+1 WHERE id=? AND revision=?") : NULL;
        ok = mu_db_commit(s, changed(s, q, q && number(q, 1, p.ref.session) && number(q, 2, p.ref.revision), 1));
    }
    if (mu_store_close(s)) return unavailable;
    return ok ? NULL : "Cannot reconcile. Check the original session, revision, turn and request";
}

const char *mu_history_delete(mu_history_t *h, mu_history_ref_t ref)
{
    static const char *const cleanup[] = {
        "DELETE FROM attempts WHERE run IN (SELECT id FROM turns WHERE session=?)",
        "DELETE FROM records WHERE run IN (SELECT id FROM turns WHERE session=?)",
        "DELETE FROM turns WHERE session=?",
        "DELETE FROM task_state WHERE task=?"
    };
    mu_store_t *s = h ? acquire(h, NULL) : NULL;
    sqlite3_stmt *q;
    size_t i;
    int ok;
    if (!s) return unavailable;
    ok = ref.session && !memcmp(h->collection, ref.collection, sizeof(h->collection)) &&
        execute(s, "BEGIN IMMEDIATE");
    if (ok) {
        q = prepare(s, s->receipts ?
            "DELETE FROM sessions WHERE id=?1 AND revision=?2 AND NOT EXISTS("
            "SELECT 1 FROM attempts a JOIN turns t ON a.run=t.id WHERE t.session=?1 AND " UNRESOLVED ") "
            "AND NOT EXISTS(SELECT 1 FROM task_state WHERE task=?1 AND live>0)" :
            "DELETE FROM sessions WHERE id=?1 AND revision=?2 AND NOT EXISTS("
            "SELECT 1 FROM attempts a JOIN turns t ON a.run=t.id WHERE t.session=?1 AND " UNRESOLVED ")");
        ok = changed(s, q, q && number(q, 1, ref.session) && number(q, 2, ref.revision), 1);
        for (i = 0; ok && i < sizeof(cleanup)/sizeof(*cleanup) - (s->receipts ? 0u : 1u); ++i) {
            q = prepare(s, cleanup[i]);
            ok = q && number(q, 1, ref.session) && sqlite3_step(q) == SQLITE_DONE;
            if (sqlite3_finalize(q) != SQLITE_OK) ok = 0;
        }
        ok = mu_db_commit(s, ok);
    }
    if (mu_store_close(s)) return unavailable;
    return ok ? NULL : "Cannot delete. Check the revision and reconcile unresolved effects first";
}
