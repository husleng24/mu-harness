#ifndef MU_TASK_RESOURCES_H
#define MU_TASK_RESOURCES_H
#include "task.h"

/** @file task_resources.h
 * @brief Local coding resources owned by one application task, not by the Host.
 */
/** Zero-initialize, never copy a live owner, and serialize access. A one-shot
 * task embeds this owner; the workbench keeps it across ordinary turns. The
 * workspace, service configuration and deadline stay fixed until close. */
typedef struct {
    mu_changes_t *changes; /**< May be transferred from an accepted resume preview. */
    mu_jobs_t *jobs; /**< Task logs with exec; background control only when enabled. */
    mu_mcp_t *mcp; /**< Optional service configuration, not launch authority. */
} mu_task_resources_t;

/** Validate repository authority and the manifest deadline before copying
 * inputs. Task open independently verifies the bound lease and workspace. */
int mu_task_repository_compatible(const mu_task_options_t *options, int full_build);
/** Return a static diagnostic for one-shot options, or NULL for a turn.
 * Check before funding a conversation, allocating resources or binding history. */
const char *mu_task_turn_restriction(const mu_task_options_t *options);

/** Internal one-shot admission for Submission. As mu_task_open, optionally
 * bind the fresh decision descriptor used by mu_task_run. No external
 * resolver. Borrow the descriptor at a stable address through task close. */
mu_context_result_t mu_task_open_bound(const mu_task_options_t *options,
    const mu_host_config_t *config, mu_decision_memory_t *memory, mu_task_t **task, const char **error);

/** Prepare missing resources for the selected workspace, without starting
 * processes. Requires read consent. Without exec the returned scope exposes
 * neither logs, jobs nor MCP, even if already owned. Retaining foreground
 * logs across turns does not enable background actions. The owner can
 * enable those before the first Run. Without options->jobs a background
 * service is not lent, including its logs. External resources supplied in
 * options->scope are borrowed, never adopted or upgraded. The output may alias
 * options->scope and borrows both owners through successful adapter close.
 * Call only between Runs. The application must restrict plan options before
 * binding the scope for a Run; binding itself does not authorize actions.
 * @return NULL on success or a static error; no changes on failure. */
const char *mu_task_resources_bind(mu_task_resources_t *resources, const mu_task_options_t *options,
    const mu_workspace_id_t *identity, mu_local_scope_t *scope);

/** Start and discover a previously approved service between Runs. Requires
 * execution consent and exclusive use of the service and change report. The
 * program can have effects even if discovery fails. No receipt access until
 * the caller joins any worker and samples the owners. No implicit retry. */
const char *mu_task_resources_start(const mu_local_scope_t *scope, const mu_cancel_t *cancel);

/** Sample both borrowed services into an optional task receipt, without
 * commands or log contents. NULL handles are allowed. Return zero on success;
 * leave the receipt unchanged on failure. */
int mu_task_resources_record(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt);
/** Stop both borrowed services, even if one fails, then sample as above.
 * Retain job results and logs for local inspection. Nonzero means
 * cleanup or status was not confirmed; retain the owners and do not resume. */
int mu_task_resources_stop(mu_mcp_t *mcp, mu_jobs_t *jobs, mu_receipt_t *receipt);
/** After all borrows end, release only owned resources. On failure retain
 * the owner for explicit cleanup only. Zero on success, resetting the owner. */
int mu_task_resources_close(mu_task_resources_t *resources);
#endif
