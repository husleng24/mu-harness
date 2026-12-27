#define _POSIX_C_SOURCE 200809L
#include "workspace/changes.h"
#include "actions/local_tools.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%d: %s\n", __LINE__, #x); exit(1); } } while (0)
static char report[98304];
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void put(const char *file, const char *value)
{
    FILE *f = fopen(file, "wb");
    CHECK(f && fputs(value, f) >= 0 && fclose(f) == 0);
}
static void write_text(mu_tool_adapter_t *t, void *state, size_t id, const char *args)
{
    mu_request_t r = {.id = id, .kind = MU_ACTION_REQUEST};
    mu_tool_output_t out;
    r.data.action.action = (mu_action_t){1, bytes("write_file"), bytes(args)};
    CHECK(!t->validate(state, &r.data.action.action));
    CHECK(t->guard && !t->guard(state, &r, &(mu_cancel_t){0}).size);
    CHECK(!t->guard(state, &r, &(mu_cancel_t){0}).size);
    CHECK(!t->execute(state, &r, &(mu_cancel_t){0}, &out));
    CHECK(out.request_id == id && out.status == MU_ACTION_OK);
}
static void shows(mu_changes_t *s, const char *text)
{
    CHECK(!mu_changes_report(s, NULL, 1, report, sizeof(report), NULL));
    CHECK(strstr(report, text) != NULL);
}
static void checkpoint(const char *dir, mu_workspace_id_t id, mu_changes_t *s, const char *verdict)
{
    unsigned char *data = NULL;
    size_t size = 0;
    mu_receipt_t r = {.known = 1};
    mu_changes_t *loaded;
    mu_changes_bind(s, &r, 0);
    CHECK(!r.save && !r.restore);
    mu_changes_bind(s, &r, 1);
    CHECK(r.save && !r.save(s, &data, &size) && size > 8);
    loaded = mu_changes_open(dir, &id); CHECK(loaded);
    CHECK(r.restore(loaded, (mu_bytes_t){data, size - 1}));
    mu_changes_close(loaded);
    loaded = mu_changes_open(dir, &id); CHECK(loaded);
    CHECK(!r.restore(loaded, (mu_bytes_t){data, size}));
    mu_changes_resume(loaded, &r);
    shows(loaded, verdict);
    r.uncertain = 1;
    mu_changes_resume(loaded, &r);
    shows(loaded, "snapshot=UNKNOWN");
    mu_changes_close(loaded);
    free(data);
}
int main(void)
{
    char dir[] = "/tmp/mu-changes-XXXXXX", saved[4096];
    struct stat st;
    mu_local_selection_t selection = {0};
    mu_workspace_id_t id;
    mu_changes_t *s;
    mu_tool_adapter_t tools;
    void *owner;
    const char *go = "{\"path\":\"out\",\"content\":\"user\\nnew\\n\",\"overwrite\":true}";
    const char *undo = "{\"path\":\"out\",\"content\":\"user\\nold\\n\",\"overwrite\":true}";
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(dir) && !chdir(dir) && !stat(".", &st));
    id = (mu_workspace_id_t){st.st_dev, st.st_ino};
    s = mu_changes_open(dir, &id); CHECK(s);
    selection.workspace = dir;
    selection.process_timeout_ms = 5000;
    selection.expected = &id;
    tools = mu_local_select(&selection, (mu_local_scope_t){.write = 1, .exec = 1, .changes = s});
    CHECK(!tools.open(tools.configuration, &owner));
    put("out", "user\nold\n");
    put("ref", "user\nnew\n");
    CHECK(mu_changes_select(s, "out", "missing") != NULL);
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_FAIL);
    write_text(&tools, owner, 2, go);
    shows(s, "UNCHECKED");
    shows(s, "-old\n+new\n");
    CHECK(!strstr(report, "-user"));
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_PASS);
    write_text(&tools, owner, 4, go);
    shows(s, "snapshot=PASS");
    checkpoint(dir, id, s, "snapshot=PASS");
    write_text(&tools, owner, 6, undo);
    shows(s, "net=unchanged");
    write_text(&tools, owner, 8, go);
    shows(s, "UNCHECKED");
    shows(s, "replacements=3");
    checkpoint(dir, id, s, "snapshot=UNCHECKED");
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_PASS);
    put("out", "other\n");
    shows(s, "drift=yes");
    shows(s, "snapshot=UNKNOWN");
    put("out", "user\nnew\n");
    shows(s, "snapshot=UNKNOWN");
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_PASS);
    {
        mu_request_t r = {.id = 9, .kind = MU_ACTION_REQUEST};
        mu_tool_output_t out;
        r.data.action.action = (mu_action_t){1, bytes("bash"),
            bytes("{\"cwd\":\".\",\"command\":\"cmp ref out && printf 'other' > dependency\"}")};
        CHECK(!tools.validate(owner, &r.data.action.action));
        CHECK(!tools.execute(owner, &r, &(mu_cancel_t){0}, &out) && out.status == MU_ACTION_OK);
        CHECK(!unlink("dependency"));
        shows(s, "exit=0 snapshot=UNKNOWN");
        shows(s, "last command run=1 request=9");
    }
    shows(s, "snapshot=UNKNOWN");
    put("ref", "other\n");
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_UNKNOWN);
    shows(s, "snapshot=UNKNOWN history=PASS");
    /* Observing a conflicting input in any comparison invalidates all the
     * live checks that depended on it, even if its bytes are restored. */
    put("ref", "user\nnew\n");
    put("second", "user\nnew\n");
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_PASS);
    CHECK(mu_changes_check(s, "second", "ref") == MU_CHECK_PASS);
    CHECK(mu_changes_check(s, "ref", "second") == MU_CHECK_PASS);
    put("ref", "changed\n");
    CHECK(mu_changes_check(s, "out", "ref") == MU_CHECK_UNKNOWN);
    put("ref", "user\nnew\n");
    shows(s, "snapshot=UNKNOWN history=PASS");
    CHECK(!strstr(report, "snapshot=PASS"));
    checkpoint(dir, id, s, "snapshot=UNKNOWN history=PASS");
    CHECK(mu_changes_check(s, "second", "ref") == MU_CHECK_PASS);
    shows(s, "snapshot=PASS history=PASS actual=\"second\"");
    CHECK(!strstr(report, "snapshot=PASS history=PASS actual=\"ref\""));
    {
        mu_report_status_t status = {0};
        CHECK(!unlink("second") && !symlink("out", "second"));
        CHECK(!mu_changes_report(s, "out", 1, report, sizeof(report), &status));
        CHECK(status.updated && status.incomplete && !strstr(report, "snapshot=PASS"));
        CHECK(!unlink("second"));
        put("second", "user\nnew\n");
        status = (mu_report_status_t){0};
        CHECK(!mu_changes_report(s, "out", 1, report, sizeof(report), &status));
        CHECK(!status.updated && !status.incomplete && !strstr(report, "snapshot=PASS"));
        CHECK(!unlink("second"));
    }
    CHECK(mu_changes_check(s, "ref", "ref") == MU_CHECK_UNKNOWN);
    CHECK(mu_changes_track(s, "../escape") != NULL);
    CHECK(!mu_changes_track(s, "absent"));
    write_text(&tools, owner, 10, "{\"path\":\"absent\",\"content\":\"a\\u001b[2J\\n\",\"overwrite\":false}");
    shows(s, "net=created");
    CHECK(strchr(report, 27) == NULL);
    CHECK(mu_changes_report(s, "absent", 1, report, 8, NULL) != NULL);
    CHECK(!tools.close(owner));
    mu_changes_close(s);
    CHECK(!unlink("out") && !unlink("ref") && !unlink("absent") && !chdir(saved) && !rmdir(dir));
    puts("changes: preimages, no-op, rollback, verification, drift, escaping and capacity passed");
    return 0;
}
