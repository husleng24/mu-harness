#ifndef MU_RULES_H
#define MU_RULES_H
#include "local_tools.h"

/** @file rules.h
 * @brief Per-Run directory guidance, read only with workspace consent.
 */
typedef struct mu_rules mu_rules_t;
/** Borrow the workspace and identity through close. Copy the root already sent
 * with USER, NULL for absent. No directory walk here. NULL on resource failure. */
mu_rules_t *mu_rules_open(const char *workspace, const mu_workspace_id_t *identity, const char *root);
/** Release all rule versions. NULL accepted. */
void mu_rules_close(mu_rules_t *rules);
/** Read authorized rule paths from root to the proposal's parent or cwd.
 * Returns NULL if no unseen change blocks this operation, a public static
 * denial otherwise. No tool execution, approval or version advancement. */
const char *mu_rules_check(mu_rules_t *rules, mu_local_operation_t op, const mu_request_t *request,
                           const mu_cancel_t *cancel);
/** Add newly observed rule versions to an internal read_file JSON object,
 * including a missing target. On error replace output with a diagnostic
 * and leave all versions unchanged. buffer provides MU_LOCAL_OUTPUT_CAP
 * bytes borrowed until the next call. Serialized with check and close. */
void mu_rules_read(mu_rules_t *rules, const mu_request_t *request, const mu_cancel_t *cancel,
                   char *buffer, mu_tool_output_t *output);
#endif
