#ifndef MU_AGENTS_H
#define MU_AGENTS_H
#include "task.h"

/** @file agents.h
 * @brief One-level task batches. The caller drives only the parent Host.
 * Waiting threads own isolated child instances; only the submitting thread
 * may operate the approval channel or update the parent receipt.
 */
#define MU_AGENT_PREVIEW 32768u /**< Maximum local batch preview in bytes, including NUL. */
typedef struct {
    mu_model_adapter_t adapter; /**< A fresh descriptor for one child only. */
    void *owner; /**< Optional provider state, never shared across children. */
    size_t (*attempts)(void *owner); /**< Optional HTTP count after completion. */
    void (*release)(void *owner); /**< Release after closing the child Host. */
} mu_agent_model_t;
/** Construct a child adapter without dispatch. Called serially on a worker thread.
 * On failure return a static error and retain nothing. On success return
 * NULL. The options and their strings live through model release. */
typedef const char *(*mu_agent_factory_t)(const mu_task_options_t *options, mu_agent_model_t *model);
/** Production factory when model providers are built. The child receives
 * its own provider configuration, request limit and transport diagnostics. */
const char *mu_agent_provider_open(const mu_task_options_t *options, mu_agent_model_t *model);
/** Resolve the optional local request measurement for an already selected
 * main adapter. Returns NULL when unsupported. No credentials or I/O. */
mu_model_measure_fn mu_agent_provider_measurement(const mu_model_adapter_t *model);
/** Synchronous frontend approval for one batch or one child action.
 * Arguments, including the escaped scope note, are borrowed for this call.
 * The frontend must display both the note and the complete action. */
typedef mu_host_authorization_t (*mu_agent_review_t)(void *context, const char *note, const mu_request_t *request);
/** Create one or two waiting slots outside a Host callback. Options are
 * copied. Their strings, workspace, receipt and factory remain valid through
 * close. No model creation or external work until approval. NULL on failure. */
mu_delegation_t *mu_agents_open(const mu_task_options_t *options, const mu_workspace_id_t *workspace,
                                mu_agent_factory_t factory, mu_agent_review_t review, const char **error);
/** Bind one serialized parent Run. Installs a shared allowance check for
 * main and auxiliary model dispatch. A durable journal charges at ATTEMPT;
 * volatile Runs charge at admission. Borrows config contexts through end. */
void mu_agents_begin(mu_delegation_t *queue, mu_host_config_t *config, int durable);
/** Release an unsubmitted grant after cancellation, then drop Run borrows.
 * Call only after the parent Host returns, before receipt finalization. */
void mu_agents_end(mu_delegation_t *queue);
/** Parent authorization only, after local validation and effect checks.
 * Requires the queue's own fresh approval before reserving any credit. */
mu_host_authorization_t mu_agents_authorize(mu_delegation_t *queue, const mu_request_t *request);
/** Latest local batch report including late or partial results. Borrow
 * only while idle, until next batch or close. NULL before first dispatch. */
const char *mu_agents_report(const mu_delegation_t *queue);
/** Join idle workers then release resources. Returns nonzero if a retained
 * child could not be closed. Never removes working trees. NULL allowed. */
int mu_agents_close(mu_delegation_t *queue);
#endif
