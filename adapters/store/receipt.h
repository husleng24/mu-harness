#ifndef MU_STORE_RECEIPT_H
#define MU_STORE_RECEIPT_H
#include "mu_store.h"
#include "shared/receipt.h"

/** @file receipt.h
 * @brief Optional application extension to the single-task journal. The
 * receipt and its callbacks are borrowed until the journal is closed.
 */
/** Load a task's prior counters/evidence under the existing lock. Use a
 * zero-initialized receipt with optional snapshot callbacks. parent must
 * be the latest run, or zero only for an empty lineage. extra is a nonzero
 * explicit grant for this invocation. Call before mu_store_start with the
 * same parent. No write until the start transaction. Returns zero on success.
 * Discard the receipt and its owner on failure. */
int mu_store_fund(mu_store_t *store, size_t parent, size_t extra, mu_receipt_t *receipt);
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
