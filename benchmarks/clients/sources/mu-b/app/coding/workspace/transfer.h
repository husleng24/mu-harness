#ifndef MU_TRANSFER_H
#define MU_TRANSFER_H
#include "changes.h"

/** Install a locally reviewed UTF-8 change, with the same conditional publication
 * and cancellation semantics as mu_environment_replace. The caller supplies
 * the previously inspected preimage (NULL for absent), authorized replacement,
 * and storage for MU_LOCAL_OUTPUT_CAP bytes. Serialize access. Optionally
 * record the inspected version and actual effect in the task report.
 * @return Zero on success. Inspect the NUL-terminated JSON receipt even on
 * failure. An empty receipt means reporting failed; do not infer rollback. */
int mu_workspace_transfer(mu_environment_t *env, const char *path, const char *before,
    const char *after, const mu_cancel_t *cancel, mu_changes_t *changes, char receipt[MU_LOCAL_OUTPUT_CAP]);
#endif
