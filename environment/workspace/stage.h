#ifndef MU_STAGE_H
#define MU_STAGE_H
#include "mu_cancel.h"
#include "mu_workspace_id.h"

/** @file stage.h
 * @brief Private, flat single-output stage. No verification oracle, delivery
 * directory or publication authority is part of the stage. Serialize access.
 */
typedef struct mu_stage mu_stage_t;
/** Nonzero for a 1..255 byte non-hidden ASCII leaf containing only letters,
 * digits, dots, underscores or hyphens. Does not check the filesystem. */
int mu_stage_leaf(const char *name);
/** Require a private 0700 directory with known identity, at most 64 regular
 * single-link user-owned inputs totaling <=256 KiB and an absent output leaf
 * other than AGENTS.md. Pin the directory and complete input snapshots.
 * Only the experimental Darwin restricted backend is supported. Callers
 * exclude competing writers and moves; the lease is cooperative. No child
 * or write on open. Returns an owner or NULL with a static diagnostic. */
mu_stage_t *mu_stage_open(const char *workspace, const mu_workspace_id_t *id, const char *output,
                          const mu_cancel_t *cancel, const char **error);
/** Nonzero for the exact admitted root path and identity, without I/O. */
int mu_stage_matches(const mu_stage_t *stage, const char *workspace, const mu_workspace_id_t *identity);
/** Borrow the only writable leaf through stage close. */
const char *mu_stage_output(const mu_stage_t *stage);
/** Compare all input identities, metadata and contents to the pinned set.
 * NULL on success, static diagnostic on drift, cancellation or I/O failure.
 * Does not certify output contents. */
const char *mu_stage_check(mu_stage_t *stage, const mu_cancel_t *cancel);
/** Release after closing all borrowers. NULL succeeds. Retain the owner for
 * cleanup only on nonzero return. Does not remove files. */
int mu_stage_close(mu_stage_t *stage);
#endif
