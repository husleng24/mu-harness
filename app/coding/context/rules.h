#ifndef MU_CODING_RULES_H
#define MU_CODING_RULES_H
#include "workspace/snapshot.h"
#define MU_DIRECTORY_RULE_CAP 64u /**< Maximum distinct guidance sources per Run. */
typedef struct mu_rules mu_rules_t;
/** Borrow root path and identity through close. Copy the initial root rule
 * (NULL for absent). No directory walk or process access. */
mu_rules_t *mu_rules_open(const char *workspace, const mu_workspace_id_t *identity, const char *root);
/** Release all versions after any staged update has been settled. */
void mu_rules_close(mu_rules_t *rules);
/** Zero-initialize a single-use update set. Entries borrow its storage until
 * settlement. Never commit updates before the entire read result fits. */
typedef struct { char *path, *text; size_t model; } mu_rule_version_t;
typedef struct {
    size_t count, additions, bytes, fresh;
    mu_rule_version_t list[MU_DIRECTORY_RULE_CAP];
} mu_rule_updates_t;
/** Check a relative file or command directory against the current guidance.
 * With NULL updates this is a guard only. Otherwise stage changes for this
 * decision and call mu_rules_settle once even on failure. */
const char *mu_rules_inspect(mu_rules_t *rules, const char *target, int command, size_t model,
    const mu_cancel_t *cancel, mu_rule_updates_t *updates);
/** Install the complete staged set if published to the action result, or
 * discard it. Neither case commits a Host observation. */
void mu_rules_settle(mu_rules_t *rules, mu_rule_updates_t *updates, int publish);
#endif
