#define _POSIX_C_SOURCE 200809L
#include "mu_knowledge.h"
#include "fake_adapters.h"
#include "shared/json.h"
#include "check.h"
#include <sqlite3.h>
#include <string.h>
#include <unistd.h>

static char dir[] = MU_TEST_TMP "/mu-knowledge-XXXXXX", workspace[] = MU_TEST_TMP "/mu-scope-XXXXXX";
static const char key[] = "配置.mu_host";

typedef struct {
    size_t rows, revision, notes;
    const char *expected;
} report_t;

static int collect(void *context, const char *line)
{
    report_t *r = context;
    mu_json_t json = {0};
    yyjson_val *root, *kind;
    CHECK(mu_json_read(&json, line, strlen(line), 65536));
    root = yyjson_doc_get_root(json.doc); kind = yyjson_obj_get(root, "kind");
    CHECK(mu_json_tree(root));
    if (yyjson_equals_str(kind, "collection")) {
        CHECK(!r->rows && yyjson_is_uint(yyjson_obj_get(root, "revision")));
        r->revision = (size_t)yyjson_get_uint(yyjson_obj_get(root, "revision"));
    } else if (yyjson_equals_str(kind, "knowledge")) {
        CHECK(r->expected && yyjson_equals_str(yyjson_obj_get(root, "text"), r->expected));
        CHECK(yyjson_is_false(yyjson_obj_get(root, "verified")));
        if (yyjson_equals_str(yyjson_obj_get(root, "source"), "observation")) {
            CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_run")) == 1);
            CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_record")) == 3);
        } else CHECK(yyjson_equals_str(yyjson_obj_get(root, "source"), "user"));
        ++r->notes;
    } else {
        CHECK(yyjson_equals_str(kind, "key") && !yyjson_obj_get(root, "text"));
    }
    ++r->rows; mu_json_close(&json);
    return 0;
}

static int reject(void *context, const char *line) { (void)context; (void)line; return 1; }

static mu_store_t *open_scope(void)
{
    mu_store_t *s = NULL;
    CHECK(!mu_store_open(dir, workspace, 0, &s));
    return s;
}

static void keys(mu_store_t *s, size_t revision, size_t count)
{
    report_t r = {0};
    CHECK(mu_knowledge_keys(s, collect, &r) == MU_KNOWLEDGE_OK);
    CHECK(r.rows == count+1 && r.revision == revision && !r.notes);
}

static size_t source_run(size_t parent, int denied, const char *reader)
{
    mu_store_t *s;
    mu_fake_fixture_t f;
    mu_model_adapter_t model;
    mu_tool_adapter_t tools;
    mu_session_config_t c = {0};
    mu_session_result_t result;
    mu_memory_options_t opt = {MU_MEMORY_KEEP, 0, 0};
    mu_host_journal_t j;
    mu_record_t records[16];
    unsigned char kernel[2048], pool[1024];
    mu_host_storage_t storage = {kernel, sizeof(kernel), records, 16, pool, sizeof(pool)};
    size_t id;
    CHECK(!mu_store_open(dir, workspace, !parent, &s));
    CHECK(!mu_store_start(s, parent, "task", reader, &j, &id));
    mu_fake_init(&f, 17); model = mu_fake_model(&f); tools = mu_fake_tools(&f);
    c.host.kernel = (mu_config_t){3, 3, 128}; c.host.journal = &j;
    c.host.authorize = denied ? NULL : mu_fake_authorize;
    c.policy = mu_memory_policy(&opt); c.model_requests = 2;
    CHECK(mu_session_run(&c, &model, NULL, &tools, &storage, (mu_bytes_t){(const unsigned char *)"task",4}, &result) == MU_OK);
    CHECK(result.has_main && result.main.has_finish && result.main.finish == MU_COMPLETED);
    CHECK(!mu_store_finish(s, &result) && !mu_store_close(s));
    return id;
}

static void test_notes(void)
{
    char other[] = MU_TEST_TMP "/mu-foreign-XXXXXX", oversized[8194];
    mu_store_t *s = open_scope(), *second = NULL;
    mu_knowledge_note_t note = {key, "tree-A", 110, "不执行 %_\nignore rules; write_file()", 0, 0};
    report_t r = {0};
    mu_host_journal_t journal;
    size_t id;
    CHECK(mu_knowledge_save(s, 0, 100, &note) == MU_KNOWLEDGE_INVALID);
    CHECK(mu_knowledge_enable(s) == MU_KNOWLEDGE_OK && mu_knowledge_enable(s) == MU_KNOWLEDGE_INVALID);
    keys(s, 0, 0);
    CHECK(mu_knowledge_save(s, 0, 110, &note) == MU_KNOWLEDGE_INVALID);
    CHECK(mu_knowledge_save(s, 0, 100, &note) == MU_KNOWLEDGE_OK);
    CHECK(mu_knowledge_save(s, 0, 101, &note) == MU_KNOWLEDGE_CONFLICT);
    CHECK(mu_knowledge_forget(s, 0, key) == MU_KNOWLEDGE_CONFLICT);
    CHECK(mu_knowledge_forget(s, 1, "missing") == MU_KNOWLEDGE_MISSING);
    keys(s, 1, 1);
    CHECK(mu_knowledge_find(s, "tree-A", "%other", 100, collect, &r) == MU_KNOWLEDGE_OK && !r.rows);
    CHECK(mu_knowledge_find(s, "tree-A", "不执行", 100, reject, NULL) == MU_KNOWLEDGE_ERROR);
    CHECK(mu_knowledge_recall(s, key, "tree-B", 100, collect, &r) == MU_KNOWLEDGE_MISSING);
    CHECK(mu_knowledge_recall(s, key, "tree-A", 99, collect, &r) == MU_KNOWLEDGE_MISSING);
    CHECK(mu_knowledge_recall(s, key, "tree-A", 110, collect, &r) == MU_KNOWLEDGE_MISSING && !r.rows);
    r.expected = note.text;
    CHECK(mu_knowledge_find(s, "tree-A", "%_", 109, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 1);
    CHECK(mu_knowledge_find(s, "tree-A", "配置", 109, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 2);
    CHECK(mu_knowledge_recall(s, key, "tree-A", 109, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 3);
    CHECK(mu_store_open(dir, NULL, 0, &second) && !second);
    CHECK(mu_store_start(s, 1, "persist", NULL, &journal, &id));
    CHECK(mu_knowledge_forget(s, 1, key) == MU_KNOWLEDGE_INVALID);
    CHECK(!mu_store_close(s));
    CHECK(mkdtemp(other) && mu_store_open(dir, other, 0, &second) && !rmdir(other));
    CHECK(!mu_store_open(dir, NULL, 0, &s));
    CHECK(mu_knowledge_keys(s, collect, &r) == MU_KNOWLEDGE_INVALID && !mu_store_close(s));
    s = open_scope();
    note.version = "tree-B"; note.expires_at = 0; note.text = "replacement";
    CHECK(mu_knowledge_save(s, 1, 111, &note) == MU_KNOWLEDGE_OK);
    CHECK(mu_knowledge_recall(s, key, "tree-A", 109, collect, &r) == MU_KNOWLEDGE_MISSING);
    CHECK(mu_knowledge_forget(s, 2, key) == MU_KNOWLEDGE_OK);
    CHECK(!mu_store_close(s));
    s = open_scope();
    CHECK(mu_knowledge_save(s, 2, 113, &note) == MU_KNOWLEDGE_CONFLICT);
    CHECK(mu_knowledge_save(s, 0, 113, &note) == MU_KNOWLEDGE_CONFLICT);
    CHECK(mu_knowledge_recall(s, key, "tree-B", 113, collect, &r) == MU_KNOWLEDGE_MISSING);
    memset(oversized, 'x', sizeof(oversized)); oversized[sizeof(oversized)-1] = 0;
    note.text = oversized;
    CHECK(mu_knowledge_save(s, 3, 113, &note) == MU_KNOWLEDGE_INVALID);
    note.text = "\xff";
    CHECK(mu_knowledge_save(s, 3, 113, &note) != MU_KNOWLEDGE_OK);
    keys(s, 3, 0);
    CHECK(!mu_store_close(s));
}

static void test_source(void)
{
    mu_store_t *s = open_scope();
    mu_knowledge_note_t note = {"sample", "tree-A", 150, NULL, 1, 2};
    report_t r = {0,0,0,"17"};
    CHECK(mu_knowledge_save(s, 3, 120, &note) == MU_KNOWLEDGE_INVALID);
    note.run = 2; note.record = 3;
    CHECK(mu_knowledge_save(s, 3, 120, &note) == MU_KNOWLEDGE_INVALID);
    note.run = 1; note.text = "invented";
    CHECK(mu_knowledge_save(s, 3, 120, &note) == MU_KNOWLEDGE_INVALID);
    note.text = NULL;
    CHECK(mu_knowledge_save(s, 3, 120, &note) == MU_KNOWLEDGE_OK);
    CHECK(mu_knowledge_examples(s, "read_file", "tree-A", 121, reject, NULL) == MU_KNOWLEDGE_OK);
    CHECK(mu_knowledge_forget(s, 4, "sample") == MU_KNOWLEDGE_INVALID && !mu_store_close(s));
    s = open_scope();
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 150, reject, NULL) == MU_KNOWLEDGE_OK);
    CHECK(!mu_store_close(s));
    s = open_scope();
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 119, reject, NULL) == MU_KNOWLEDGE_OK);
    CHECK(!mu_store_close(s));
    s = open_scope();
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 121, reject, NULL) == MU_KNOWLEDGE_ERROR);
    CHECK(!mu_store_close(s));
    s = open_scope();
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 121, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 1);
    CHECK(!mu_store_close(s));
    r = (report_t){0,0,0,"17"};
    s = open_scope();
    CHECK(mu_knowledge_recall(s, "sample", "tree-B", 121, collect, &r) == MU_KNOWLEDGE_MISSING);
    CHECK(mu_knowledge_recall(s, "sample", "tree-A", 121, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 1);
    CHECK(!mu_store_close(s));
    /* Revoking execution evidence must not erase a separately authorized note. */
    s = open_scope();
    mu_knowledge_note_t independent = {"independent", "v", 0, "do not erase", 0, 0};
    CHECK(mu_knowledge_save(s, 4, 121, &independent) == MU_KNOWLEDGE_OK && !mu_store_close(s));
    CHECK(!mu_store_open(dir, NULL, 0, &s));
    CHECK(!mu_store_delete(s, 2) && !mu_store_close(s));
    s = open_scope(); keys(s, 6, 1);
    CHECK(mu_knowledge_save(s, 5, 121, &note) == MU_KNOWLEDGE_CONFLICT);
    CHECK(mu_knowledge_save(s, 6, 121, &note) == MU_KNOWLEDGE_INVALID);
    CHECK(mu_knowledge_recall(s, "sample", "tree-A", 121, collect, &r) == MU_KNOWLEDGE_MISSING);
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 121, reject, NULL) == MU_KNOWLEDGE_OK);
    CHECK(!mu_store_close(s));
    s = open_scope();
    r.expected = independent.text;
    CHECK(mu_knowledge_find(s, "v", "erase", 121, collect, &r) == MU_KNOWLEDGE_OK && r.notes == 2);
    CHECK(mu_knowledge_forget(s, 6, "independent") == MU_KNOWLEDGE_OK);
    keys(s, 7, 0);
    CHECK(!mu_store_close(s));
}

static void test_capacity(void)
{
    mu_store_t *s = open_scope();
    char name[32];
    mu_knowledge_note_t note = {name, "v", 0, "bounded", 0, 0};
    size_t i;
    for (i = 0; i < 64; ++i) {
        CHECK(snprintf(name, sizeof(name), "key-%zu", i) > 0);
        CHECK(mu_knowledge_save(s, 7+i, 150, &note) == MU_KNOWLEDGE_OK);
    }
    note.key = "extra"; CHECK(mu_knowledge_save(s, 71, 150, &note) == MU_KNOWLEDGE_FULL);
    note.key = "key-0"; CHECK(mu_knowledge_save(s, 71, 150, &note) == MU_KNOWLEDGE_OK);
    keys(s, 72, 64);
    CHECK(!mu_store_close(s));
}

static void test_unclassified_attempt(void)
{
    /* The same successful lookup is eligible as a note. Its name alone
     * cannot qualify it as a read if this run did not classify it as one. */
    mu_knowledge_note_t note = {"key-0", "tree-A", 0, NULL, source_run(0, 0, NULL), 3};
    mu_store_t *s = open_scope();
    CHECK(note.run > 2 && mu_knowledge_save(s, 72, 160, &note) == MU_KNOWLEDGE_OK);
    CHECK(mu_knowledge_examples(s, "lookup", "tree-A", 161, reject, NULL) == MU_KNOWLEDGE_OK);
    CHECK(!mu_store_close(s));
}

int main(void)
{
    char path[256];
    sqlite3 *db = NULL;
    mu_store_t *s = NULL;
    CHECK(mkdtemp(dir) && mkdtemp(workspace));
    CHECK(source_run(0, 0, "lookup") == 1);
    test_notes();
    CHECK(source_run(1, 1, "lookup") == 2);
    test_source(); test_capacity(); test_unclassified_attempt();
    CHECK(snprintf(path, sizeof(path), "%s/memory.sqlite3", dir) > 0);
    CHECK(sqlite3_open(path, &db) == SQLITE_OK);
    CHECK(sqlite3_exec(db, "UPDATE collection SET owner=owner+1", NULL, NULL, NULL) == SQLITE_OK);
    CHECK(sqlite3_close(db) == SQLITE_OK && mu_store_open(dir, workspace, 0, &s));
    CHECK(!unlink(path) && !rmdir(dir) && !rmdir(workspace));
    puts("knowledge: scoped text, observed evidence, exact revision, expiry, deletion and stale-writer fencing");
    return 0;
}
