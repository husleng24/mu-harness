#define _XOPEN_SOURCE 700
#include "check.h"
#include "tools/local_tools.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void put(const char *path, const char *text)
{
    FILE *f = fopen(path, "wb");
    CHECK(f && fputs(text, f) >= 0 && !fclose(f));
}
static void update(mu_tool_adapter_t *t, void *owner, mu_request_t *r,
                   const char *const *paths, const char *const *contents, size_t count)
{
    mu_json_t json = {0};
    mu_bytes_t reason = t->guard(owner, r, &(mu_cancel_t){0});
    yyjson_val *root, *rules;
    size_t i;
    CHECK(reason.size && reason.size <= t->max_output_bytes);
    CHECK(mu_json_read(&json, reason.data, reason.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "error"), "directory_rules_changed"));
    CHECK(yyjson_is_false(yyjson_obj_get(root, "executed")));
    rules = yyjson_obj_get(root, "directory_rules");
    CHECK(yyjson_arr_size(rules) == count);
    for (i = 0; i < count; ++i) {
        yyjson_val *entry = yyjson_arr_get(rules, i);
        CHECK(yyjson_equals_str(yyjson_obj_get(entry, "source"), paths[i]));
        CHECK(contents[i] ? yyjson_equals_str(yyjson_obj_get(entry, "content"), contents[i]) :
                            yyjson_is_null(yyjson_obj_get(entry, "content")));
    }
    mu_json_close(&json);
}
static int cancelled(void *owner) { (void)owner; return 1; }

static void lifecycle(const char *root, const mu_workspace_id_t *identity)
{
    const char *paths[] = {"a/AGENTS.md", "a/b/AGENTS.md"};
    const char *contents[] = {"outer", "nearest"};
    mu_local_selection_t selection = {.workspace=root, .expected=identity, .process_timeout_ms=5000,
        .directory_rules=1, .root_rules="root"};
    mu_tool_adapter_t t = mu_local_select(&selection, (mu_local_scope_t){.write=1,.exec=1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST,.id=2};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    void *owner;
    CHECK(!t.open(t.configuration, &owner));
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("bash"),bytes("{\"command\":\"printf done > result\",\"cwd\":\"a/b\"}")};
    CHECK(!t.validate(owner, &r.data.action.action));
    update(&t, owner, &r, paths, contents, 2);
    CHECK(access("a/b/result", F_OK));
    /* Neither a repeated guard nor another request in this batch has seen
     * the returned rules. Only the next model may reconsider the command. */
    CHECK(t.guard(owner, &r, &cancel).size);
    ++r.id; ++r.data.action.action.id;
    CHECK(t.guard(owner, &r, &cancel).size);
    ++r.data.action.model_request_id;
    CHECK(!t.guard(owner, &r, &cancel).size);
    put("a/b/AGENTS.md", "changed during approval");
    contents[1] = "changed during approval";
    update(&t, owner, &r, paths + 1, contents + 1, 1);
    CHECK(access("a/b/result", F_OK) && t.guard(owner, &r, &cancel).size);
    ++r.data.action.model_request_id;
    CHECK(!t.guard(owner, &r, &cancel).size && !t.guard(owner, &r, &cancel).size);
    CHECK(!t.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(!access("a/b/result", F_OK) && !unlink("a/b/result"));
    CHECK(!unlink("a/AGENTS.md"));
    contents[0] = NULL;
    update(&t, owner, &r, paths, contents, 1);
    CHECK(t.guard(owner, &r, &cancel).size);
    ++r.data.action.model_request_id;
    CHECK(!t.guard(owner, &r, &cancel).size);
    put("a/AGENTS.md", ""); contents[0] = "";
    update(&t, owner, &r, paths, contents, 1);
    ++r.data.action.model_request_id;
    CHECK(!t.guard(owner, &r, &cancel).size);
    put("a/AGENTS.md", "cancelled change"); contents[0] = "cancelled change";
    CHECK(t.guard(owner, &r, &(mu_cancel_t){cancelled, NULL}).size);
    update(&t, owner, &r, paths, contents, 1);
    CHECK(!t.close(owner));
}

static void capacity(const char *root, const mu_workspace_id_t *identity)
{
    char large[16386];
    const char *paths[] = {"AGENTS.md", "a/AGENTS.md", "a/b/AGENTS.md"};
    const char *contents[] = {"root", "fits", "closest"};
    mu_local_selection_t selection = {.workspace=root, .expected=identity, .process_timeout_ms=5000, .directory_rules=1};
    mu_tool_adapter_t t = mu_local_select(&selection, (mu_local_scope_t){.exec=1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST,.id=2};
    mu_cancel_t cancel = {0};
    mu_bytes_t reason;
    void *owner;
    int mode;
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("bash"),bytes("{\"command\":\"true\",\"cwd\":\"a/b\"}")};
    for (mode = 0; mode < 4; ++mode) {
        CHECK(!t.open(t.configuration, &owner));
        put("a/b/AGENTS.md", "closest");
        if (mode == 0) {
            memset(large, 'x', sizeof(large)-1); large[sizeof(large)-1] = 0;
            put("a/AGENTS.md", large);
        } else if (mode == 1) {
            memset(large, 'x', 16384); large[16384] = 0;
            put("a/AGENTS.md", large);
        } else if (mode == 2) {
            memset(large, '\t', 16300); large[16300] = 0;
            put("a/AGENTS.md", large);
        } else {
            CHECK(!unlink("a/AGENTS.md") && !symlink("../AGENTS.md", "a/AGENTS.md"));
        }
        reason = t.guard(owner, &r, &cancel);
        CHECK(reason.size && reason.data[0] != '{');
        /* Oversize input, aggregate growth, encoded growth and bad paths
         * must not publish the root that was inspected before the failure. */
        if (mode == 3) CHECK(!unlink("a/AGENTS.md"));
        put("a/AGENTS.md", "fits");
        update(&t, owner, &r, paths, contents, 3);
        CHECK(t.guard(owner, &r, &cancel).size);
        ++r.data.action.model_request_id;
        CHECK(!t.guard(owner, &r, &cancel).size && !t.close(owner));
    }
}

static void disabled(const char *root)
{
    mu_local_selection_t selection = {.workspace=root, .process_timeout_ms=5000};
    mu_tool_adapter_t t = mu_local_select(&selection, (mu_local_scope_t){.exec=1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST,.id=2};
    void *owner;
    CHECK(!t.open(t.configuration, &owner));
    r.data.action.model_request_id = 1;
    r.data.action.action = (mu_action_t){1,bytes("bash"),bytes("{\"command\":\"true\",\"cwd\":\"a/b\"}")};
    CHECK(!t.guard);
    CHECK(!t.validate(owner, &r.data.action.action) && !t.close(owner));
}

int main(void)
{
    char saved[4096], temporary[] = MU_TEST_TMP "/mu-rules-XXXXXX";
    char *root;
    struct stat st;
    mu_workspace_id_t identity;
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(temporary));
    root = realpath(temporary, NULL);
    CHECK(root && !chdir(root) && !mkdir("a", 0700) && !mkdir("a/b", 0700));
    put("AGENTS.md", "root"); put("a/AGENTS.md", "outer"); put("a/b/AGENTS.md", "nearest");
    CHECK(!stat(root, &st)); identity = (mu_workspace_id_t){st.st_dev, st.st_ino};
    lifecycle(root, &identity);
    capacity(root, &identity);
    disabled(root);
    CHECK(!unlink("AGENTS.md") && !unlink("a/AGENTS.md") && !unlink("a/b/AGENTS.md"));
    CHECK(!rmdir("a/b") && !rmdir("a") && !chdir(saved) && !rmdir(root));
    free(root);
    return 0;
}
