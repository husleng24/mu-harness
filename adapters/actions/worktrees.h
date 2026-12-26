#ifndef MU_WORKTREES_H
#define MU_WORKTREES_H
#include "local_tools.h"

/** @file worktrees.h
 * @brief One explicitly chosen private directory for a batch of up to two
 * detached checkouts. Serialized use. Git execution requires prior consent.
 * Detached checkouts share repository metadata and provide no sandbox.
 */
typedef struct mu_trees mu_trees_t;
/** Bind a Git root and private external directory by identity. No checkout,
 * Git invocation or implicit directory creation. Copy all inputs. NULL
 * returns a static diagnostic. Timeout is per Git command in milliseconds. */
mu_trees_t *mu_trees_open(const char *workspace, const mu_workspace_id_t *expected, const char *directory,
                          uint64_t timeout_ms, const char **error);
/** Prepare an exact approval note using authorized read-only Git inspection.
 * names are opaque child IDs. An optional single relative include path
 * selects an existing UTF-8 file. No worktree creation until explicit
 * confirmation. NULL on success. Reject incomplete or stale input. */
const char *mu_trees_plan(mu_trees_t *t, const char *const *names, size_t count, const char *include,
                          const mu_cancel_t *cancel, char *note, size_t capacity);
/** After approval, reserve both directory identities once and create this
 * child at the frozen commit. No rollback, deletion or automatic retry.
 * On success root borrows the path through close and id receives its identity.
 * On error retain the directory and inspect the reported state. */
const char *mu_trees_create(mu_trees_t *t, const char *name, const mu_cancel_t *cancel,
                            const char **root, mu_workspace_id_t *id);
/** Borrow the commit of the prepared batch until close. */
const char *mu_trees_base(const mu_trees_t *t);
/** Get escaped path-level changes for one completed checkout. Never marks
 * the main workspace verified. Ignore output if a diagnostic is returned. */
const char *mu_trees_changes(mu_trees_t *t, const char *name, const mu_cancel_t *cancel, char *text, size_t capacity);
/** Inspect a saved batch or prepare one local transfer/removal. Arguments
 * are empty, "apply ID PATH" or "remove ID". A successful preview sets
 * pending for effects. No prior preview or grant carries over to this call.
 * Use a fresh owner for management, not a live child scheduler. */
const char *mu_trees_review(mu_trees_t *t, const char *args, const mu_cancel_t *cancel,
                            char *text, size_t capacity, int *pending);
/** Consume a single operator confirmation. Recheck ownership, bytes,
 * sibling conflicts and the Git base first. On failure effects may remain.
 * If present, text contains the actual local receipt, not a success claim. */
const char *mu_trees_accept(mu_trees_t *t, mu_changes_t *changes, const mu_cancel_t *cancel,
                            char *text, size_t capacity);
/** Nonzero after an attempted but unconfirmed transfer or removal.
 * Inspect local effects before another mutation. */
int mu_trees_uncertain(const mu_trees_t *t);
/** Release command owners. NULL allowed. Nonzero retains the owner for
 * cleanup only. Never removes a worktree, file or operator receipt. */
int mu_trees_close(mu_trees_t *t);
#endif
