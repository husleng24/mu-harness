#define _XOPEN_SOURCE 700
#include "store/history.h"
#include "mu_store.h"
#include "fake_adapters.h"
#include "shared/json.h"
#include "check.h"
#include "store_fault.h"
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static char directory[] = MU_TEST_TMP "/mu-history-XXXXXX";
static char workspace[] = MU_TEST_TMP "/mu-project-XXXXXX";
static mu_history_scope_t scope;
static mu_history_limits_t limits = {20, 2000, 16, 30};
static int fault_step, fault_kind, close_fault;

#ifdef MU_TEST_CLOSE_FAULT
int __real_sqlite3_close_v2(sqlite3 *db);
int __wrap_sqlite3_close_v2(sqlite3 *db)
{
    int result = __real_sqlite3_close_v2(db);
    return close_fault ? SQLITE_IOERR_CLOSE : result;
}
#endif

static mu_history_t *open_history(int create)
{
    mu_history_t *h = NULL;
    const char *error = mu_history_open(&scope, create ? &limits : NULL, &h);
    if (error) fprintf(stderr, "%s\n", error);
    CHECK(!error && h);
    return h;
}

static mu_bytes_t steer(void *ctx, size_t request)
{
    (void)ctx; (void)request;
    return (mu_bytes_t){(const unsigned char *)"sum", 3};
}

typedef struct {
    size_t count, users, decisions, steering;
    const char *answer;
} log_check_t;

static int inspect(void *context, const char *line)
{
    log_check_t *v = context;
    mu_json_t json = {0};
    yyjson_val *row, *type;
    CHECK(mu_json_read(&json, line, strlen(line), 4096));
    row = yyjson_doc_get_root(json.doc);
    type = yyjson_obj_get(row, "kind");
    CHECK(yyjson_get_uint(yyjson_obj_get(row, "record")) == v->count++);
    if (yyjson_equals_str(type, "user")) {
        ++v->users;
        CHECK(yyjson_get_uint(yyjson_obj_get(row, "turn")) == v->users);
    } else if (yyjson_equals_str(type, "decision")) {
        if (yyjson_get_uint(yyjson_obj_get(row, "request")) == 1) ++v->decisions;
        if (v->count == 8) CHECK(yyjson_equals_str(yyjson_obj_get(row, "body"), v->answer));
    } else if (yyjson_equals_str(type, "steering")) ++v->steering;
    mu_json_close(&json);
    return 0;
}

static void two_turns(void)
{
    mu_history_t *h = open_history(1);
    mu_turn_journal_t journal;
    mu_history_info_t info;
    mu_fake_fixture_t f;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_record_t records[32];
    unsigned char kernel[2048], pool[1024];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, pool, sizeof(pool)};
    mu_host_config_t config = {.kernel = {8,3,128}, .authorize = mu_fake_authorize, .steer = steer};
    mu_host_session_t session = {0};
    mu_host_result_t result;
    mu_bytes_t task = {(const unsigned char *)"task",4};
    log_check_t log = {.answer = "8"};
    mu_fake_init(&f, 7); model = mu_fake_model(&f); tools = mu_fake_tools(&f);
    CHECK(!mu_history_bind(h, NULL, "fake", "test", NULL, &journal));
    CHECK(!mu_host_session_init_logged(&session, &model, &storage, &journal));
    CHECK(!mu_host_session_run(&session, &config, &tools, task, &result));
    CHECK(result.finish == MU_COMPLETED && result.context.count == 6);
    CHECK(!mu_history_finish(h, &result));
    f.value = 100;
    CHECK(!mu_host_session_run(&session, &config, &tools, task, &result));
    CHECK(result.finish == MU_COMPLETED && result.context.count == 8);
    CHECK(!mu_history_finish(h, &result));
    CHECK(!mu_host_session_close(&session));
    CHECK(!mu_history_close(h));

    h = open_history(0);
    CHECK(!mu_history_get(h, 0, &info));
    CHECK(info.ref.session == 1 && info.turns == 2 && info.records == 8 && info.completed);
    CHECK(!mu_history_read(h, info.ref, 0, info.records, MU_HISTORY_FULL, inspect, &log));
    CHECK(log.count == 8 && log.users == 2 && log.decisions == 2 && log.steering == 1);
    CHECK(f.tool_stats.executed == 1 && f.model_stats.prepared == 3);
    CHECK(!mu_history_close(h));
}

typedef struct {
    mu_turn_journal_t actual;
    int stop;
} crash_t;
static int effect_fd;
static int corrupt_event;
static int (*original)(void *, const mu_request_t *, const mu_cancel_t *, mu_tool_output_t *);

static int effect(void *state, const mu_request_t *r, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    CHECK(write(effect_fd, "X", 1) == 1);
    return original(state, r, cancel, out);
}

/* Stop on either side of the external execution, through the same Host. */
static int checkpoint(void *context, size_t run, const mu_journal_entry_t *e)
{
    crash_t *c = context;
    int step = e->phase == MU_JOURNAL_ATTEMPT ?
        (e->request->kind == MU_ACTION_REQUEST ? 1 : 0) :
        (e->records.records[0].kind == MU_RECORD_OBSERVATION ?
            (e->phase == MU_JOURNAL_OBSERVED ? 2 : 3) : 0);
    int rc;
    if (step && c->stop == 2 * step - 1) _exit(70);
    if (corrupt_event) {
        mu_journal_entry_t copy = *e;
        mu_request_t proposal;
        mu_record_t result;
        if (step == 1) {
            proposal = *e->request;
            if (corrupt_event == 1) ++copy.stream;
            if (corrupt_event == 2) ++proposal.data.action.model_request_id;
            if (corrupt_event == 3) ++proposal.data.action.action.id;
            if (corrupt_event == 4) proposal.data.action.action.arguments = (mu_bytes_t){(const unsigned char *)"[]", 2};
            copy.request = &proposal;
        } else if (step == 2 || step == 3) {
            result = *e->records.records;
            if (step == 2 && corrupt_event == 5) ++result.data.observation.action_id;
            if (step == 2 && corrupt_event == 6) ++result.data.observation.model_request_id;
            if (step == 2 && corrupt_event == 7) ++result.run_id;
            if (step == 3 && corrupt_event == 8) result.data.observation.output = (mu_bytes_t){(const unsigned char *)"X", 1};
            if (step == 3 && corrupt_event == 9) result.data.observation.status = MU_ACTION_ERROR;
            copy.records.records = &result;
        }
        return c->actual.write(c->actual.context, run, &copy);
    }
    if (step && step == fault_step) inject = fault_kind;
    rc = c->actual.write(c->actual.context, run, e);
    if (step && c->stop == 2 * step && !rc) _exit(70);
    return rc;
}

static int reader(mu_bytes_t name)
{
    return name.size == 6 && !memcmp(name.data, "lookup", 6);
}

static mu_host_error_t run_one(mu_history_t *h, const mu_history_ref_t *ref, int stop, int read_only)
{
    crash_t c = {.stop = stop};
    mu_receipt_t receipt = {.budget = {.granted = 4}};
    mu_turn_journal_t journal = {&c, checkpoint};
    mu_fake_fixture_t f;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_record_t records[32];
    unsigned char kernel[2048], pool[1024];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, pool, sizeof(pool)};
    mu_host_config_t config = {.kernel = {8,3,128}, .authorize = mu_fake_authorize};
    mu_host_session_t session = {0};
    mu_host_result_t result;
    mu_bytes_t task = {(const unsigned char *)"task",4};
    mu_fake_init(&f, 17); model = mu_fake_model(&f); tools = mu_fake_tools(&f);
    if (!read_only) { original = tools.execute; tools.execute = effect; }
    CHECK(!mu_history_bind(h, ref, "fake", "test", read_only ? reader : NULL, &c.actual));
    if (ref) CHECK(!mu_history_receipt(h, *ref, &receipt));
    if (stop || fault_step || receipt.known) mu_history_track(h, &receipt);
    CHECK(!mu_host_session_init_logged(&session, &model, &storage, &journal));
    CHECK(!mu_host_session_run(&session, &config, &tools, task, &result));
    if (stop == 7) _exit(70);
    if (fault_step == 4) inject = fault_kind;
    close_fault = fault_step == 5;
    CHECK((mu_history_finish(h, &result) != NULL) == (result.error == MU_HOST_JOURNAL || fault_step >= 4));
    mu_history_track(h, NULL);
    close_fault = 0;
    if (result.error != MU_HOST_NO_ERROR) CHECK(!mu_host_session_ready(&session));
    if (fault_step >= 1 && fault_step <= 3) {
        CHECK(result.error == MU_HOST_JOURNAL && f.model_stats.prepared == 1);
        CHECK(result.context.count == (fault_step == 3 ? 4u : 3u));
        CHECK(mu_history_position(h).records == 3);
    }
    if (stop == 8) _exit(70);
    CHECK(!mu_host_session_close(&session));
    return result.error;
}

/* Neither a legacy database nor a malformed collection can opt a workspace
 * into saving. A newly opened replacement cannot inherit a cached preview. */
static void collection_identity(void)
{
    mu_store_t *legacy;
    mu_history_t *pinned = open_history(0), *other = NULL;
    mu_history_info_t prior, current;
    char path[256];
    sqlite3 *db;
    CHECK(!mu_history_get(pinned, 0, &prior));
    CHECK(!mu_store_open(directory, workspace, 1, &legacy) && !mu_store_close(legacy));
    CHECK(snprintf(path, sizeof(path), "%s/sessions.sqlite3", directory) > 0);
    CHECK(sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(db, "PRAGMA user_version=3", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(mu_history_open(&scope, NULL, &other) && !other);
    CHECK(!mu_store_open(directory, workspace, 0, &legacy) && !mu_store_close(legacy));
    CHECK(sqlite3_exec(db, "PRAGMA user_version=2;UPDATE history SET enabled=4294967297",
        NULL, NULL, NULL) == SQLITE_OK);
    CHECK(mu_history_open(&scope, NULL, &other) && !other);
    CHECK(sqlite3_exec(db, "UPDATE history SET enabled=1,identity=hex(randomblob(16))",
        NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_close(db) == SQLITE_OK);
    CHECK(mu_history_get(pinned, 0, &current) && !mu_history_close(pinned));
    other = open_history(0);
    CHECK(mu_history_check(other, prior.ref) && !mu_history_get(other, 0, &current));
    CHECK(current.ref.session == prior.ref.session && current.ref.revision == prior.ref.revision);
    CHECK(strcmp(current.ref.collection, prior.ref.collection) && !mu_history_close(other));
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", directory) > 0 && !unlink(path));
}

static int reject_record(void *context, const char *line)
{
    size_t *visited = context;
    CHECK(*line);
    ++*visited;
    return 1;
}

static void selection(void)
{
    mu_history_t *a = open_history(0), *b = open_history(0);
    mu_history_info_t first, latest;
    log_check_t log = {.answer = "8"};
    mu_history_ref_t preview;
    mu_history_item_t items[2];
    mu_turn_journal_t journal;
    mu_history_t *unexpected = NULL;
    mu_history_scope_t other = scope;
    size_t count, turn, visited = 0;
    int more;
    CHECK(!mu_history_get(a, 0, &first) && first.ref.session == 1);
    CHECK(mu_history_read(a, first.ref, 0, first.records, MU_HISTORY_FULL, reject_record, &visited) == mu_history_sink_error);
    CHECK(visited == 1);
#ifdef MU_TEST_CLOSE_FAULT
    {
        const char *error;
        close_fault = 1;
        error = mu_history_read(a, first.ref, 0, first.records, MU_HISTORY_FULL, reject_record, &visited);
        close_fault = 0;
        CHECK(visited == 2 && error && error != mu_history_sink_error);
    }
#endif
    CHECK(!mu_history_last_observation(a, first.ref, &turn) && turn == 1);
    CHECK(!mu_history_deletion_ref(a, first.ref.session, &preview));
    CHECK(mu_history_deletion_ref(a, first.ref.session + 1, &preview));
    CHECK(preview.session == first.ref.session && preview.revision == first.ref.revision &&
          !strcmp(preview.collection, first.ref.collection));
    CHECK(!mu_history_open(&scope, NULL, &unexpected) && !mu_history_close(unexpected));
    unexpected = NULL;
    other.identity.inode ^= 1;
    CHECK(mu_history_open(&other, NULL, &unexpected) && !unexpected);
    CHECK(mu_history_open(&scope, &limits, &unexpected) && !unexpected);
    CHECK(!run_one(b, NULL, 0, 1));
    CHECK(!mu_history_list(a, 0, items, 1, &count, &more));
    CHECK(more && count == 1 && items[0].info.ref.session == 2 && !strcmp(items[0].title, "task"));
    CHECK(!mu_history_list(a, 1, items, 2, &count, &more));
    CHECK(!more && count == 1 && items[0].info.ref.session == 1);
    CHECK(!run_one(b, &first.ref, 0, 1));
    CHECK(!mu_history_get(b, 0, &latest) && latest.ref.session == 1 && latest.turns == 3);
    /* Session 2 used a physical run ID between turns 2 and 3 of session 1. */
    CHECK(!mu_history_read(a, latest.ref, 0, latest.records, MU_HISTORY_FULL, inspect, &log));
    CHECK(log.users == 3 && log.count == 13);
    CHECK(mu_history_last_observation(a, first.ref, &turn) && turn == 1);
    CHECK(!mu_history_last_observation(a, latest.ref, &turn) && turn == 3);
    CHECK(mu_history_bind(a, &first.ref, "fake", "test", reader, &journal));
    CHECK(mu_history_delete(a, first.ref));
    CHECK(!mu_history_set_enabled(a, 0) && !mu_history_enabled(a));
    CHECK(mu_history_bind(a, &latest.ref, "fake", "test", reader, &journal));
    CHECK(!mu_history_get(a, 1, &first) && first.records == 13);
    CHECK(!mu_history_set_enabled(a, 1) && mu_history_enabled(a));
    CHECK(!mu_history_close(a) && !mu_history_close(b));
}

static void competing_writers(void)
{
    mu_history_t *a = open_history(0), *b = open_history(0);
    mu_history_info_t prior, saved;
    mu_fake_fixture_t f;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_record_t records[32];
    unsigned char kernel[2048], pool[1024];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, pool, sizeof(pool)};
    mu_host_config_t config = {.kernel = {8,3,128}, .authorize = mu_fake_authorize};
    mu_host_session_t session = {0};
    mu_host_result_t result;
    mu_turn_journal_t journal;
    mu_bytes_t task = {(const unsigned char *)"new message", 11};
    mu_fake_init(&f, 1); model = mu_fake_model(&f); tools = mu_fake_tools(&f);
    CHECK(!mu_history_get(a, 0, &prior));
    CHECK(!mu_history_bind(a, &prior.ref, "fake", "test", reader, &journal));
    CHECK(!mu_host_session_init_logged(&session, &model, &storage, &journal));
    CHECK(!mu_history_shell_begin(b));
    CHECK(mu_history_shell_begin(a) && mu_history_get(a, 0, &saved));
    CHECK(!mu_history_shell_end(b));
    /* a has already bound its Host. b wins the race to publish USER. */
    CHECK(!run_one(b, &prior.ref, 0, 1));
    CHECK(!mu_host_session_run(&session, &config, &tools, task, &result));
    CHECK(result.error == MU_HOST_JOURNAL && !f.model_stats.opened && !f.tool_stats.opened);
    CHECK(mu_history_finish(a, &result) && !mu_host_session_ready(&session));
    CHECK(!mu_host_session_close(&session));
    CHECK(!mu_history_get(a, 0, &saved) && saved.turns == prior.turns + 1);
    CHECK(saved.records == prior.records + 5 && mu_history_delete(a, prior.ref));
    CHECK(!mu_history_close(a) && !mu_history_close(b));
}

static void mismatched_associations(void)
{
    mu_history_t *h = open_history(0);
    for (corrupt_event = 1; corrupt_event <= 9; ++corrupt_event) {
        mu_history_info_t info;
        CHECK(run_one(h, NULL, 0, 1) == MU_HOST_JOURNAL);
        CHECK(!mu_history_get(h, 0, &info) && info.records == 3 && !info.stopped);
        CHECK(!mu_history_delete(h, info.ref));
    }
    corrupt_event = 0;
    CHECK(!mu_history_close(h));
}

static void expire_latest(void)
{
    char path[256];
    sqlite3 *db;
    CHECK(snprintf(path, sizeof(path), "%s/sessions.sqlite3", directory) > 0);
    CHECK(sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE, NULL) == SQLITE_OK);
    CHECK(sqlite3_exec(db, "UPDATE sessions SET expires=1 WHERE id=(SELECT session FROM turns "
        "ORDER BY id DESC LIMIT 1)", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_changes(db) == 1 && sqlite3_close(db) == SQLITE_OK);
}

/* Reopening SQLite in a forked copy can crash inside macOS logging before
 * the intended checkpoint. Carry only the counter and paths across exec. */
enum { COUNTER_FD = 3 };

static void crash_at(const char *self, int point)
{
    char step[] = {(char)('0' + point), 0};
    int status;
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        if (point && dup2(effect_fd, COUNTER_FD) < 0) _exit(1);
        execl(self, self, "--crash", step, directory, workspace, (char *)NULL);
        _exit(1);
    }
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 70);
}

static void crash_child(int point)
{
    mu_history_t *h = open_history(0);
    mu_receipt_t receipt = {0};
    if (point) {
        effect_fd = COUNTER_FD;
        (void)run_one(h, NULL, point, 0);
        _exit(1);
    }
    CHECK(run_one(h, NULL, 0, 1) == MU_HOST_NO_ERROR);
    receipt.local_request = 9;
    mu_history_track(h, &receipt);
    CHECK(mu_history_reserve_local(h));
    CHECK(!mu_history_shell_begin(h) && !mu_history_reserve_local(h));
    _exit(70);
}

static void crashes(const char *self)
{
    char path[] = MU_TEST_TMP "/mu-counter-XXXXXX";
    int point;
    effect_fd = mkstemp(path);
    CHECK(effect_fd >= 0 && !unlink(path));
    for (point = 1; point <= 8; ++point) {
        size_t turn;
        mu_history_t *h;
        mu_history_info_t info, saved;
        mu_receipt_t receipt = {0};
        mu_history_pending_t pending, wrong;
        off_t before = lseek(effect_fd, 0, SEEK_END);
        CHECK(before >= 0);
        crash_at(self, point);
        h = open_history(0);
        CHECK(!mu_history_get(h, 0, &info));
        CHECK(info.turns == 1 && info.completed == (point == 8) && info.stopped == (point == 8));
        CHECK(info.records == (point < 6 ? 3u : point == 6 ? 4u : 5u));
        CHECK(!mu_history_receipt(h, info.ref, &receipt) && receipt.known && receipt.gap);
        CHECK(receipt.budget.granted == 4 && receipt.budget.charged == (point < 7 ? 1u : 2u));
        CHECK(receipt.uncertain == (point >= 2 && point < 6));
        if (point == 8) {
            mu_turn_journal_t journal;
            mu_receipt_t unrelated = {.budget = receipt.budget};
            CHECK(!mu_history_bind(h, &info.ref, "fake", "test", reader, &journal));
            mu_history_track(h, &unrelated);
            CHECK(mu_history_save(h));
            mu_history_track(h, NULL);
            CHECK(!mu_history_check(h, info.ref));
        }
        CHECK(!mu_history_last_observation(h, info.ref, &turn) && turn == (point >= 6 ? 1u : 0u));
        CHECK(!mu_history_pending(h, &pending));
        if (point >= 2 && point <= 5) {
            CHECK(pending.ref.session == info.ref.session && pending.turn == 1 && pending.request == 2);
            CHECK(pending.observed == (point >= 4) && !pending.published);
            CHECK(mu_history_delete(h, info.ref));
            CHECK(mu_history_shell_begin(h) && mu_history_set_enabled(h, 0));
            CHECK(!mu_history_close(h));
            h = open_history(0);
            CHECK(run_one(h, NULL, 0, 0) == MU_HOST_JOURNAL);
            CHECK(run_one(h, &info.ref, 0, 1) == MU_HOST_NO_ERROR);
            CHECK(!mu_history_get(h, info.ref.session, &saved) && saved.turns == 2 && saved.completed);
            CHECK(!mu_history_receipt(h, saved.ref, &receipt) && receipt.known && receipt.uncertain);
            CHECK(receipt.budget.charged == 3 && mu_budget_left(receipt.budget) == 1);
            CHECK(mu_history_review(h, pending));
            CHECK(!mu_history_pending(h, &pending));
            if (point == 4) {
                mu_history_ref_t ref;
                log_check_t log = {0};
                mu_history_item_t items[1];
                size_t count;
                int more;
                expire_latest();
                CHECK(mu_history_last_observation(h, saved.ref, &turn) && turn == 0);
                CHECK(mu_history_get(h, 0, &saved) && mu_history_get(h, info.ref.session, &saved));
                CHECK(mu_history_read(h, pending.ref, 0, 1, MU_HISTORY_FULL, inspect, &log) && !log.count);
                CHECK(!mu_history_list(h, 0, items, 1, &count, &more));
                CHECK(count == 1 && more && items[0].expired && !items[0].title[0] && !items[0].info.model[0]);
                CHECK(!mu_history_deletion_ref(h, info.ref.session, &ref) && mu_history_delete(h, ref));
                CHECK(mu_history_shell_begin(h) && !mu_history_pending(h, &pending) && pending.observed);
            }
            wrong = pending; ++wrong.request;
            CHECK(mu_history_review(h, wrong));
            CHECK(!mu_history_review(h, pending) && mu_history_review(h, pending));
            CHECK(!mu_history_pending(h, &pending) && !pending.ref.session);
            CHECK(!mu_history_deletion_ref(h, info.ref.session, &info.ref));
        } else CHECK(!pending.ref.session);
        CHECK(lseek(effect_fd, 0, SEEK_END) == before + (point > 2));
        CHECK(!mu_history_delete(h, info.ref));
        CHECK(mu_history_get(h, info.ref.session, &saved));
        CHECK(!mu_history_close(h));
    }
    CHECK(!close(effect_fd));
}


/* An operator transfer is independent of model requests. A crash
 * after reservation must survive reopening, even without a process ID. */
static void transfer_crash(const char *self)
{
    mu_history_t *h;
    mu_history_info_t info;
    mu_history_pending_t pending;
    mu_receipt_t receipt = {0};
    crash_at(self, 0);
    h = open_history(0);
    CHECK(!mu_history_get(h,0,&info) && !mu_history_receipt(h,info.ref,&receipt));
    CHECK(receipt.live == 1 && strstr(receipt.resources,"Worktree operation 9 unconfirmed"));
    CHECK(!mu_history_pending(h,&pending) && pending.ref.session == info.ref.session && !pending.request);
    CHECK(mu_history_shell_begin(h) && mu_history_delete(h,info.ref));
    CHECK(!mu_history_review(h,pending) && mu_history_review(h,pending));
    CHECK(!mu_history_get(h,0,&info) && !mu_history_receipt(h,info.ref,&receipt));
    CHECK(!receipt.live && receipt.uncertain);
    CHECK(!mu_history_delete(h,info.ref) && !mu_history_close(h));
}

static void disk_errors(void)
{
    char path[] = MU_TEST_TMP "/mu-effects-XXXXXX";
    sqlite3_vfs vfs;
    int last = 4;
#ifdef MU_TEST_CLOSE_FAULT
    last = 5;
#endif
    effect_fd = mkstemp(path);
    CHECK(effect_fd >= 0 && !unlink(path));
    install_faults(&vfs);
    for (fault_step = 1; fault_step <= last; ++fault_step) {
        for (fault_kind = 1; fault_kind <= (fault_step == 5 ? 1 : 3); ++fault_kind) {
            mu_history_t *h = open_history(0);
            mu_history_info_t info;
            mu_history_pending_t p;
            off_t before = lseek(effect_fd, 0, SEEK_END);
            hits = 0;
            CHECK(run_one(h, NULL, 0, 0) == (fault_step < 4 ? MU_HOST_JOURNAL : MU_HOST_NO_ERROR));
            CHECK(hits == (fault_step != 5));
            CHECK(!mu_history_close(h));
            h = open_history(0);
            CHECK(!mu_history_get(h, 0, &info));
            CHECK(info.records == (fault_step < 4 ? 3u : 5u));
            CHECK(info.stopped == (fault_step == 5));
            CHECK(!mu_history_pending(h, &p));
            CHECK(p.ref.session == (fault_step == 2 || fault_step == 3 ? info.ref.session : 0u));
            if (p.ref.session) {
                CHECK(p.observed == (fault_step == 3) && !p.published);
                CHECK(!mu_history_review(h, p));
                CHECK(!mu_history_get(h, info.ref.session, &info));
            }
            CHECK(lseek(effect_fd, 0, SEEK_END) == before + (fault_step != 1));
            CHECK(!mu_history_delete(h, info.ref) && !mu_history_close(h));
        }
    }
    fault_step = 0;
    CHECK(sqlite3_vfs_unregister(&vfs) == SQLITE_OK);
    CHECK(!close(effect_fd));
}

static int compare_user(void *context, const char *line)
{
    const mu_bytes_t *expected = context;
    mu_json_t json = {0};
    yyjson_val *body;
    CHECK(mu_json_read(&json, line, strlen(line), 1024 * 1024));
    body = yyjson_obj_get(yyjson_doc_get_root(json.doc), "body");
    CHECK(mu_json_string(body) && yyjson_get_len(body) == expected->size);
    CHECK(!memcmp(mu_json_string(body), expected->data, expected->size));
    mu_json_close(&json);
    return 0;
}

static mu_bytes_t user_payload(unsigned char *data, size_t size)
{
    const char prefix[] = "{\"task\":\"keep\\n\\u03bc\\\"\\\\\",\"workspace_rules\":\"prior\","
                          "\"handoff\":[{\"task\":\"hidden\",\"data\":\"";
    const char suffix[] = "\"}]}";
    CHECK(size >= sizeof(prefix) + sizeof(suffix));
    memset(data, 'x', size);
    memcpy(data, prefix, sizeof(prefix) - 1);
    memcpy(data + size - (sizeof(suffix) - 1), suffix, sizeof(suffix) - 1);
    return (mu_bytes_t){data, size};
}

static void unreadable(mu_history_t *history, mu_history_ref_t ref, size_t index, mu_history_view_t view)
{
    size_t visited = 0;
    const char *error = mu_history_read(history, ref, index, 1, view, reject_record, &visited);
    CHECK(error && error != mu_history_sink_error && !visited);
}

/* Exercise the actual USER transaction, then reopen and verify the public
 * bytes independently of the stored representation. */
static void large_users(const char *path)
{
    static const size_t sizes[] = {4096, 4095, 4096, 262144};
    static const unsigned char prompt[] = "keep\n\xce\xbc\"\\";
    static const unsigned char note[] = "{\"task\":\"revise\",\"steering\":true,\"user_shell\":\"private\"}";
    mu_bytes_t task = {prompt, sizeof(prompt) - 1};
    mu_bytes_t steering = {note, sizeof(note) - 1}, update = {(const unsigned char *)"revise", 6};
    unsigned char *data = malloc(262144);
    mu_history_t *h = open_history(1);
    mu_turn_journal_t journal;
    mu_history_info_t info;
    mu_record_t user = {.kind = MU_RECORD_USER};
    mu_journal_entry_t entry = {.phase = MU_JOURNAL_PUBLISHED, .records = {&user, 1}};
    mu_host_result_t stopped = {.has_finish = 1, .finish = MU_CANCELLED};
    size_t i;
    sqlite3 *db;
    sqlite3_stmt *q;
    CHECK(data);
    CHECK(!mu_history_bind(h, NULL, "fake", "test", NULL, &journal));
    for (i = 0; i < 4; ++i) {
        user.run_id = i + 1;
        entry.first = i;
        user.data.user = user_payload(data, sizes[i]);
        CHECK(!journal.write(journal.context, i + 1, &entry));
        if (i == 3) {
            user.kind = MU_RECORD_STEERING;
            user.request_id = 1;
            user.data.user = steering;
            ++entry.first;
            CHECK(!journal.write(journal.context, i + 1, &entry));
        }
        CHECK(!mu_history_finish(h, &stopped));
    }
    CHECK(!mu_history_close(h));
    CHECK(sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE, NULL) == SQLITE_OK);
    CHECK(sqlite3_prepare_v2(db, "SELECT body FROM records ORDER BY idx", -1, &q, NULL) == SQLITE_OK);
    for (i = 0; i < 4; ++i) {
        CHECK(sqlite3_step(q) == SQLITE_ROW);
        CHECK(sqlite3_column_type(q, 0) == (i < 2 ? SQLITE_TEXT : SQLITE_BLOB));
        if (i >= 2) CHECK((size_t)sqlite3_column_bytes(q, 0) < sizes[i]);
    }
    CHECK(sqlite3_step(q) == SQLITE_ROW && sqlite3_column_type(q, 0) == SQLITE_TEXT);
    CHECK(sqlite3_step(q) == SQLITE_DONE && sqlite3_finalize(q) == SQLITE_OK);
    h = open_history(0);
    CHECK(!mu_history_get(h, 0, &info) && info.records == 5);
    for (i = 0; i < 4; ++i) {
        mu_bytes_t expected = user_payload(data, sizes[i]);
        CHECK(!mu_history_read(h, info.ref, i, 1, MU_HISTORY_FULL, compare_user, &expected));
        CHECK(!mu_history_read(h, info.ref, i, 1, MU_HISTORY_TASK_TEXT, compare_user, &task));
    }
    CHECK(!mu_history_read(h, info.ref, 4, 1, MU_HISTORY_FULL, compare_user, &steering));
    CHECK(!mu_history_read(h, info.ref, 4, 1, MU_HISTORY_TASK_TEXT, compare_user, &update));
    unreadable(h, info.ref, 1, (mu_history_view_t)2);
    CHECK(sqlite3_exec(db, "UPDATE records SET body='{\"task\":\"one\",\"task\":\"two\"}' WHERE idx=1;"
                           "UPDATE records SET body='{\"task\":\"before\\u0000after\"}' WHERE idx=4",
                       NULL, NULL, NULL) == SQLITE_OK);
    unreadable(h, info.ref, 1, MU_HISTORY_TASK_TEXT);
    unreadable(h, info.ref, 4, MU_HISTORY_TASK_TEXT);
    CHECK(sqlite3_exec(db, "UPDATE records SET body=CAST(body||x'00' AS BLOB) WHERE idx=2;"
                           "UPDATE records SET body=substr(body,1,length(body)-1) WHERE idx=3",
                       NULL, NULL, NULL) == SQLITE_OK);
    for (i = 2; i < 4; ++i) {
        unreadable(h, info.ref, i, MU_HISTORY_FULL);
        unreadable(h, info.ref, i, MU_HISTORY_TASK_TEXT);
    }
    /* SQLite accepts arbitrary bytes cast to TEXT. The storage class must
     * not bypass the validation applied to a decompressed body. */
    CHECK(sqlite3_exec(db, "UPDATE records SET body=CAST(x'610062' AS TEXT) WHERE idx=1;"
                           "UPDATE records SET body=CAST(x'ff' AS TEXT) WHERE idx=2;"
                           "UPDATE records SET body=printf('%262145s','x') WHERE idx=3",
                       NULL, NULL, NULL) == SQLITE_OK);
    for (i = 1; i < 4; ++i) {
        unreadable(h, info.ref, i, MU_HISTORY_FULL);
        unreadable(h, info.ref, i, MU_HISTORY_TASK_TEXT);
    }
    CHECK(sqlite3_close(db) == SQLITE_OK && !mu_history_close(h));
    free(data);
}

int main(int argc, char **argv)
{
    struct stat st;
    char path[256];
    if (argc > 1) {
        CHECK(argc == 5 && !strcmp(argv[1], "--crash") && strlen(argv[2]) == 1);
        CHECK(argv[2][0] >= '0' && argv[2][0] <= '8' && !stat(argv[4], &st));
        scope = (mu_history_scope_t){argv[3], argv[4], {(uintmax_t)st.st_dev, st.st_ino}};
        crash_child(argv[2][0] - '0');
    }
    CHECK(mkdtemp(directory) && mkdtemp(workspace) && !stat(workspace, &st));
    scope = (mu_history_scope_t){directory, workspace, {(uintmax_t)st.st_dev, st.st_ino}};
    CHECK(snprintf(path, sizeof(path), "%s/sessions.sqlite3", directory) > 0);
    large_users(path);
    CHECK(!unlink(path));
    two_turns();
    collection_identity();
    selection();
    competing_writers();
    mismatched_associations();
    crashes(argv[0]);
    transfer_crash(argv[0]);
    disk_errors();
    CHECK(!unlink(path) && !rmdir(directory) && !rmdir(workspace));
    puts("history: durable turns, repeated IDs and steering passed");
    return 0;
}
