#ifndef MU_RULES_H
#define MU_RULES_H
#include "local_internal.h"

/** @file rules.h
 * @brief Per-Run directory guidance, read only with workspace consent.
 */
#include "context/rules.h"
/** Read authorized rule paths from root to the proposal's parent or cwd.
 * Returns NULL if no unseen change blocks this operation, a public static
 * denial otherwise. No tool execution, approval or version advancement. */
const char *mu_rules_check(mu_rules_t *rules, mu_local_operation_t op, const mu_request_t *request,
                           const mu_cancel_t *cancel);
/** Read once with space reserved for the complete set of new rules.
 * A missing target can still return guidance. A guidance error replaces
 * the result without publishing rule changes. buffer holds MU_LOCAL_OUTPUT_CAP
 * bytes borrowed until the next call. Serialized with check and close.
 * Return nonzero if no observation could be prepared. */
int mu_rules_read(mu_rules_t *rules, mu_files_t *files, const mu_request_t *request,
                  const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *output);
#endif
