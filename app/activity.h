#ifndef MU_ACTIVITY_H
#define MU_ACTIVITY_H
#include "mu_host.h"
/** @file activity.h
 * @brief Read-only operation report for the reference application's local tools.
 */
/** Visit one finished Host result, in publication order, including prior turns.
 * Use the original main journal to recover an archived prefix. Pass NULL if
 * nothing is archived. Archived records follow the application's model and
 * local tool byte limits and are read in bounded, consecutive batches.
 * Pending diagnostics are separate from committed totals.
 * The result, journal and their backing storage stay immutable for this call.
 * No tool execution, workspace reads, history changes or implied verification.
 * @param[in] result Application-sized Host result after execution has stopped.
 * @param[in] journal Optional live, exclusively borrowed owner with read access.
 * @param[in] emit Synchronous callback. A line is borrowed for the call and
 * includes a newline. It may identify changed files. Return nonzero to continue.
 * @param[in,out] context Caller data for emit. Do not reenter or mutate inputs.
 * @return Nonzero for a complete report. On failure mark any output incomplete.
 */
int mu_activity_visit(const mu_host_result_t *result, const mu_host_journal_t *journal,
                      int (*emit)(void *context, const char *line), void *context);
/** Review the last turn's committed replacements and normal command exits.
 * Follows mu_activity_visit's input, callback and failure contracts. An
 * optional full report uses the same pass. Supply at least one output.
 * @param[in] result Finished application Host result.
 * @param[in] journal Borrowed original journal for archived records.
 * @param[in] emit Optional report callback, NULL for just a notice.
 * @param[in,out] context Caller data for emit, ignored without a callback.
 * @param[out] notice Optional pointer to static newline-terminated text for
 * a replacement without a subsequent last normal exit of zero, or incomplete
 * evidence after a known replacement. NULL text never proves verification.
 * @return Nonzero on success. Failure leaves *notice unchanged.
 */
int mu_activity_review(const mu_host_result_t *result, const mu_host_journal_t *journal,
                       int (*emit)(void *context, const char *line), void *context, const char **notice);
#endif
