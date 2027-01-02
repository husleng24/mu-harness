#ifndef MU_STORE_H
#define MU_STORE_H

#include "mu_session.h"
#include "mu_workspace_id.h"

/** @file mu_store.h
 * @brief Opt-in SQLite journal for one local, text-only task lineage.
 * Single owner, serialized calls, no concurrent or reentrant use. Payloads are
 * NUL-free UTF-8. No credentials or private protocol state belong in this API.
 * Every operation returns zero on success, nonzero on failure. An I/O error
 * never proves absence of effects; stop, close and inspect rather than retry.
 */
#define MU_STORE_TEXT_LIMIT 262144u /**< Maximum bytes in a journal text payload, including a complete USER. */
typedef struct mu_store mu_store_t; /**< Opaque owner, including the nonblocking directory lock. */

/** @brief Lock and validate a private directory and its versioned database.
 * @param[in] directory Existing canonical absolute 0700 directory outside checkouts.
 * @param[in] workspace Absolute workspace for runs; NULL for local management only.
 * @param[in] create Nonzero permits initial creation only with a workspace.
 * @param[out] store Empty destination. On success close exactly once after use.
 * @return Failure on unsafe paths, scope mismatch, lock, version, size or I/O errors.
 * Opening may recover a hot journal, never executes an interrupted request.
 * A disposable run cannot be reopened with a workspace, even the original.
 * Use NULL for management (inspection, export, review or deletion) only.
 * A v2 knowledge collection also checks its bound UID and workspace on open.
 * Newly created journals use v1; only explicit mu_knowledge_enable upgrades them.
 */
int mu_store_open(const char *directory, const char *workspace, int create, mu_store_t **store);
/** Same contract as mu_store_open. If expected is non-NULL, workspace is
 * required. Its resolved directory must have that device and inode when
 * establishing the Store scope, before opening or creating the database.
 * The check uses the same metadata as the stored scope. The identity is
 * borrowed for this call only. A mismatch retains no owner.
 * @param[in] directory Private journal directory as for mu_store_open.
 * @param[in] workspace Workspace or NULL for management.
 * @param[in] expected Optional required identity of the workspace root.
 * @param[in] create Allow initial creation for a bound workspace.
 * @param[out] store Destination for the locked owner on success.
 * @return Zero on success. Nonzero for scope, locking or storage failures.
 */
int mu_store_open_checked(const char *directory, const char *workspace, const mu_workspace_id_t *expected,
                          int create, mu_store_t **store);

/** @brief Start a new run, never resume an old instance. One start per owner.
 * A lineage carrying application task state requires its owner to bind
 * the previous state and grant with mu_store_fund before starting. A plain
 * journal writer can continue only a lineage with no such state.
 * @param[in,out] store Locked workspace owner; retain through journal use.
 * @param[in] parent Zero for a new lineage or the latest explicitly selected run.
 * @param[in] goal Current task description before adding any historical data.
 * @param[in] read_only_tool Trusted registered read-only name, or NULL. All other
 * actions are treated as potentially mutating and blocked on unresolved effects.
 * @param[out] journal Main Host journal; writes end at finish. Its read callback
 * remains usable until close or an explicit disposable continuation, which
 * invalidates the previous journal. After a failed write, published records are
 * readable only for diagnosis after finish and only if an unresolved effect
 * blocked the attempt and its transaction rolled back. Keep read enabled
 * for hot reclamation or set it to NULL before starting to retain all records.
 * @param[out] run New persistent ID on success. Goal and tool name are copied.
 * @return Failure leaves outputs unchanged. Never continue after a failed write.
 */
int mu_store_start(mu_store_t *store, size_t parent, const char *goal, const char *read_only_tool,
                   mu_host_journal_t *journal, size_t *run);

/** Start a run as in mu_store_start, using the trusted tool collection's
 * read-only classification instead of one name. Called synchronously just
 * before an authorized action attempt. The classifier must be pure, callable
 * through finish/close and return 1 only for known, strictly read-only tools.
 * The exact name is borrowed for this call only. NULL or any other result
 * treats the action as a possible effect. Classification never authorizes
 * execution or resolves earlier effects. No classifier is persisted.
 * @param[in,out] store Locked workspace owner through finish and close.
 * @param[in] parent Zero for a new chain or the latest explicitly selected run.
 * @param[in] goal Task description to copy before attaching history.
 * @param[in] is_reader Optional pure classifier for the registered tools.
 * @param[out] journal Writer and reader with the lifetime of mu_store_start.
 * @param[out] run Persistent run identity on success.
 * @return Zero on success. Failure leaves outputs unchanged.
 */
int mu_store_start_classified(mu_store_t *store, size_t parent, const char *goal,
    int (*is_reader)(mu_bytes_t name), mu_host_journal_t *journal, size_t *run);

/** @brief Publish a terminal diagnostic after all Hosts have stopped.
 * @param[in,out] store Active run owner. Ends journal writes even on failure.
 * @param[in] result Outcome borrowed for this call; not proof of task success.
 * @return Nonzero if not durably recorded. Close the owner in either case,
 * except for an explicitly continued disposable owner after a successful write.
 */
int mu_store_finish(mu_store_t *store, const mu_session_result_t *result);

/** Facts about the oldest main-stream effect still requiring reconciliation.
 * A recorded result can be unpublished or a published tool failure. Neither
 * state establishes that the operation had no effects. */
typedef struct {
    size_t run; /**< Original persistent run ID, zero when no review is needed. */
    size_t request; /**< Original action request for mu_store_review. */
    size_t blocked_request; /**< Current owner's request blocked before execution, or zero. */
    int observed; /**< A matching observation was saved. */
    int published; /**< That observation was published but did not establish success. */
} mu_store_pending_t;

/** Query review metadata without bodies, mutations or replay. Use a management
 * owner or a workspace owner outside an active run. After mu_store_finish
 * reports a policy block, this read-only diagnostic is still allowed if the
 * transaction rolled back. It never makes a failed owner reusable.
 * @param[in,out] store Locked owner. No running Host or active transaction.
 * @param[out] pending Complete metadata on success, unchanged on failure.
 * @return Zero on a successful query, including an empty result.
 */
int mu_store_pending(mu_store_t *store, mu_store_pending_t *pending);

/** Text views. Every delivered item is one JSON object without a trailing LF. */
typedef enum {
    MU_STORE_INSPECT,  /**< Run summaries and attempt states; no payloads. */
    MU_STORE_EXPORT,   /**< All journal records including unaccepted evidence, not knowledge notes. */
    MU_STORE_HANDOFF,  /**< Original/current goals, latest group, summary and open effects. */
    MU_STORE_ARTIFACT  /**< One captured observation, addressed by main record index. */
} mu_store_view_t;

/** @brief Stream text without transferring ownership. No Host may be running.
 * @param[in,out] store Locked owner. HANDOFF requires a matching workspace.
 * @param[in] view Selects the data disclosed. No model calls or automatic recall.
 * @param[in] run Latest parent for HANDOFF, source for ARTIFACT, otherwise zero.
 * @param[in] record Observation index for ARTIFACT, otherwise zero.
 * @param[in] emit Synchronous sink; receives context and borrowed NUL-terminated
 * JSON. Return nonzero to stop with failure. Do not reenter the store.
 * @param[in,out] context Caller state passed unchanged to emit.
 * @return Nonzero on invalid selection, read or sink failure. Discard partial output.
 */
int mu_store_visit(mu_store_t *store, mu_store_view_t view, size_t run, size_t record,
                   int (*emit)(void *context, const char *json), void *context);

/** @brief Record an operator's explicit reconciliation, not a new approval.
 * @param[in,out] store Management owner without an active run.
 * @param[in] run Exact source run; must have an unresolved action.
 * @param[in] request Exact unresolved tool request, not a model action ID.
 * @return Failure if no exact match or the durable update failed.
 */
int mu_store_review(mu_store_t *store, size_t run, size_t request);

/** @brief Logically remove the entire lineage, including derived copies.
 * The transaction also revokes observation-backed notes and advances the v2
 * collection revision. Independent user notes and scope metadata remain.
 * @param[in,out] store Management owner. No secure media erasure guarantee.
 * @param[in] latest Expected latest run; stale IDs cannot delete later runs.
 * @return Failure if no match or transaction could not be confirmed.
 */
int mu_store_delete(mu_store_t *store, size_t latest);

/** @brief Release the owner, without synthesizing a terminal outcome.
 * @param[in,out] store Owner or NULL. Consumed even if close fails.
 * @return Nonzero on cleanup error; do not use the prior handle again.
 */
int mu_store_close(mu_store_t *store);
#endif
