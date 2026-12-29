#ifndef MU_CODING_RULES_H
#define MU_CODING_RULES_H
#include "workspace/snapshot.h"
#define MU_DIRECTORY_RULE_CAP 64u /**< Maximum distinct guidance sources per Run. */
typedef struct mu_rules mu_rules_t;
/** Complete-group visibility for one Run. Updated by the application only
 * between decisions. Raw observations older than first_model need a matching
 * independently displayed source. A callback may compare but never fetch. */
typedef struct {
    size_t first_model; /**< Earliest retained model request ID; SIZE_MAX for an empty suffix. */
    int complete_prefix; /**< All earlier observations are displayed verbatim. */
    const void *context; /**< Borrowed through the synchronous call. */
    /** Nonzero only if this exact source is displayed for model.
     * A NULL text is a displayed removal, distinct from empty text.
     * All arguments borrow caller storage only through the call. */
    int (*shown)(const void *context, size_t model, const char *path, const char *text);
} mu_rule_view_t;
/** Borrow root path, identity and view through close. Copy the initial root
 * rule (NULL for absent). A NULL view means append-only history.
 * No directory walk or process access. */
mu_rules_t *mu_rules_open(const char *workspace, const mu_workspace_id_t *identity, const char *root,
                          const mu_rule_view_t *view);
/** Release all versions after any staged update has been settled. */
void mu_rules_close(mu_rules_t *rules);
/** Zero-initialize a single-use update set. Entries borrow its storage until
 * settlement. Never commit updates before the entire read result fits. */
typedef struct { char *path, *text; size_t model; } mu_rule_version_t;
typedef struct {
    size_t read_prefix; /**< Requested bytes starting at offset zero, or zero for a later page. */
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
