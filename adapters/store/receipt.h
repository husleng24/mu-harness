#ifndef MU_STORE_RECEIPT_H
#define MU_STORE_RECEIPT_H
#include "mu_store.h"
#include "shared/receipt.h"

/** @file receipt.h
 * @brief Optional application extension to the single-task journal. The
 * receipt and its callbacks are borrowed until the journal is closed.
 */
/** Create a new journal for one disposable candidate. Same ownership and
 * directory rules as mu_store_open_checked, but identity is required and an
 * existing database is an error. After a run starts only management opens
 * are possible, even with the original identity. Close with mu_store_close.
 * Zero on success. The caller must enforce isolation, including keeping this
 * directory outside candidate access. Creation grants no execution rights. */
int mu_store_create_disposable(const char *directory, const char *workspace,
                               const mu_workspace_id_t *identity, mu_store_t **store);
/** Load a task's prior counters/evidence under the existing lock. Use a
 * zero-initialized receipt with optional snapshot callbacks. parent must
 * be the latest run, or zero only for an empty lineage. extra is a nonzero
 * explicit grant for this invocation. Call before mu_store_start with the
 * same parent. No write until the start transaction. Returns zero on success.
 * The trusted application must keep the receipt private. Only the action
 * adapter may report a confined failure for the current main request. Its
 * publication on a disposable owner records operation=confined, never
 * success or manual review. Ordinary owners reject such claims.
 * Discard the receipt and its owner on failure. */
int mu_store_fund(mu_store_t *store, size_t parent, size_t extra, mu_receipt_t *receipt);
/** Which evidence a trusted adapter can supply for a failed action. */
typedef enum {
    MU_STORE_EFFECT, /**< Ordinary effect, including any unrecognized tool. */
    MU_STORE_CHECK,  /**< Only a check routed to the trusted isolated supervisor. */
    MU_STORE_EDIT    /**< Only the native exact edit operation. */
} mu_store_effect_t;

/** Start as in mu_store_start_classified. Both classifiers follow its purity,
 * lifetime and exact-name contract. A non-NULL classify requires a funded,
 * non-disposable owner. Classification alone cannot settle an effect.
 * The trusted adapter must supply the matching checked_request or
 * conflict_request before OBSERVED. Only exact publication records
 * operation=checked or operation=conflict. Neither grant survives handoff. */
int mu_store_start_task(mu_store_t *store, size_t parent, const char *goal,
    int (*is_reader)(mu_bytes_t), mu_store_effect_t (*classify)(mu_bytes_t),
    mu_host_journal_t *journal, size_t *run);
/** Inspect a nonempty CLI lineage without funding or writing it. Caller
 * holds a checked workspace lock. No retained pointers. Returns zero on
 * success, including legacy journals with no receipt (known=0). */
int mu_store_receipt(mu_store_t *store, mu_receipt_t *receipt);
/** Record operator reconciliation of orphaned resources on a management
 * connection only. Requires the current latest run, never signals a PID or
 * certifies a successful exit. Returns zero only after a successful write. */
int mu_store_review_jobs(mu_store_t *store, size_t latest);
/** Checkpoint the current task receipt between explicit local operations
 * during an active CLI run. Returns zero on commit; abort the run on error. */
int mu_store_checkpoint(mu_store_t *store);
#endif
