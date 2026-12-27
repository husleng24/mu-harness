#ifndef MU_STORE_CLI_H
#define MU_STORE_CLI_H
/** @file store_cli.h
 * @brief Local text management for the reference CLI.
 */
#include "mu_store.h"
#include "context.h"
#include <signal.h>

/** @brief Perform one local management command without model or tool access.
 * @param[in] argc Argument count after the memory verb.
 * @param[in] argv Borrowed command arguments, serialized with all other CLI use.
 * @param[in] stop Signal flag borrowed until return; cancellation cannot undo writes.
 * @return Exit code: 0 success, 1 failure, 2 usage, 130 cancelled.
 */
int mu_memory_command(int argc, char **argv, const volatile sig_atomic_t *stop);
#endif
