#define _POSIX_C_SOURCE 200809L
#include "internal.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

mu_env_t *mu_env_open(const mu_env_config_t *config)
{
    mu_env_t *env;
    if (!config || !config->workspace || config->timeout_ms > 3600000 ||
        (config->work_deadline_ms && (!config->runtime || !config->timeout_ms)) ||
        (config->check_fd && (!config->identity || !config->timeout_ms || config->runtime || config->stage ||
            mu_jobs_background(config->logs) || !mu_check_prepare(config->check_fd))) ||
        (config->runtime && (config->stage || config->timeout_ms > (mu_runtime_build(config->runtime) ? 180000u : 30000u) ||
            (!config->timeout_ms && (config->write || config->logs)) ||
            mu_jobs_background(config->logs) ||
            !mu_runtime_matches(config->runtime, config->workspace, config->identity, config->write))) ||
        (config->stage && (!mu_stage_matches(config->stage, config->workspace, config->identity) ||
                           mu_jobs_background(config->logs)))) return NULL;
    env = calloc(1, sizeof(*env));
    if (!env) return NULL;
    env->stage = config->stage;
    env->runtime = config->runtime;
    env->work_deadline_ms = config->work_deadline_ms;
    env->check_fd = config->check_fd;
    env->root = mu_workspace_root(config->workspace, config->identity, NULL);
    if (env->root < 0) { free(env); return NULL; }
    env->pending_directory = -1;
    env->write = config->write;
    env->process.pid = -1;
    env->process.timeout_ms = config->timeout_ms;
    env->logs = config->logs;
    return env;
}

int mu_env_matches(const mu_env_t *env, const mu_env_config_t *config)
{
    mu_workspace_id_t id;
    struct stat st;
    int root;
    if (!env || !config || !config->workspace || env->write != config->write || env->stage != config->stage ||
        env->work_deadline_ms != config->work_deadline_ms ||
        env->check_fd != config->check_fd || (env->check_fd && !config->identity) ||
        env->runtime != config->runtime || env->logs != config->logs || env->process.timeout_ms != config->timeout_ms ||
        (env->runtime && !mu_runtime_matches(env->runtime, config->workspace, config->identity, config->write)) ||
        (env->stage && !mu_stage_matches(env->stage, config->workspace, config->identity))) return 0;
    root = mu_workspace_root(config->workspace, config->identity, &id);
    return root >= 0 && !close(root) && !fstat(env->root, &st) &&
        (uintmax_t)st.st_dev == id.device && st.st_ino == id.inode;
}

int mu_env_close(mu_env_t *env)
{
    int rc;
    if (!env) return 0;
    rc = mu_process_close(&env->process);
    if (env->runtime && mu_runtime_settle(env)) return 1;
    if (rc) return 1;
    if (env->pending_directory >= 0) {
        if (*env->pending_name && unlinkat(env->pending_directory, env->pending_name, 0) && errno != ENOENT) return 1;
        env->pending_name[0] = 0;
        rc = close(env->pending_directory);
        env->pending_directory = -1;
        if (rc) return 1;
    }
    /* A late close error must not lead to closing a reused descriptor. */
    if (env->root >= 0) {
        rc = close(env->root);
        env->root = -1;
        if (rc) return 1;
    }
    free(env);
    return 0;
}

int mu_program_valid(const char *cwd, const char *const *argv, size_t *bytes)
{
    size_t i, used = 0;
    if (!cwd || strlen(cwd) >= MU_WORKSPACE_PATH_CAP || (strcmp(cwd, ".") && !mu_local_path(cwd)) ||
        !argv || !argv[0] || !*argv[0] || strlen(argv[0]) >= MU_WORKSPACE_PATH_CAP) return 0;
    for (i = 0; argv[i]; ++i) {
        size_t n;
        if (i >= MU_PROGRAM_ARGS) return 0;
        n = strlen(argv[i]);
        if (n >= MU_PROGRAM_BYTES - used) return 0;
        used += n + 1;
    }
    *bytes = used;
    return 1;
}

static int execute(mu_env_t *env, const mu_log_span_t *source, const char *cwd,
    const char *const *argv, const mu_cancel_t *cancel, mu_execution_t *result)
{
    mu_command_t command = {.cwd=cwd};
    int rc;
    size_t i, bytes;
    *result = (mu_execution_t){.code=-1, .error="invalid_arguments"};
    if (!env || !cancel || !mu_program_valid(cwd, argv, &bytes)) return 0;
    if (!env->process.timeout_ms) { result->error = "execution_disabled"; return 0; }
    if (env->process.pid >= 0) return 1;
    if (env->stage && (result->error = mu_stage_check(env->stage, cancel)) != NULL) {
        result->cancelled = cancel->requested && cancel->requested(cancel->context);
        return 0;
    }
    for (i = 0; argv[i]; ++i) command.argv[i] = (char *)argv[i];
    if (source) {
        if (!env->runtime || !env->logs) { result->error = "evidence_disabled"; return 0; }
        result->error = mu_log_prepare(env->logs, source, &command, &result->disclosure);
        if (result->error) return 0;
    }
    rc = env->logs ? mu_foreground(env, &command, cancel, result) : mu_process_run(env, &command, cancel, result);
    if (command.evidence && close(command.evidence)) rc = 1;
    if (rc) result->checked = 0;
    /* Only this call knows whether log retention and cleanup finished.
     * A bounded prefix is distinct from a failure to drain. An ordinary
     * exit does not prove isolation or an unchanged workspace. */
    if (!env->runtime || rc || result->launch_errno || result->cancelled || result->incomplete) return rc;
    if (env->work_deadline_ms && !result->started && result->timed_out && result->error &&
        !strcmp(result->error, "timeout_before_fork")) {
        result->repository_settled = 1;
    } else if (result->started && (result->code >= 0 || result->signal > 0)) {
        int exited = result->error && !strcmp(result->error, "process_exit");
        int timeout = result->timed_out && result->error && !strcmp(result->error, "timeout");
        result->repository_settled = !result->error || exited || timeout;
        result->confined_failure = exited && result->code > 0 && !result->signal && !result->timed_out;
    }
    return rc;
}

int mu_env_run(mu_env_t *env, const char *cwd, const char *const *argv,
    const mu_cancel_t *cancel, mu_execution_t *result)
{
    return execute(env, NULL, cwd, argv, cancel, result);
}

int mu_env_analyze(mu_env_t *env, const mu_log_span_t *source, const char *cwd,
    const char *const *argv, const mu_cancel_t *cancel, mu_execution_t *result)
{
    if (!source) { *result = (mu_execution_t){.code=-1,.error="missing_evidence"}; return 0; }
    return execute(env, source, cwd, argv, cancel, result);
}

const char *mu_env_collect(mu_env_t *env, const char *const *argv,
                                   const mu_cancel_t *cancel, mu_capture_t *capture)
{
    mu_execution_t result;
    int rc;
    capture->size = 0; capture->overflow = 0;
    env->process.capture = capture;
    rc = mu_env_run(env, ".", argv, cancel, &result);
    env->process.capture = NULL;
    if (rc) return "Command cleanup incomplete";
    if (capture->overflow) return "Command output exceeds capacity";
    return result.error;
}
