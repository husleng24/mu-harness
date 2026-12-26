#define _POSIX_C_SOURCE 200809L
#include "environment.h"
#include "check.h"
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int cancelled(void *ctx) { (void)ctx; return 1; }

int main(void)
{
    char path[] = MU_TEST_TMP "/env-XXXXXX", saved[4096], bytes[256];
    const char *error, *argv[] = {"/bin/sh", "project-check", "a b;false", NULL};
    const char *short_command[] = {"true", NULL};
    const char *script = "test \"$1\" = 'a b;false' || exit 9\nprintf X >> effects\n"
        "i=0; while [ $i -lt 300 ]; do printf 0123456789; i=$((i+1)); done\n"
        "printf 'FAIL expected=42\\n'; exit 7\n";
    mu_cancel_t cancel = {0}, stop = {cancelled, NULL};
    mu_environment_config_t cfg = {.workspace=path};
    mu_environment_t *env;
    mu_execution_t result;
    mu_replacement_t effect;
    mu_job_status_t status;
    mu_workspace_id_t id;
    struct stat st;
    size_t n;
    uint64_t first;
    unsigned char page[128];
    char log[MU_JOB_HANDLE];
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(path) && !chdir(path) && !stat(".", &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino + 1u};
    cfg.identity = &id;
    CHECK(!mu_environment_open(&cfg));
    id.inode = st.st_ino;
    env = mu_environment_open(&cfg);
    CHECK(env && mu_environment_replace(env, "project-check", NULL, script, &cancel).error);
    CHECK(!mu_environment_run(env, ".", argv, &cancel, &result) && !result.started && result.error);
    CHECK(!mu_environment_close(env) && access("project-check", F_OK));
    cfg.write = 1; cfg.timeout_ms = 5000; cfg.logs = mu_jobs_log_open();
    CHECK(cfg.logs && !mu_jobs_background(cfg.logs));
    env = mu_environment_open(&cfg);
    CHECK(env && !symlink("other", "link"));
    CHECK(mu_environment_replace(env, "link", NULL, script, &cancel).error && access("other", F_OK));
    CHECK(mu_environment_replace(env, "../escape", NULL, script, &cancel).error);
    effect = mu_environment_replace(env, "project-check", NULL, script, &cancel);
    CHECK(!effect.error && effect.applied == 1 && effect.durable && !effect.pending);
    CHECK(mu_environment_replace(env, "project-check", NULL, "wrong", &cancel).error);
    CHECK(mu_environment_replace(env, "project-check", "wrong", "changed", &cancel).error);
    CHECK(mu_environment_read(env, "project-check", &cancel, bytes, 4, &n, &error) == MU_WORKSPACE_ERROR && !n);
    CHECK(mu_environment_read(env, "project-check", &cancel, bytes, sizeof(bytes), &n, &error) == MU_WORKSPACE_OK);
    CHECK(n == strlen(script) && !strcmp(bytes, script));
    CHECK(!mu_environment_run(env, ".", argv, &stop, &result) && result.cancelled && !result.started);
    CHECK(!mu_environment_run(env, "..", argv, &cancel, &result) && result.error && !result.started);
    CHECK(!mu_environment_run(env, ".", argv, &cancel, &result));
    CHECK(result.started && result.code == 7 && result.error && *result.log && !result.incomplete);
    CHECK(result.streams[0].omitted && !memcmp(result.streams[0].bytes, "01234", 5));
    strcpy(log, result.log);
    CHECK(!mu_environment_run(env, ".", short_command, &cancel, &result) && !result.error && !*result.log);
    CHECK(!mu_jobs_page(cfg.logs, log, 0, 0, "FAIL", page, sizeof(page), &first, &n, &status));
    CHECK(first == 3000 && n == 17 && !memcmp(page, "FAIL expected=42\n", n) && status.code == 7);
    CHECK(mu_environment_read(env, "effects", &cancel, bytes, sizeof(bytes), &n, &error) == MU_WORKSPACE_OK);
    CHECK(n == 1 && bytes[0] == 'X');
    effect = mu_environment_replace(env, "effects", "X", "Y", &cancel);
    CHECK(!effect.error && effect.applied == 1 && effect.durable);
    CHECK(!mu_environment_close(env) && !mu_jobs_close(cfg.logs));
    CHECK(!unlink("link") && !unlink("effects") && !unlink("project-check") && !chdir(saved) && !rmdir(path));
    return 0;
}
