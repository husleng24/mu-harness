#ifndef MU_STORE_CLI_H
#define MU_STORE_CLI_H
/** @file store_cli.h
 * @brief Local text management and explicit task handoff for the reference CLI.
 */
#include "mu_store.h"
#include "context.h"
#include <signal.h>

/** @brief Add explicitly selected historical data to a fresh CLI USER envelope.
 * @param[in,out] store Locked, workspace-bound store before starting a run.
 * @param[in] parent Latest run authorized for inclusion in this task.
 * @param[in,out] task Fresh task owner; replaces its input on success only.
 * @return Zero on success. Nonzero on selection, encoding, capacity or I/O failure.
 */
int mu_cli_handoff(mu_store_t *store, size_t parent, mu_task_context_t *task);

/** @brief Inject one exact knowledge match into a fresh ephemeral USER envelope.
 * @param[in,out] store Workspace owner, locked until the task and all views end.
 * @param[in] key Explicitly authorized note key.
 * @param[in] version Current trusted applicability token.
 * @param[in,out] task Fresh task owner; input replaced only on success.
 * @return Zero for one eligible note, otherwise nonzero. Never retry or fall back.
 */
int mu_cli_recall(mu_store_t *store, const char *key, const char *version, mu_task_context_t *task);

/** Infer a single unverified file location from approved read examples.
 * @param[in,out] store Locked workspace owner retained through task cleanup.
 * @param[in] subject Object identifier for the new task.
 * @param[in] version Authorized convention shared by the examples.
 * @param[in,out] task Fresh task. Only a match changes its USER envelope.
 * @param[out] notice Static content-free diagnostic on success.
 * @return Zero for a candidate or explicit abstention. Nonzero on invalid
 * input, read or encoding failure. Discard the instance and do not dispatch.
 */
int mu_cli_experience(mu_store_t *store, const char *subject, const char *version,
                      mu_task_context_t *task, const char **notice);

/** @brief Perform one local management command without model or tool access.
 * @param[in] argc Argument count after the memory verb.
 * @param[in] argv Borrowed command arguments, serialized with all other CLI use.
 * @param[in] stop Signal flag borrowed until return; cancellation cannot undo writes.
 * @return Exit code: 0 success, 1 failure, 2 usage, 130 cancelled.
 */
int mu_memory_command(int argc, char **argv, const volatile sig_atomic_t *stop);
#endif
