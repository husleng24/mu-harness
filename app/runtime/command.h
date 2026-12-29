#ifndef MU_RESTRICTED_COMMAND_H
#define MU_RESTRICTED_COMMAND_H
#include <signal.h>
/** @file command.h
 * @brief Single-use restricted frontend. Only the operator selects the trusted deployment.
 */
/** Parse the arguments following --runtime restricted. Launch only the
 * operator-installed controller, with a fresh terminal decision per grant.
 * Borrows argv and the sticky cancellation flag until return. No local fallback.
 * Returns 0 on acknowledged completion, 2 on usage error, 130 on cancellation
 * or 1 on failure. A failed exchange never authorizes retrying publication. */
int mu_repository_command(int argc, char **argv, int tui, const volatile sig_atomic_t *cancel);
#endif
