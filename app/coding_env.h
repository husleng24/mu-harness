#ifndef MU_CODING_ENV_H
#define MU_CODING_ENV_H
#include "task.h"

/** @file coding_env.h
 * @brief Local coding resources owned by one application task, not by the Host.
 */
/** Zero-initialize, never copy a live owner, and serialize access. A one-shot
 * task embeds this owner; the workbench keeps it across ordinary turns. The
 * workspace, service configuration and deadline stay fixed until close. */
typedef struct {
    mu_changes_t *changes; /**< May be transferred from an accepted resume preview. */
    mu_jobs_t *jobs; /**< Optional process and log owner. */
    mu_mcp_t *mcp; /**< Optional service configuration, not launch authority. */
} mu_coding_env_t;

/** Prepare missing resources for the selected workspace, without starting
 * processes. Requires read consent. Without exec the returned scope exposes
 * neither jobs nor MCP, even if already owned. Resources supplied in
 * options->scope are borrowed, never adopted. The output may alias
 * options->scope and borrows both owners through successful adapter close.
 * Call only between Runs. The application must restrict plan options before
 * binding the scope for a Run; binding itself does not authorize actions.
 * @return NULL on success or a static error; no changes on failure. */
const char *mu_coding_env_bind(mu_coding_env_t *env, const mu_task_options_t *options,
    const mu_workspace_id_t *identity, mu_local_scope_t *scope);

/** Sample both borrowed services into an optional task receipt, without
 * commands or log contents. NULL handles are allowed. Return zero on success;
 * leave the receipt unchanged on failure. */
int mu_coding_env_record(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt);
/** Stop both borrowed services, even if one fails, then sample as above.
 * Retain job results and logs for local inspection. Nonzero means
 * cleanup or status was not confirmed; retain the owners and do not resume. */
int mu_coding_env_stop(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt);
/** After all borrows end, release only owned resources. On failure retain
 * the owner for explicit cleanup only. Zero on success, resetting the owner. */
int mu_coding_env_close(mu_coding_env_t *env);
#endif
