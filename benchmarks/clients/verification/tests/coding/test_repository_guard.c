#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "repository.h"
#include "workspace/operations.h"
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* A missing slot distinguishes a valid budget from a selection rejected
 * before any directory access. No deployment resources are required. */
static void version_limits(const char *root, const char *src, const char *dst)
{
    const size_t limits[] = {0, 1, 65536, 65537, 524288, 524289, SIZE_MAX};
    const mu_repository_input_t file = {.path = "input"};
    char slot[512];
    struct stat st;
    size_t i;
    mu_repository_config_t config = {
        .source = src, .destination = dst, .patch = "changes.patch", .slot = slot,
        .group = root, .files = &file, .count = 1
    };
    int n = snprintf(slot, sizeof(slot), "%s/missing", root);
    CHECK(n > 0 && (size_t)n < sizeof(slot));
    CHECK(!stat(src, &st));
    config.source_id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    CHECK(!stat(dst, &st));
    config.destination_id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    for (i = 0; i < sizeof(limits) / sizeof(*limits); ++i) {
        mu_repository_t *owner = NULL;
        const char *why;
        config.version_bytes = limits[i];
        why = mu_repository_open(&config, &(mu_cancel_t){0}, &owner);
        CHECK(why);
        if (limits[i] > 524288)
            CHECK(!owner && strstr(why, "Invalid repository"));
        else
            CHECK(strstr(why, "separate repository slot"));
        CHECK(!mu_repository_close(owner));
    }
}

/* Reject inconsistent authority before touching the missing slot. */
static void path_limits(const char *root, const char *src, const char *dst)
{
    const mu_repository_input_t files[] = {{"input", 0}, {"dir/file", 1}};
    const mu_repository_path_t invalid[] = {
        {NULL, NULL}, {"outside", NULL}, {"input", "input"}, {NULL, "input"},
        {NULL, "DIR/other"}, {NULL, "dir"}, {NULL, "dir/file/child"}, {"input", "../target"},
        {NULL, "New/data"}, {NULL, "new/data"}, {NULL, "new"}, {NULL, "new/data/sub"}
    };
    mu_repository_path_t entries[] = {{NULL, "new/data"}, {"input", "other"}};
    mu_repository_config_t config = {
        .source = src, .destination = dst, .patch = "changes.patch", .slot = root,
        .group = root, .files = files, .count = 2, .transitions = entries, .transition_count = 2
    };
    mu_repository_t *owner = NULL;
    const mu_cancel_t cancel = {0};
    size_t i;
    config.destination_id.inode = 1;
    CHECK(strstr(mu_repository_open(&config, &cancel, &owner), "separate repository slot"));
    CHECK(owner && !mu_repository_close(owner));
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        entries[1] = invalid[i];
        CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    }
    entries[0] = (mu_repository_path_t){"input", "other"};
    entries[1] = (mu_repository_path_t){"input", NULL};
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    config.transition_count = SIZE_MAX;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    config.transition_count = 1;
    config.transitions = NULL;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
}

/* The larger profile has separate ceilings. It must never expand a
 * zero-initialized caller's ability to read files or request a build. */
static void full_limits(const char *root, const char *src, const char *dst)
{
    const size_t limit = 16u * 1024u * 1024u;
    mu_repository_input_t *files = calloc(1024, sizeof(*files));
    char (*names)[16] = calloc(1024, sizeof(*names));
    mu_repository_config_t config = {
        .source = src, .destination = dst, .patch = "changes.patch", .slot = root,
        .group = root, .files = files, .count = 1024
    };
    const mu_cancel_t cancel = {0};
    mu_repository_t *owner = NULL;
    size_t i;
    CHECK(files && names);
    for (i = 0; i < 1024; ++i) {
        CHECK(snprintf(names[i], sizeof(names[i]), "file%zu", i) > 0);
        files[i].path = names[i];
    }
    config.destination_id.inode = 1;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    config.full_build = 1;
    config.version_bytes = limit;
    CHECK(strstr(mu_repository_open(&config, &cancel, &owner), "separate repository slot"));
    CHECK(owner && !mu_repository_close(owner));
    config.version_bytes = limit + 1;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    config.version_bytes = 0;
    config.count = 1025;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    config.count = 1;
    config.full_build = -1;
    CHECK(mu_repository_open(&config, &cancel, &owner) && !owner);
    free(names);
    free(files);
}

/* Bootstrap may copy a read-only dependency larger than an action file,
 * including bytes past NUL. Neither model edits nor exports get this API. */
static void raw_inputs(const char *work)
{
    const size_t limit = MU_WORKSPACE_DEPENDENCY_CAP;
    char *input = malloc(limit + 1), *actual = malloc(limit + 1);
    mu_environment_t *env = mu_environment_open(&(mu_environment_config_t){.workspace=work, .write=1});
    mu_replacement_t r;
    const mu_cancel_t cancel = {0};
    size_t n;
    const char *why;
    CHECK(env && input && actual);
    memset(input, 0xff, limit + 1);
    input[0] = 0;
    r = mu_workspace_seed(env, "binary", input, limit + 1, &cancel);
    CHECK(r.error && !r.applied);
    r = mu_workspace_seed(env, "binary", input, limit, &cancel);
    CHECK(!r.error && !r.cleanup_error && r.applied == 1 && r.durable);
    r = mu_workspace_seed(env, "binary", "replacement", 11, &cancel);
    CHECK(r.error && !r.applied);
    CHECK(mu_workspace_read_bytes(work, NULL, "binary", &cancel, actual, limit + 1, &n, NULL, &why) ==
          MU_WORKSPACE_OK && n == limit && !memcmp(actual, input, limit));
    CHECK(mu_workspace_read_text(work, NULL, "binary", &cancel, actual, limit + 1, &n, NULL, &why) ==
          MU_WORKSPACE_ERROR);
    CHECK(!mu_environment_close(env));
    free(input);
    free(actual);
    CHECK(!unlink("work/binary"));
}

/* No model, Host, action adapter, launcher or privileged fixture. */
int main(void)
{
    char root[] = MU_TEST_TMP "/mu-guard-XXXXXX", work[512], scratch[512];
    struct stat st;
    mu_workspace_id_t id;
    mu_cancel_t cancel = {0};
    const char *reason;
    FILE *f;
    CHECK(mkdtemp(root) && !chdir(root) && !stat(".", &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    CHECK(!mkdir("work", 0700) && !mkdir("scratch", 0700));
    CHECK(snprintf(work, sizeof(work), "%s/work", root) > 0 &&
          snprintf(scratch, sizeof(scratch), "%s/scratch", root) > 0);
    version_limits(root, work, scratch);
    path_limits(root, work, scratch);
    full_limits(root, work, scratch);
    raw_inputs(work);
    CHECK(!mu_runtime_open(work, scratch, root, 0, &reason) && reason &&
          strstr(reason, "no unrestricted fallback"));
    CHECK(mu_repository_reconcile(root, &id, "out", "approved", &cancel) && access("out", F_OK));
    f = fopen("out", "wb");
    CHECK(f && fputs("approved", f) >= 0 && !fclose(f));
    CHECK(!mu_repository_reconcile(root, &id, "out", "approved", &cancel));
    CHECK(mu_repository_reconcile(root, &id, "out", "other", &cancel));
    ++id.inode;
    CHECK(mu_repository_reconcile(root, &id, "out", "approved", &cancel));
    CHECK(!unlink("out") && !rmdir("work") && !rmdir("scratch") && !chdir("/") && !rmdir(root));
    return 0;
}
