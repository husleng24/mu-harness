#ifndef MU_RULES_H
#define MU_RULES_H
#include "local_internal.h"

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
 * Return NULL to proceed, otherwise a NUL-terminated public refusal (static
 * or in buffer). Newly observed versions are published together in the
 * refusal only after its complete JSON fits. They block the originating
 * model batch, not later decisions. Errors publish no partial updates.
 * No tool execution or approval. buffer holds MU_LOCAL_OUTPUT_CAP bytes,
 * borrowed until the next callback. The host must reserve observation space
 * before calling; a publication failure must end this instance's run. */
const char *mu_rules_check(mu_rules_t *rules, mu_local_operation_t op, const mu_request_t *request,
                           const mu_cancel_t *cancel, char *buffer);
/** Read once with space reserved for the complete set of new rules.
 * A missing target can still return guidance. A guidance error replaces
 * the result without publishing rule changes. buffer holds MU_LOCAL_OUTPUT_CAP
 * bytes borrowed until the next call. Serialized with check and close.
 * Return nonzero if no observation could be prepared. */
int mu_rules_read(mu_rules_t *rules, mu_files_t *files, const mu_request_t *request,
                  const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *output);
#endif
