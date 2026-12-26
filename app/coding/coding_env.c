#include "coding_env.h"
#include "workspace/changes.h"
#include "actions/jobs.h"
#include "mcp/mcp.h"

const char *mu_coding_env_bind(mu_coding_env_t *env, const mu_task_options_t *o,
    const mu_workspace_id_t *identity, mu_local_scope_t *out)
{
    mu_local_scope_t scope = o->scope;
    mu_coding_env_t added = {0};
    const char *error;
    if (!o->allow_read) return "Workspace read consent required";
    scope.receipt = o->receipt;
    if (!scope.exec) {
        scope.jobs = NULL;
        scope.mcp = NULL;
    }
    if (o->capture && !scope.changes) {
        scope.changes = env->changes;
        if (!scope.changes) {
            added.changes = mu_changes_open(o->workspace, identity);
            if (!added.changes) return "Cannot allocate task report";
            scope.changes = added.changes;
        }
    }
    if (scope.exec && !scope.jobs) {
        scope.jobs = env->jobs;
        if (!scope.jobs) {
            added.jobs = mu_jobs_log_open();
            if (!added.jobs) { error = "Cannot initialize process logs"; goto failed; }
            scope.jobs = added.jobs;
        }
    }
    /* A narrower scope may not read background logs just because the
     * task still owns them. Use the adapter's private foreground storage. */
    if (!o->jobs && mu_jobs_background(scope.jobs)) scope.jobs = NULL;
    if (scope.exec && o->mcp_config && !scope.mcp) {
        scope.mcp = env->mcp;
        if (!scope.mcp) {
            added.mcp = mu_mcp_open(o->workspace, identity, o->mcp_config, o->command_timeout_ms, &error);
            if (!added.mcp) goto failed;
            scope.mcp = added.mcp;
        }
    }
    /* /jobs enable can follow local inspection but must precede the first
     * Run. Upgrade only our own log owner, after every fallible allocation. */
    if (scope.exec && o->jobs && !mu_jobs_background(scope.jobs)) {
        if ((scope.jobs != env->jobs && scope.jobs != added.jobs) ||
            mu_jobs_enable_background(scope.jobs, o->workspace, identity, o->command_timeout_ms)) {
            error = "Cannot initialize job service";
            goto failed;
        }
    }
    if (added.changes) env->changes = added.changes;
    if (added.jobs) env->jobs = added.jobs;
    if (added.mcp) env->mcp = added.mcp;
    *out = scope;
    return NULL;
failed:
    /* Nothing in this provisional owner has launched or been lent out. */
    (void)mu_coding_env_close(&added);
    return error;
}

const char *mu_coding_env_start(const mu_local_scope_t *scope, const mu_cancel_t *cancel)
{
    if (!scope->exec || !scope->mcp) return "Service disabled";
    mu_changes_untracked(scope->changes);
    return mu_mcp_start(scope->mcp, cancel);
}

int mu_coding_env_record(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt)
{
    mu_receipt_t sample;
    if (!receipt || (!mcp && !mu_jobs_background(jobs))) return 0;
    /* The jobs inventory includes the service in its total. Never publish
     * a half-built inventory as confirmation that a process has stopped. */
    sample = *receipt;
    if (mu_mcp_record(mcp, &sample) || mu_jobs_record(jobs, &sample)) return 1;
    *receipt = sample;
    return 0;
}

int mu_coding_env_stop(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt)
{
    int failed = mu_mcp_stop(mcp);
    if (mu_jobs_stop_all(jobs)) failed = 1;
    if (mu_coding_env_record(mcp, jobs, receipt)) failed = 1;
    return failed;
}

int mu_coding_env_close(mu_coding_env_t *env)
{
    int failed = 0;
    if (mu_mcp_close(env->mcp)) failed = 1;
    else env->mcp = NULL;
    if (mu_jobs_close(env->jobs)) failed = 1;
    else env->jobs = NULL;
    if (failed) return 1;
    mu_changes_close(env->changes);
    env->changes = NULL;
    return 0;
}
