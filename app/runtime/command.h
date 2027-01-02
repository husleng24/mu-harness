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
#ifdef MU_WITH_ISOLATED
/** Run one autonomous Flash task in the selected deployment. Borrows argv
 * and cancellation through cleanup. No implicit application or local fallback.
 * --preview-inputs reports the local selection using the same deployment
 * without credentials, inference, guest execution, verification or export.
 * A subsequent task selects its inputs again.
 * --budget-cny bounds local peak-rate accounting, not the provider invoice.
 * With that budget, --max-tokens auto fits each output reserve to the
 * remaining balance. A numeric or omitted limit stays fixed.
 * --work-seconds bounds development from before guest startup. Independent
 * verification, cleanup and review are separate. Both limits apply across
 * Runs. --requests and --steps can impose additional, nonrenewing limits.
 * With neither a price nor a request grant the controller retains 70 calls.
 * --on-model-failure supplies one authorized follow-up instruction under
 * the original lease and budget. Without it a failed decision stops work.
 * An incomplete task can still offer a separately reviewable patch.
 * Failed HTTP transfers and rejected or empty responses stop inference.
 * Unresolved usage under a cost limit prevents further actions or inference.
 * The diagnostic reports the transfer category, status (zero if unknown)
 * and attempt count, never the provider error body.
 * An explicit --verify must be nonempty. --expected requires that command
 * and fits at most MU_PROCESS_CAPTURE_CAP bytes, checked before deployment.
 * Returns the same status categories as mu_repository_command. */
int mu_isolated_command(int argc, char **argv, const volatile sig_atomic_t *cancel);
#endif
#endif
