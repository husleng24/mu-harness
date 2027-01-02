#define _POSIX_C_SOURCE 200809L
#include "mu_store.h"
#include "store/receipt.h"
#include "mu_knowledge.h"
#include "fake_adapters.h"
#include "shared/json.h"
#include "check.h"
#include "store_fault.h"
#include <fcntl.h>
#include <sqlite3.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static char directory[] = "/tmp/mu-store-XXXXXX", workspace[] = "/tmp/mu-work-XXXXXX";
static char database[256], counter[256];
static mu_host_journal_t actual;
static int stop_at, fail_at, cancel_at, calls, close_fault;
static mu_fake_fixture_t f;
static int (*execute_tool)(void *, const mu_request_t *, const mu_cancel_t *, mu_tool_output_t *);

int __real_sqlite3_close_v2(sqlite3 *db);
int __wrap_sqlite3_close_v2(sqlite3 *db)
{
    int result = __real_sqlite3_close_v2(db);
    return close_fault ? SQLITE_IOERR_CLOSE : result;
}

static int arm, fault;

static int effect(void *state, const mu_request_t *r, const mu_cancel_t *cancel, mu_tool_output_t *out)
{
    int fd = open(counter, O_APPEND | O_WRONLY | O_CREAT, 0600);
    CHECK(fd >= 0 && write(fd, "x", 1) == 1 && fsync(fd) == 0 && close(fd) == 0);
    if (stop_at == 10) _exit(70);
    return execute_tool(state, r, cancel, out);
}

static int capture(void *context, const mu_journal_entry_t *e)
{
    int rc;
    (void)context;
    ++calls;
    if (calls == fail_at) return 1;
    if (calls == arm) inject = fault;
    if (stop_at == 11 && calls == 7) _exit(70);
    rc = actual.write(actual.context, e);
    if (!rc && calls == stop_at) _exit(70);
    if (calls == cancel_at) f.cancel = 1;
    return rc;
}

static mu_store_t *open_store(int manage)
{
    mu_store_t *s = NULL;
    CHECK(!mu_store_open(directory, manage ? NULL : workspace, !manage, &s));
    return s;
}

static mu_session_result_t run_started(int deny)
{
    mu_session_config_t c = {0};
    mu_memory_options_t options = {MU_MEMORY_KEEP, 0, 0};
    mu_session_result_t result;
    mu_model_adapter_t model = mu_fake_model(&f);
    mu_tool_adapter_t tools = mu_fake_tools(&f);
    unsigned char kernel[4096], bytes[1024];
    mu_record_t records[32];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 32, bytes, sizeof(bytes)};
    mu_host_journal_t probe = {NULL, 0, capture, NULL};
    mu_bytes_t task = {(const unsigned char *)"v", 1};
    calls = 0;
    c.host.kernel = (mu_config_t){8, 3, 128};
    c.host.cancel = (mu_cancel_t){mu_fake_cancelled, &f};
    c.host.authorize = deny ? NULL : mu_fake_authorize;
    c.host.journal = &probe;
    c.policy = mu_memory_policy(&options);
    c.model_requests = 2;
    execute_tool = tools.execute;
    tools.execute = effect;
    CHECK(mu_session_run(&c, &model, NULL, &tools, &storage, task, &result) == MU_OK);
    CHECK(result.has_main && f.model_stats.opened == (size_t)(fail_at != 1) && f.tool_stats.opened == f.model_stats.opened);
    CHECK(f.model_stats.closed == f.model_stats.opened && f.tool_stats.closed == f.tool_stats.opened);
    if (result.main.has_finish && result.main.finish == MU_COMPLETED && !deny && !f.tool_failure) {
        mu_bytes_t answer = records[result.main.context.count-1].data.decision.text;
        CHECK(answer.size == 1 && *answer.data == '8');
    }
    result.main.context = (mu_context_t){0};
    result.main.pending = (mu_context_t){0};
    return result;
}

static mu_session_result_t run(mu_store_t *s, size_t parent, size_t *id, int deny)
{
    CHECK(!mu_store_start(s, parent, "test \"goal\"\nnext", NULL, &actual, id));
    return run_started(deny);
}

typedef struct { int lines, unknown, effects, accepted, observed, denied, goal, checked, conflicts, missing, errors; } report_t;
static int collect(void *context, const char *line)
{
    report_t *r = context;
    mu_json_t json = {0};
    yyjson_val *root;
    CHECK(!strchr(line, '\n') && mu_json_read(&json, line, strlen(line), 4096));
    root = yyjson_doc_get_root(json.doc);
    CHECK(mu_json_tree(root));
    ++r->lines;
    if (yyjson_get_uint(yyjson_obj_get(root, "unresolved"))) ++r->unknown;
    if (yyjson_equals_str(yyjson_obj_get(root, "operation"), "effect")) ++r->effects;
    if (yyjson_equals_str(yyjson_obj_get(root, "operation"), "missing") ||
        yyjson_equals_str(yyjson_obj_get(root, "operation"), "checked") ||
        yyjson_equals_str(yyjson_obj_get(root, "operation"), "conflict")) {
        yyjson_val *reviewed = yyjson_obj_get(root, "reviewed");
        CHECK(yyjson_is_uint(reviewed) && yyjson_get_uint(reviewed) == 0);
        if (yyjson_equals_str(yyjson_obj_get(root, "operation"), "checked")) ++r->checked;
        else if (yyjson_equals_str(yyjson_obj_get(root, "operation"), "missing")) ++r->missing;
        else ++r->conflicts;
    }
    if (yyjson_equals_str(yyjson_obj_get(root, "goal"), "test \"goal\"\nnext")) ++r->goal;
    if (yyjson_equals_str(yyjson_obj_get(root, "kind"), "observation")) {
        ++r->observed;
        if (yyjson_get_uint(yyjson_obj_get(root, "published"))) ++r->accepted;
        if (yyjson_equals_str(yyjson_obj_get(root, "status"), "denied")) ++r->denied;
        if (yyjson_equals_str(yyjson_obj_get(root, "status"), "error")) ++r->errors;
    }
    mu_json_close(&json);
    return 0;
}

static int reject(void *context, const char *line) { (void)context; (void)line; return 1; }
static off_t effects(void)
{
    struct stat st;
    CHECK(!stat(counter, &st));
    return st.st_size;
}

static void test_access(void)
{
    mu_store_t *s, *other = NULL;
    char path[512], different[] = "/tmp/mu-other-XXXXXX";
    size_t id;
    mu_session_result_t result;
    report_t report = {0};
    CHECK(mu_store_open(directory, NULL, 0, &other) && !other && access(database, F_OK));
    {
        struct stat chosen;
        mu_workspace_id_t expected;
        CHECK(!stat(workspace, &chosen));
        expected = (mu_workspace_id_t){chosen.st_dev, chosen.st_ino};
        CHECK(mu_store_open_checked(directory, NULL, &expected, 0, &other) && !other);
        expected.device ^= 1u;
        CHECK(mu_store_open_checked(directory, workspace, &expected, 1, &other) && !other && access(database, F_OK));
        expected.device = chosen.st_dev;
        expected.inode ^= 1u;
        CHECK(mu_store_open_checked(directory, workspace, &expected, 1, &other) && !other && access(database, F_OK));
    }
    CHECK(mu_store_open(directory, directory, 1, &other) && access(database, F_OK));
    CHECK(!chmod(directory, 0755) && mu_store_open(directory, workspace, 1, &other) && !chmod(directory, 0700));
    CHECK(!symlink("missing", database) && mu_store_open(directory, workspace, 1, &other) && !unlink(database));
    s = open_store(0);
    CHECK(mu_store_open(directory, workspace, 1, &other) && !other);
    mu_fake_init(&f, 7);
    result = run(s, 0, &id, 0);
    CHECK(result.main.error == MU_HOST_NO_ERROR && result.main.finish == MU_COMPLETED && id == 1 && calls == 10);
    CHECK(!mu_store_finish(s, &result) && mu_store_finish(s, &result));
    CHECK(!mu_store_close(s));
    {
        struct stat chosen;
        mu_workspace_id_t expected;
        CHECK(!stat(workspace, &chosen));
        expected = (mu_workspace_id_t){chosen.st_dev, chosen.st_ino};
        CHECK(!mu_store_open_checked(directory, workspace, &expected, 0, &other));
        CHECK(!mu_store_close(other));
        other = NULL;
    }
    CHECK(mu_store_open(directory, "/tmp", 0, &other));
    CHECK(mkdtemp(different) && mu_store_open(directory, different, 0, &other) && !rmdir(different));
    CHECK(snprintf(path, sizeof(path), "%s/link", directory) > 0);
    CHECK(!link(database, path) && mu_store_open(directory, NULL, 0, &other) && !unlink(path));
    CHECK(!chmod(database, 0644) && mu_store_open(directory, NULL, 0, &other) && !chmod(database, 0600));
    CHECK(snprintf(path, sizeof(path), "%s-journal", database) > 0);
    CHECK(!symlink(counter, path) && mu_store_open(directory, NULL, 0, &other) && !unlink(path));
    s = open_store(1);
    CHECK(!mu_store_visit(s, MU_STORE_INSPECT, 0, 0, collect, &report));
    CHECK(report.lines == 4 && !report.goal && !report.observed && !report.unknown && report.effects == 1);
    report = (report_t){0};
    CHECK(!mu_store_visit(s, MU_STORE_EXPORT, 0, 0, collect, &report));
    CHECK(report.lines == 9 && report.accepted == 1 && report.goal == 1);
    CHECK(mu_store_visit(s, MU_STORE_EXPORT, 0, 0, reject, NULL));
    CHECK(!mu_store_visit(s, MU_STORE_ARTIFACT, id, 3, collect, &report) && report.accepted == 2);
    CHECK(mu_store_visit(s, MU_STORE_ARTIFACT, id, 2, collect, &report));
    CHECK(mu_store_visit(s, MU_STORE_HANDOFF, id, 0, collect, &report));
    CHECK(mu_store_review(s, id, 2) && mu_store_delete(s, id+1));
    CHECK(!mu_store_close(s));
    s = open_store(0);
    CHECK(!mu_store_visit(s, MU_STORE_HANDOFF, id, 0, collect, &report));
    CHECK(report.goal == 2 && report.accepted == 3);
    CHECK(mu_store_start(s, 0, "bad", NULL, &actual, &id) && !mu_store_close(s));
    s = open_store(1);
    CHECK(!mu_store_delete(s, id));
    report = (report_t){0};
    CHECK(!mu_store_visit(s, MU_STORE_EXPORT, 0, 0, collect, &report) && report.lines == 0);
    close_fault = 1; CHECK(mu_store_close(s)); close_fault = 0;
}

/* A writer without the prior task state would silently publish a new run
 * against the old allowance and file evidence. Reject it before dispatch. */
static void test_task_receipt(void)
{
    mu_receipt_t r = {0};
    mu_store_t *s = open_store(0);
    size_t id, next = 0;
    mu_session_result_t result;
    CHECK(!mu_store_fund(s, 0, 3, &r));
    mu_fake_init(&f, 7);
    result = run(s, 0, &id, 0);
    CHECK(!mu_store_finish(s, &result) && !mu_store_close(s));
    CHECK(r.known && r.budget.charged == 2 && mu_budget_left(r.budget) == 1);

    s = open_store(0);
    CHECK(mu_store_start(s, id, "no receipt", NULL, &actual, &next) && !next);
    CHECK(!mu_store_close(s));
    r = (mu_receipt_t){0};
    s = open_store(0);
    CHECK(mu_store_fund(s, 0, 3, &r) && !mu_store_close(s));
    s = open_store(0);
    CHECK(!mu_store_fund(s, id, 1, &r));
    r.budget.charged = 0;
    CHECK(mu_store_start(s, id, "reset counters", NULL, &actual, &next) && !next);
    CHECK(!mu_store_close(s));

    s = open_store(0);
    CHECK(!mu_store_fund(s, id, 1, &r) && r.budget.granted == 4 && r.budget.charged == 2);
    mu_fake_init(&f, 7);
    result = run(s, id, &next, 0);
    CHECK(!mu_store_finish(s, &result) && !mu_store_close(s));
    CHECK(r.budget.charged == 4 && !mu_budget_left(r.budget));
    s = open_store(1);
    CHECK(!mu_store_delete(s, next) && !mu_store_close(s));
}

static void test_crashes(void)
{
    /* Stop after durable attempt, after effect, after observation, after kernel
     * acceptance but before durable publication, and after publication. */
    const int points[] = {5, 10, 6, 11, 7};
    size_t i, id = 1;
    for (i = 0; i < sizeof(points)/sizeof(points[0]); ++i) {
        mu_store_t *s;
        int status;
        report_t report = {0};
        mu_store_pending_t pending;
        off_t before = effects();
        pid_t pid = fork();
        CHECK(pid >= 0);
        if (!pid) {
            stop_at = points[i]; mu_fake_init(&f, 7);
            s = open_store(0); (void)run(s, 0, &id, 0); _exit(2);
        }
        CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 70);
        ++id;
        s = open_store(0);
        CHECK(!mu_store_visit(s, MU_STORE_HANDOFF, id, 0, collect, &report));
        CHECK(report.effects == 1 && report.observed == (i >= 2) && report.accepted == (i == 4));
        CHECK(report.unknown == (i != 4) && effects() == before + (i != 0));
        CHECK(!mu_store_pending(s, &pending));
        CHECK(pending.run == (i == 4 ? 0 : id) && !pending.published && !pending.blocked_request);
        CHECK(pending.observed == (i == 2 || i == 3));
        if (report.unknown) {
            mu_session_result_t result;
            mu_record_t records[2];
            unsigned char bytes[1024];
            size_t previous = id;
            mu_fake_init(&f, 7);
            result = run(s, previous, &id, 0);
            CHECK(result.main.error == MU_HOST_JOURNAL && !f.tool_stats.executed && f.model_stats.prepared == 1);
            CHECK(actual.read(actual.context, 1, 2, records, bytes, sizeof(bytes)));
            CHECK(mu_store_finish(s, &result));
            CHECK(!actual.read(actual.context, 1, 2, records, bytes, sizeof(bytes)));
            CHECK(records[0].kind == MU_RECORD_DECISION && records[1].kind == MU_RECORD_ACTION);
            CHECK(actual.read(actual.context, 3, 1, records, bytes, sizeof(bytes)));
            CHECK(!mu_store_pending(s, &pending) && pending.run == previous && pending.request == 2);
            CHECK(pending.blocked_request == 2 && pending.observed == (i >= 2) && !mu_store_close(s));
            s = open_store(1);
            CHECK(mu_store_review(s, id, 2) && mu_store_review(s, previous, 1));
            CHECK(!mu_store_review(s, previous, 2) && mu_store_review(s, previous, 2));
            CHECK(effects() == before + (i != 0));
        } else { CHECK(!mu_store_close(s)); s = open_store(1); }
        CHECK(!mu_store_delete(s, id) && !mu_store_close(s));
    }
}

static int trusted_reader(mu_bytes_t name)
{
    return (name.size == 4 && !memcmp(name.data, "read", 4)) ||
           (name.size == 4 && !memcmp(name.data, "find", 4));
}

static int start_action(size_t id, const char *name)
{
    mu_request_t r = {0};
    mu_journal_entry_t e = {0};
    r.id = id; r.kind = MU_ACTION_REQUEST;
    r.data.action.model_request_id = 1;
    r.data.action.action.id = id - 1;
    r.data.action.action.name = (mu_bytes_t){(const unsigned char *)name, strlen(name)};
    e.request = &r; e.first = id; e.phase = MU_JOURNAL_ATTEMPT;
    e.max_records = 1; e.max_bytes = 1024;
    return actual.write(actual.context, &e);
}

/* A failed read cannot create an effect, or clear an earlier unknown one.
 * A copied name and a tool classifier must give the same durable receipt. */
static void test_failed_read(int classified, int pending)
{
    mu_store_t *s = open_store(0);
    mu_receipt_t receipt = {0}, saved = {0};
    mu_store_pending_t effect;
    mu_session_result_t stopped = {.has_main=1};
    size_t id, request = pending ? 3u : 2u;
    mu_record_t row = {.kind=MU_RECORD_OBSERVATION, .request_id=request};
    mu_journal_entry_t e = {.phase=MU_JOURNAL_OBSERVED, .first=request, .records={&row,1}};
    row.data.observation.model_request_id = 1;
    row.data.observation.action_id = request - 1;
    row.data.observation.status = MU_ACTION_ERROR;
    row.data.observation.output = (mu_bytes_t){(const unsigned char *)"missing",7};
    CHECK(!mu_store_fund(s, 0, 1, &receipt));
    if (classified) CHECK(!mu_store_start_classified(s, 0, "inspect", trusted_reader, &actual, &id));
    else CHECK(!mu_store_start(s, 0, "inspect", "read", &actual, &id));
    if (pending) CHECK(!start_action(2, "edit"));
    CHECK(!start_action(request, "read") && !actual.write(actual.context, &e));
    e.phase = MU_JOURNAL_PUBLISHED;
    CHECK(!actual.write(actual.context, &e));
    CHECK(!mu_store_finish(s, &stopped) && !mu_store_close(s));
    s = open_store(0);
    CHECK(!mu_store_receipt(s, &saved) && !mu_store_pending(s, &effect));
    CHECK(effect.run == (pending ? id : 0) && effect.request == (pending ? 2u : 0u));
    CHECK(receipt.uncertain == pending && saved.uncertain == pending);
    CHECK(!mu_store_close(s));
    s = open_store(1);
    if (pending) CHECK(!mu_store_review(s, id, 2));
    CHECK(!mu_store_delete(s, id) && !mu_store_close(s));
}

static mu_receipt_effect_t classify_tool(mu_bytes_t name)
{
    if (name.size == 6 && !memcmp(name.data, "effect", 6)) return MU_RECEIPT_CHECK;
    if (name.size == 6 && !memcmp(name.data, "editor", 6)) return MU_RECEIPT_EDIT;
    if (name.size == 6 && !memcmp(name.data, "shells", 6)) return MU_RECEIPT_PROCESS;
    return MU_RECEIPT_EFFECT;
}

/* An explicit continuation spends the original allowance. Old journal
 * copies must not read or mutate the new Run even when request IDs repeat. */
static void test_disposable_continuation(void)
{
    enum { NEXT, REPEAT, EXHAUSTED, LIVE, HELD, UNCERTAIN, COMPLETED, ORDINARY, GRANT, NO_RECORD,
           HOST_ERROR, SESSION_ERROR, ROLLBACK };
    struct stat st;
    int i;
    CHECK(!stat(workspace, &st));
    for (i = NEXT; i <= ROLLBACK; ++i) {
        char dir[] = "/tmp/mu-continue-XXXXXX", file[128];
        mu_workspace_id_t id = {(uintmax_t)st.st_dev, st.st_ino};
        mu_store_t *s = NULL;
        mu_receipt_t receipt = {.native=1}, saved = {0};
        mu_session_result_t result;
        mu_host_journal_t parent;
        size_t first, second = 0, third = 0;
        report_t report = {0};
        sqlite3_vfs vfs;
        CHECK(mkdtemp(dir) && snprintf(file, sizeof(file), "%s/memory.sqlite3", dir) > 0);
        if (i == ROLLBACK) install_faults(&vfs);
        if (i == ORDINARY) CHECK(!mu_store_open(dir, workspace, 1, &s));
        else CHECK(!mu_store_create_disposable(dir, workspace, &id, &s));
        CHECK(!mu_store_fund(s, 0, i == EXHAUSTED ? 1u : 4u, &receipt));
        CHECK(!mu_store_start_task(s, 0, "first", trusted_reader, classify_tool, &actual, &first));
        CHECK(mu_store_continue_disposable(s, first, "second", &actual, &second));
        mu_fake_init(&f, 7);
        f.model_failure = i != COMPLETED && i != NO_RECORD;
        result = run_started(0);
        CHECK(result.main.has_finish && result.main.finish == (f.model_failure ? MU_MODEL_FAILURE : MU_COMPLETED));
        if (i == NO_RECORD) result.main.finish = MU_MODEL_FAILURE;
        if (i == HOST_ERROR) result.main.error = MU_HOST_CLEANUP;
        if (i == SESSION_ERROR) result.error = MU_SESSION_BUDGET;
        receipt.live = i == LIVE;
        receipt.uncertain = i == UNCERTAIN;
        receipt.budget.held = i == HELD;
        CHECK(!mu_store_finish(s, &result));
        CHECK(!mu_store_visit(s, MU_STORE_HANDOFF, first, 0, collect, &report) && report.lines >= 3);
        CHECK(mu_store_start(s, first, "second", NULL, &actual, &second));
        CHECK(mu_store_continue_disposable(s, first+1, "second", &actual, &second));
        parent = actual;
        if (i == GRANT) ++receipt.budget.granted;
        if (i == ROLLBACK) { hits = 0; inject = 3; }
        if (i != NEXT && i != REPEAT) {
            CHECK(mu_store_continue_disposable(s, first, "second", &actual, &second) && !second);
        } else {
            mu_record_t row = {.kind=MU_RECORD_USER};
            mu_journal_entry_t e = {.phase=MU_JOURNAL_PUBLISHED, .records={&row,1}};
            unsigned char bytes[128];
            receipt.edit_attempt = receipt.conflict_request = receipt.confined_request = 2;
            CHECK(!mu_store_continue_disposable(s, first, "second", &actual, &second) && second != first);
            CHECK(receipt.budget.granted == 4 && receipt.budget.charged == 1);
            CHECK(!receipt.edit_attempt && !mu_receipt_claims(&receipt));
            CHECK(parent.write(parent.context, &e));
            mu_fake_init(&f, 7);
            f.model_failure = i == REPEAT;
            result = run_started(0);
            CHECK(result.main.has_finish && result.main.finish == (i == NEXT ? MU_COMPLETED : MU_MODEL_FAILURE));
            CHECK(!mu_store_finish(s, &result));
            CHECK(parent.read(parent.context, 1, 1, &row, bytes, sizeof(bytes)));
            CHECK(!actual.read(actual.context, 1, 1, &row, bytes, sizeof(bytes)));
            CHECK(row.kind == MU_RECORD_DECISION && row.request_id == 1);
            CHECK(!mu_store_receipt(s, &saved) && saved.budget.granted == 4 &&
                  saved.budget.charged == (i == NEXT ? 3u : 2u));
            CHECK(mu_store_continue_disposable(s, second, "third", &actual, &third) && !third);
            CHECK(!mu_store_visit(s, MU_STORE_HANDOFF, second, 0, collect, &report));
        }
        CHECK(!mu_store_close(s));
        if (i == ROLLBACK) CHECK(hits == 1 && sqlite3_vfs_unregister(&vfs) == SQLITE_OK);
        if (i != ORDINARY) CHECK(mu_store_open(dir, workspace, 0, &s));
        CHECK(!unlink(file) && !rmdir(dir));
    }
}

static void check_handoff(const char *dir, size_t parent, mu_receipt_effect_t tool, int absent)
{
    mu_store_t *s = NULL;
    mu_receipt_t receipt = {.checked_request=2, .conflict_request=2, .missing_request=2};
    mu_store_pending_t pending;
    mu_session_result_t result;
    report_t report = {0};
    size_t child;
    CHECK(!mu_store_open(dir, workspace, 0, &s));
    CHECK(!mu_store_visit(s, MU_STORE_HANDOFF, parent, 0, collect, &report));
    CHECK(report.checked == (tool == MU_RECEIPT_CHECK) && report.conflicts == (tool == MU_RECEIPT_EDIT && !absent) &&
          report.missing == absent && report.errors == 1 && report.accepted == 1 && !report.unknown);
    CHECK(!mu_store_pending(s, &pending) && !pending.run);
    CHECK(!mu_store_fund(s, parent, 2, &receipt));
    CHECK(!receipt.uncertain && !receipt.checked_request && !receipt.conflict_request && !receipt.missing_request);

    /* A new run can reuse request numbers but cannot reuse a check. Even
     * with an explicit new grant an ordinary failure must stay unresolved. */
    receipt.checked_request = receipt.conflict_request = receipt.missing_request = 2;
    CHECK(!mu_store_start_task(s, parent, "handoff", NULL, classify_tool, &actual, &child));
    CHECK(!receipt.checked_request && !receipt.conflict_request && !receipt.missing_request);
    mu_fake_init(&f, 7);
    f.tool_failure = 1;
    result = run_started(0);
    CHECK(result.main.error == MU_HOST_NO_ERROR && f.tool_stats.executed == 1);
    CHECK(!mu_store_finish(s, &result) && !mu_store_pending(s, &pending));
    CHECK(receipt.uncertain && pending.run == child && pending.request == 2 && pending.published);
    CHECK(!mu_store_close(s) && !mu_store_open(dir, NULL, 0, &s));
    CHECK(mu_store_review(s, parent, 2) && !mu_store_review(s, child, 2));
    CHECK(!mu_store_delete(s, child) && !mu_store_close(s));
}

/* Only exercise the Store's side of the evidence contract. The executor
 * must independently establish the failure category before supplying a request ID. */
static void test_failure_receipt(mu_receipt_effect_t tool, int isolated, int absent)
{
    int classified = tool != MU_RECEIPT_EFFECT, edit = tool == MU_RECEIPT_EDIT, process = tool == MU_RECEIPT_PROCESS;
    enum { NO_PROPOSAL, STALE, MISSING, REQUEST, PAYLOAD, PROPOSAL, STREAM, POSITION, WRONG_OWNER,
           LATE, SWAP, SUCCESS, INTERRUPTED, ROLLBACK, VERIFIED, NO_GRANT, WRONG_TOOL, BOTH, MULTIPLE, CROSS_CLAIM, CASES };
    struct stat st;
    mu_workspace_id_t id;
    sqlite3_vfs vfs;
    int i;
    CHECK(!stat(workspace, &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    for (i = 0; i < (classified ? CASES : NO_GRANT); ++i) {
        char dir[] = "/tmp/mu-disposable-XXXXXX", file[128];
        mu_store_t *s = NULL;
        mu_receipt_t receipt = {0};
        int classified_run = classified && i != WRONG_OWNER && i != NO_GRANT;
        size_t *claim = process ? (classified_run ? &receipt.confined_request : &receipt.checked_request) :
                        edit ? (absent ? &receipt.missing_request : &receipt.conflict_request) :
                        classified ? &receipt.checked_request : &receipt.confined_request;
        receipt.native = i != WRONG_OWNER && (isolated || process || !classified);
        mu_store_pending_t pending;
        mu_request_t req = {.kind=MU_MODEL_REQUEST, .id=1};
        mu_journal_entry_t e = {.phase=MU_JOURNAL_ATTEMPT, .request=&req, .first=1, .max_records=2, .max_bytes=128};
        mu_record_t batch[2] = {{.kind=MU_RECORD_DECISION, .request_id=1}, {.kind=MU_RECORD_ACTION, .request_id=1}};
        mu_record_t row = {.kind=MU_RECORD_OBSERVATION, .request_id=2};
        size_t run_id;
        CHECK(mkdtemp(dir) && snprintf(file, sizeof(file), "%s/memory.sqlite3", dir) > 0);
        if (i == ROLLBACK) install_faults(&vfs);
        if (!isolated && classified != (i == WRONG_OWNER)) {
            CHECK(!mu_store_open(dir, workspace, 1, &s) && !mu_store_close(s));
            CHECK(mu_store_create_disposable(dir, workspace, &id, &s));
            CHECK(!mu_store_open(dir, workspace, 0, &s));
        } else CHECK(!mu_store_create_disposable(dir, workspace, &id, &s));
        if (classified && i == NO_GRANT)
            CHECK(mu_store_start_task(s, 0, "unfunded", NULL, classify_tool, &actual, &run_id));
        CHECK(!mu_store_fund(s, 0, 1, &receipt));
        if (classified && i == WRONG_OWNER)
            CHECK(mu_store_start_task(s, 0, "disposable", NULL, classify_tool, &actual, &run_id));
        if (classified_run)
            CHECK(!mu_store_start_task(s, 0, "mismatch", NULL, classify_tool, &actual, &run_id));
        else CHECK(!mu_store_start(s, 0, "mismatch", NULL, &actual, &run_id));
        if (i == NO_GRANT)
            CHECK(mu_store_start_task(s, 0, "late grant", NULL, classify_tool, &actual, &run_id));
        if (i == NO_PROPOSAL) {
            CHECK(start_action(2, "effect") && !receipt.uncertain && !mu_store_close(s));
            CHECK(!mu_store_open(dir, NULL, 0, &s) && !mu_store_pending(s, &pending) && !pending.run);
            CHECK(!mu_store_close(s) && !unlink(file) && !rmdir(dir));
            continue;
        }
        CHECK(!actual.write(actual.context, &e));
        batch[0].data.decision.kind = MU_DECISION_ACTIONS;
        batch[1].data.action = (mu_action_t){1, {(const unsigned char *)(i == WRONG_TOOL ? "change" : edit ? "editor" : process ? "shells" : "effect"),6}, {NULL,0}};
        e = (mu_journal_entry_t){.phase=MU_JOURNAL_OBSERVED, .first=1, .records={batch,2}};
        CHECK(!actual.write(actual.context, &e));
        e.phase = MU_JOURNAL_PUBLISHED;
        CHECK(!actual.write(actual.context, &e));
        req = (mu_request_t){.kind=MU_ACTION_REQUEST, .id=2};
        req.data.action.model_request_id = 1;
        req.data.action.action = batch[1].data.action;
        e = (mu_journal_entry_t){.phase=MU_JOURNAL_ATTEMPT, .request=&req, .first=3, .max_records=1, .max_bytes=128};
        *claim = 2;
        CHECK(!actual.write(actual.context, &e) && !*claim && receipt.uncertain);
        CHECK(receipt.edit_attempt == (edit && classified_run && i != WRONG_TOOL ? 2u : 0u));
        row.data.observation.model_request_id = 1;
        row.data.observation.action_id = 1;
        row.data.observation.status = i == SUCCESS ? MU_ACTION_OK : MU_ACTION_ERROR;
        row.data.observation.output = (mu_bytes_t){(const unsigned char *)"process_exit",12};
        e = (mu_journal_entry_t){.phase=MU_JOURNAL_OBSERVED, .first=3, .records={&row,1}};
        if (i != STALE && i != LATE) *claim = i == REQUEST ? 3 : 2;
        if (i == BOTH) {
            if (isolated && process) receipt.missing_request = 2;
            else receipt.confined_request = 2;
        }
        if (i == MULTIPLE) receipt.checked_request = receipt.conflict_request = 2;
        if (i == CROSS_CLAIM) {
            *claim = 0;
            if (isolated && edit) receipt.confined_request = 2;
            else if (edit) receipt.checked_request = 2;
            else receipt.conflict_request = 2;
        }
        if (i != MISSING) CHECK(!actual.write(actual.context, &e));
        CHECK(receipt.uncertain);
        if (i == LATE) *claim = 2;
        /* Even two otherwise valid edit proofs are not interchangeable
         * between observation and publication. */
        if (i == SWAP) {
            *claim = 0;
            if (edit && !absent) receipt.missing_request = 2;
            else receipt.conflict_request = 2;
        }
        e.phase = MU_JOURNAL_PUBLISHED;
        if (i == PAYLOAD) --row.data.observation.output.size;
        if (i == PROPOSAL) ++row.data.observation.action_id;
        if (i == STREAM) e.stream = 1;
        if (i == POSITION) e.first = 0;
        if (i == ROLLBACK) { hits = 0; inject = 3; }
        if (i != INTERRUPTED) CHECK((actual.write(actual.context, &e) != 0) == (i != STALE && i != VERIFIED));
        if (i == VERIFIED) {
            mu_session_result_t stopped = {.has_main=1};
            mu_record_t saved;
            unsigned char bytes[128];
            CHECK(!receipt.uncertain && !*claim && !mu_store_finish(s, &stopped));
            CHECK(!actual.read(actual.context, 3, 1, &saved, bytes, sizeof(bytes)));
            CHECK(saved.kind == MU_RECORD_OBSERVATION && saved.data.observation.status == MU_ACTION_ERROR &&
                  saved.data.observation.output.size == 12 && !memcmp(saved.data.observation.output.data, "process_exit", 12));
            CHECK(!mu_store_close(s));
            if (classified && !isolated) check_handoff(dir, run_id, tool, absent);
            else {
                CHECK(!mu_store_open(dir, NULL, 0, &s) && !mu_store_pending(s, &pending) && !pending.run);
                CHECK(!mu_store_close(s));
            }
            CHECK(!unlink(file) && !rmdir(dir));
            continue;
        }
        if (i != STALE && i != INTERRUPTED) {
            mu_session_result_t failed = {0};
            unsigned char bytes[128];
            CHECK(mu_store_finish(s, &failed));
            CHECK(actual.read(actual.context, 1, 2, batch, bytes, sizeof(bytes)));
        }
        CHECK(receipt.uncertain && !mu_store_close(s));
        if (i == ROLLBACK) CHECK(hits == 1 && sqlite3_vfs_unregister(&vfs) == SQLITE_OK);
        CHECK(!mu_store_open(dir, NULL, 0, &s) && !mu_store_pending(s, &pending));
        CHECK(pending.run == run_id && pending.request == 2);
        CHECK(pending.observed == (i != MISSING) && pending.published == (i == STALE));
        CHECK(!mu_store_review(s, run_id, 2) && !mu_store_delete(s, run_id) && !mu_store_close(s));
        CHECK(!unlink(file) && !rmdir(dir));
    }
}

static void test_readers(void)
{
    mu_store_t *s = open_store(0);
    mu_store_pending_t pending = {0};
    mu_session_result_t failed = {0};
    report_t report = {0};
    char legacy[] = "read";
    size_t id, child;
    CHECK(!mu_store_start(s, 0, "old owner", legacy, &actual, &id));
    legacy[0] = 'x';
    CHECK(!start_action(2, "edit") && !start_action(3, "read"));
    CHECK(!mu_store_close(s));
    s = open_store(0);
    CHECK(!mu_store_start_classified(s, id, "inspect", trusted_reader, &actual, &child));
    CHECK(mu_store_pending(s, &pending));
    CHECK(!start_action(2, "find") && !start_action(3, "read"));
    CHECK(start_action(4, "find_more") && mu_store_finish(s, &failed));
    CHECK(!mu_store_pending(s, &pending) && pending.run == id && pending.request == 2);
    CHECK(!pending.observed && !pending.published && pending.blocked_request == 4);
    CHECK(start_action(5, "find") && !mu_store_close(s));
    s = open_store(1);
    CHECK(!mu_store_visit(s, MU_STORE_INSPECT, 0, 0, collect, &report));
    CHECK(report.unknown == 1 && report.effects == 1);
    CHECK(mu_store_review(s, child, 2) && mu_store_review(s, id, 3));
    CHECK(!mu_store_review(s, id, 2));
    CHECK(!mu_store_pending(s, &pending) && !pending.run && !pending.request && !pending.blocked_request);
    CHECK(!mu_store_delete(s, child) && !mu_store_close(s));
}

static void test_failures(void)
{
    int i;
    size_t id;
    for (i = 1; i <= 14; ++i) {
        mu_store_t *s = open_store(0);
        mu_session_result_t result;
        report_t report = {0};
        mu_fake_init(&f, 7);
        fail_at = i <= 10 ? i : 0;
        f.cancel_execute = i == 11;
        f.tool_failure = i == 12;
        cancel_at = i == 14 ? 5 : 0;
        result = run(s, 0, &id, i == 13);
        if (i <= 10) {
            CHECK(result.main.error == MU_HOST_JOURNAL && calls == i);
            CHECK(f.tool_stats.executed == (size_t)(i > 5));
            CHECK(f.model_stats.prepared == (size_t)((i > 2) + (i > 8)));
        } else if (i == 11 || i == 14) {
            CHECK(result.main.has_finish && result.main.finish == MU_CANCELLED && f.tool_stats.executed == (size_t)(i == 11));
        }
        CHECK(!mu_store_finish(s, &result) && !mu_store_close(s));
        s = open_store(1);
        CHECK(!mu_store_visit(s, MU_STORE_EXPORT, 0, 0, collect, &report));
        CHECK(report.unknown == (i == 6 || i == 7 || i == 11 || i == 12 || i == 14));
        if (i == 13) CHECK(report.denied == 1 && !report.effects);
        if (i == 11) CHECK(report.observed == 1 && report.accepted == 0);
        CHECK(!mu_store_delete(s, id) && !mu_store_close(s));
    }
}

static void test_quota(void)
{
    /* Repeated real USER publications overfill a 16 MiB database. Quota is
     * not a retry limit: every run has a fresh identity and caller allowance. */
    const size_t length = 262144;
    unsigned char *data = malloc(length), *pool = malloc(length+256);
    unsigned char kernel[4096];
    mu_record_t records[8];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 8, pool, length+256};
    mu_host_config_t c = {.kernel = {1, 3, 128}, .journal = &actual};
    mu_model_adapter_t model = mu_fake_model(&f);
    mu_tool_adapter_t tools = mu_fake_tools(&f);
    mu_store_t *s;
    struct stat st;
    size_t i, id = 0;
    CHECK(data && pool);
    memset(data, 'a', length);
    for (i = 0; i < 65; ++i) {
        mu_session_result_t result = {0};
        s = open_store(0);
        mu_fake_init(&f, 7); f.direct = 1;
        CHECK(!mu_store_start(s, id, "quota", NULL, &actual, &id));
        CHECK(mu_host_run(&c, &model, &tools, &storage, (mu_bytes_t){data, length}, &result.main) == MU_OK);
        result.has_main = 1;
        if (result.main.error == MU_HOST_JOURNAL) {
            CHECK(!f.model_stats.prepared && !f.tool_stats.executed);
            CHECK(mu_store_finish(s, &result) && !mu_store_close(s));
            break;
        }
        CHECK(result.main.has_finish && result.main.finish == MU_COMPLETED && !mu_store_finish(s, &result));
        CHECK(!mu_store_close(s));
    }
    CHECK(i > 50 && i < 65 && !stat(database, &st) && st.st_size <= 16777216);
    s = open_store(1);
    CHECK(!mu_store_delete(s, id) && !mu_store_close(s));
    free(data); free(pool);
}

static void knowledge_disk_failures(void)
{
    char dir[] = "/tmp/mu-notes-fault-XXXXXX", path[256];
    mu_store_t *s;
    mu_session_result_t result;
    mu_knowledge_note_t note = {"value", "v", 0, NULL, 1, 3};
    report_t report = {0};
    size_t id;
    CHECK(mkdtemp(dir) && !mu_store_open(dir, workspace, 1, &s));
    hits = 0; inject = 1;
    CHECK(mu_knowledge_enable(s) == MU_KNOWLEDGE_ERROR && hits == 1 && !mu_store_close(s));
    CHECK(!mu_store_open(dir, workspace, 0, &s) && mu_knowledge_enable(s) == MU_KNOWLEDGE_OK);
    mu_fake_init(&f, 7);
    result = run(s, 0, &id, 0);
    CHECK(id == 1 && !mu_store_finish(s, &result) && !mu_store_close(s));
    CHECK(!mu_store_open(dir, workspace, 0, &s));
    inject = 2;
    CHECK(mu_knowledge_save(s, 0, 100, &note) == MU_KNOWLEDGE_ERROR && hits == 2 && !mu_store_close(s));
    CHECK(!mu_store_open(dir, workspace, 0, &s));
    CHECK(mu_knowledge_save(s, 0, 100, &note) == MU_KNOWLEDGE_OK && !mu_store_close(s));
    /* Losing the sync of the shared deletion transaction must leave both
     * the note and its source visible together, not an orphaned reference. */
    CHECK(!mu_store_open(dir, NULL, 0, &s));
    inject = 3;
    CHECK(mu_store_delete(s, id) && hits == 3 && !mu_store_close(s));
    CHECK(!mu_store_open(dir, workspace, 0, &s));
    CHECK(!mu_store_visit(s, MU_STORE_ARTIFACT, id, 3, collect, &report) && report.accepted == 1);
    CHECK(mu_knowledge_forget(s, 1, "value") == MU_KNOWLEDGE_OK && !mu_store_close(s));
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
    CHECK(!unlink(path) && !rmdir(dir));
}

static void test_disk_failures(void)
{
    sqlite3_vfs vfs;
    size_t id;
    install_faults(&vfs);
    cancel_at = 0;
    for (arm = 5; arm <= 7; ++arm) for (fault = 1; fault <= 3; ++fault) {
        report_t report = {0};
        mu_store_pending_t pending;
        mu_store_t *s = open_store(0);
        mu_session_result_t result;
        off_t before = effects();
        hits = 0;
        mu_fake_init(&f, 7);
        result = run(s, 0, &id, 0);
        CHECK(hits == 1 && result.main.error == MU_HOST_JOURNAL && f.model_stats.prepared == 1);
        CHECK(mu_store_finish(s, &result) && mu_store_pending(s, &pending) && !mu_store_close(s));
        s = open_store(1);
        CHECK(!mu_store_pending(s, &pending) && pending.run == (arm == 5 ? 0 : id));
        CHECK(pending.request == (arm == 5 ? 0u : 2u) && pending.observed == (arm == 7));
        CHECK(!mu_store_visit(s, MU_STORE_EXPORT, 0, 0, collect, &report));
        CHECK(effects() == before+(arm != 5) && report.unknown == (arm != 5));
        CHECK(report.observed == (arm == 7) && !report.accepted);
        CHECK(!mu_store_delete(s, id) && !mu_store_close(s));
    }
    arm = 0;
    knowledge_disk_failures();
    CHECK(sqlite3_vfs_unregister(&vfs) == SQLITE_OK);
}

int main(void)
{
    mu_store_t *s = NULL;
    sqlite3 *db = NULL;
    int fd;
    CHECK(mkdtemp(directory) && mkdtemp(workspace));
    CHECK(snprintf(database, sizeof(database), "%s/memory.sqlite3", directory) > 0);
    CHECK(snprintf(counter, sizeof(counter), "%s/counter", workspace) > 0);
    test_access(); test_crashes(); test_failures(); test_readers(); test_disk_failures(); test_quota();
    test_task_receipt();
    test_disposable_continuation();
    test_failed_read(1, 0); test_failed_read(1, 1);
    test_failed_read(0, 0); test_failed_read(0, 1);
    test_failure_receipt(MU_RECEIPT_EFFECT, 0, 0);
    test_failure_receipt(MU_RECEIPT_CHECK, 0, 0);
    test_failure_receipt(MU_RECEIPT_EDIT, 0, 0);
    test_failure_receipt(MU_RECEIPT_EDIT, 0, 1);
    test_failure_receipt(MU_RECEIPT_PROCESS, 1, 0);
    test_failure_receipt(MU_RECEIPT_EDIT, 1, 0);
    test_failure_receipt(MU_RECEIPT_EDIT, 1, 1);
    CHECK(sqlite3_open(database, &db) == SQLITE_OK);
    CHECK(sqlite3_exec(db, "PRAGMA user_version=2", NULL, NULL, NULL) == SQLITE_OK && sqlite3_close(db) == SQLITE_OK);
    CHECK(mu_store_open(directory, NULL, 0, &s));
    fd = open(database, O_TRUNC | O_WRONLY);
    CHECK(fd >= 0 && write(fd, "corrupt", 7) == 7 && !close(fd));
    CHECK(mu_store_open(directory, workspace, 1, &s));
    CHECK(!unlink(counter) && !unlink(database) && !rmdir(workspace) && !rmdir(directory));
    puts("store: durable phases, interrupted effects, denial, cancellation, version and scope");
    return 0;
}
