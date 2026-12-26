#ifndef MU_WORKSPACE_H
#define MU_WORKSPACE_H
#include "local_tools.h"
/** @file workspace.h
 * @brief Bounded workspace reads on Linux and macOS without an agent/tool request.
 */
#define MU_WORKSPACE_MATCH_LIMIT 128u /**< Maximum matches in one discovery result. */
#include "workspace/snapshot.h"
/** A single directory listing. Do not move the owner while using its entries. */
typedef struct {
    size_t count; /**< Number of available entries, possibly zero. */
    int partial; /**< Scan or result limits, or entries that could not be inspected. */
    const char *entries[MU_WORKSPACE_MATCH_LIMIT]; /**< Borrow storage until the next call. */
    char storage[MU_LOCAL_OUTPUT_CAP]; /**< NUL-terminated relative UTF-8 paths, unsafe for raw terminal output. */
} mu_workspace_paths_t;
/** List literal prefix matches in byte order of the original directory names.
 * Prefix is a relative UTF-8 path fragment, possibly empty or ending with /.
 * Asterisk is literal. Directory results end with /. Uses find_paths metadata
 * checks and scan budget. No file contents, hidden paths, links or special
 * files are read. If supplied, expected must match the opened root directory.
 * All other arguments are non-NULL, disjoint and borrowed for this call.
 * @param[in] workspace Authorized absolute root.
 * @param[in] expected Optional required root identity.
 * @param[in] prefix Relative directory and final name prefix.
 * @param[in] cancel Cooperative cancellation descriptor.
 * @param[out] paths Owns the returned entries until reuse.
 * @return NULL on success (check partial), otherwise a static diagnostic
 * with zero entries. Cancellation discards all matches.
 */
const char *mu_workspace_complete(const char *workspace, const mu_workspace_id_t *expected, const char *prefix,
    const mu_cancel_t *cancel, mu_workspace_paths_t *paths);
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
