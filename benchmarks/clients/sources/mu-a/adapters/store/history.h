#ifndef MU_HISTORY_H
#define MU_HISTORY_H
#include "mu_host.h"
#include "mu_workspace_id.h"
#include "shared/receipt.h"

/** @file history.h
 * @brief Optional text history for a single workspace. Serialized access only.
 * Functions returning a string return NULL on success, a static diagnostic on
 * failure. No operation runs tools or contacts a provider. Writes may have
 * taken effect on I/O failure; reopen and inspect before any further work.
 */
typedef struct mu_history mu_history_t; /**< Exclusive application owner. */
typedef struct {
    const char *directory; /**< Private canonical directory outside checkouts. */
    const char *workspace; /**< Absolute path bound to the directory identity. */
    mu_workspace_id_t identity; /**< Expected identity checked on every open. */
} mu_history_scope_t;

/** Explicit limits at creation. Count includes requests and unpublished rows.
 * MiB limits the entire main database including indices, not rollback files.
 */
typedef struct {
    size_t sessions; /**< Maximum live and expired sessions together. */
    size_t records; /**< Maximum stored records and attempts combined. */
    size_t mib; /**< SQLite page allowance in MiB, 1 through 256. */
    size_t days; /**< Days from first USER to exclusive expiry, zero for no expiry. */
} mu_history_limits_t;

/** Check count, page and UTC deadline representability before offering a new
 * collection. Returns zero on invalid limits or an unavailable clock. */
int mu_history_limits_valid(const mu_history_limits_t *limits);

/** Revision fence. Values are returned by the collection, never inferred from
 * a path, an in-memory Run ordinal or a request ID. */
typedef struct {
    char collection[33]; /**< Random identity assigned once at creation. */
    size_t session, revision; /**< Non-reused session number and selected revision. */
} mu_history_ref_t;

/** Owned snapshot at a committed boundary. A missing terminal row means that
 * completion was not confirmed. Token counts are reported values only. */
typedef struct {
    mu_history_ref_t ref; /**< Used for reads and explicit continuation. */
    size_t turns, records; /**< Accepted USER count and published record count. */
    size_t updated, expires; /**< Last USER and expiry as UTC seconds, zero expiry means none. */
    char provider[32], model[128]; /**< Last model selection. */
    int stopped, completed; /**< Terminal diagnostic present, and clean model completion. */
    int finish; /**< Kernel reason or -1 when not delivered. */
    mu_host_error_t error; /**< Meaningful only when stopped. */
    size_t input, output, unknown; /**< Reported tokens and decisions without counts. */
} mu_history_info_t;

/** Local list row. Title is a short untrusted excerpt (empty on expiry).
 * Expired entries expose only ID/revision and deadline for deletion. */
typedef struct {
    mu_history_info_t info; /**< Selected metadata, redacted on expiry. */
    char title[257]; /**< Up to 64 Unicode scalars of the first user task. */
    int expired; /**< No access to text or derived evidence. */
} mu_history_item_t;

/** Open an existing collection, or create one exclusively with explicit limits.
 * Requires a preexisting private directory. Copies scope and borrows its strings
 * until close. No connection/lock retained between operations or idle turns.
 * On failure leaves the destination unchanged. */
const char *mu_history_open(const mu_history_scope_t *scope, const mu_history_limits_t *create,
                            mu_history_t **out);
/** Return the collection's pinned directory identity only for the same
 * canonical workspace and (if supplied) expected identity. Borrow through
 * history close. No I/O or grant. The caller must still check the actual
 * root against this identity when opening its workspace. NULL on mismatch. */
const mu_workspace_id_t *mu_history_workspace(const mu_history_t *history, const char *workspace,
                                              const mu_workspace_id_t *expected);
/** Consume the owner, even on cleanup failure. NULL succeeds. An interrupted
 * turn has no synthesized terminal diagnostic. Close the Host first. */
int mu_history_close(mu_history_t *history);
/** Last observed local save policy. Read only while idle. */
int mu_history_enabled(const mu_history_t *history);
/** Copy the explicit workspace quota from this collection. */
mu_history_limits_t mu_history_limits(const mu_history_t *history);
/** Change workspace opt-in outside a live conversation. Turning off does
 * not delete records, and is blocked while effects remain unresolved. */
const char *mu_history_set_enabled(mu_history_t *history, int enabled);
/** List newest USERs first, at most capacity sessions starting at offset.
 * Set more if another page exists. Discard output on any failure. */
const char *mu_history_list(mu_history_t *history, size_t offset, mu_history_item_t *items,
                           size_t capacity, size_t *count, int *more);
/** Get an unexpired session. Zero selects the most recent USER in the
 * collection. Failure leaves info unchanged, with no fallback to older work. */
const char *mu_history_get(mu_history_t *history, size_t session, mu_history_info_t *info);
/** Recheck a preview or a live conversation between turns. Fails if the
 * reference is stale, expired, missing or no longer enabled. The writer
 * repeats its check inside the USER transaction regardless of this result. */
const char *mu_history_check(mu_history_t *history, mu_history_ref_t ref);
/** Load counters and optionally restore a selected task's snapshots. Checks
 * workspace, revision and expiry under one lock. Never starts a writer.
 * A missing legacy receipt has known=0. Discard output on failure. */
const char *mu_history_receipt(mu_history_t *history, mu_history_ref_t ref, mu_receipt_t *out);
/** After bind, before first USER, attach a task receipt. Optional only
 * while there is no stored receipt. For an existing task load its state
 * with mu_history_receipt at the bound revision before adding any grant.
 * Remains borrowed until detached with NULL between turns, next bind, or close. */
void mu_history_track(mu_history_t *history, mu_receipt_t *receipt);
/** Commit an idle local check to the bound session and advance its revision.
 * Requires a selected receipt and an idle, current, unexpired cursor. */
const char *mu_history_save(mu_history_t *history);
/** Find the most recent turn with a published tool observation in the
 * selected unexpired revision. Return zero in turn if there is none.
 * On failure leave turn unchanged. */
const char *mu_history_last_observation(mu_history_t *history, mu_history_ref_t ref, size_t *turn);
/** Emit only earlier published steering text in source order, excluding
 * the given turn. Same lifetime and sink error contract as mu_history_read.
 * Does not expand omitted tool bodies, rules or previous attachments. */
const char *mu_history_steering(mu_history_t *history, mu_history_ref_t ref, size_t before,
    int (*emit)(void *, const char *), void *context);
/** Resolve an inclusive range of one-based durable turns to a contiguous
 * published selection. Fails on expiry, revision mismatch or missing USER.
 * Outputs are valid only on success. */
const char *mu_history_range(mu_history_t *history, mu_history_ref_t ref, size_t from, size_t through,
                             size_t *first, size_t *count);
/** Identifies a sink rejection by address. Storage errors take precedence. */
extern const char mu_history_sink_error[];
/** Choice of USER and STEERING body for a single read. Other kinds are unchanged. */
typedef enum {
    MU_HISTORY_FULL, /**< Complete original public text, including selected attachments. */
    MU_HISTORY_TASK_TEXT /**< Only the nonempty task string from each saved input envelope. */
} mu_history_view_t;

/** Visit exactly count contiguous published records starting at zero-based
 * first. Only the selected revision is readable. The sink borrows one JSON
 * object per call and returns zero to continue. A nonzero result stops the
 * visit with mu_history_sink_error if cleanup succeeds. No reentry. Discard partial
 * results on failure. USER includes the turn's model and stop diagnostic.
 * Large follow-up bodies in new collections may be stored as independent
 * zlib streams. The selected view is applied after decompression and before
 * serializing each row. TASK_TEXT requires an unambiguous envelope and never
 * includes previous rules, shell output or attachments. A malformed stream,
 * invalid UTF-8, embedded NUL or oversized USER body fails the read before
 * the affected record is passed to the sink.
 * A proposal reports actual execution evidence separately from its arguments.
 * Unpublished bodies are never included. */
const char *mu_history_read(mu_history_t *history, mu_history_ref_t ref, size_t first, size_t count,
                            mu_history_view_t view, int (*emit)(void *, const char *), void *context);

/** Bind before opening a fresh Host. A NULL ref starts a new history; a
 * selected revision appends to one. No turn is created until USER publication.
 * The descriptor borrows this owner and the pure read-only classifier through
 * Host close. Unknown tools are potential mutations. Rebind only after closing
 * the previous Host. No journal callback may be active during other history operations. */
const char *mu_history_bind(mu_history_t *history, const mu_history_ref_t *ref,
    const char *provider, const char *model, int (*is_reader)(mu_bytes_t), mu_turn_journal_t *journal);
/** Record the terminal outcome after every logged Run and release the writer
 * lock. On failure stop using this Host. Never infers external task success. */
const char *mu_history_finish(mu_history_t *history, const mu_host_result_t *result);
/** Last confirmed position for the bound conversation, queried only between
 * Runs. An empty position has session zero. Does not perform I/O. */
mu_history_info_t mu_history_position(const mu_history_t *history);

/** Oldest effect without a published success or explicit reconciliation.
 * session zero means none. Metadata remains available after content expiry. */
typedef struct {
    mu_history_ref_t ref; /**< Originating session and current revision. */
    size_t turn, request; /**< Durable turn and local request. Zero request identifies unconfirmed jobs. */
    size_t proposal; /**< Zero-based index of the corresponding published proposal. */
    int observed, published; /**< An observed error may still have effects. */
} mu_history_pending_t;
/** Read workspace-wide unresolved metadata, leaving output unchanged on
 * failure. May also be called by the turn owner between journal calls during
 * authorization, without dropping or reacquiring the writer lock. */
const char *mu_history_pending(mu_history_t *history, mu_history_pending_t *out);
/** For a non-Host operation such as a local user Shell. Reject unresolved
 * effects. Hold the same exclusive collection lock through command cleanup.
 * A successful call must be paired with mu_history_shell_end or close. */
const char *mu_history_shell_begin(mu_history_t *history);
/** Save a pending operator effect under the current shell lease. Requires
 * a live saved task. On error do not dispatch. After settlement release
 * the lease and save the observed state before accepting further work. */
const char *mu_history_reserve_local(mu_history_t *history);
/** While holding the shell lease, durably reserve one potential background
 * launch against the bound revision. Call only with a live saved task.
 * After launch, replace the reservation with observed job state and save. */
const char *mu_history_reserve_job(mu_history_t *history);
/** Release an acquired shell lock. A failure requires inspecting storage. */
const char *mu_history_shell_end(mu_history_t *history);
/** Look up the exact revision for an explicit deletion preview, including
 * expired sessions. Never reads expired content. Output only on success. */
const char *mu_history_deletion_ref(mu_history_t *history, size_t session, mu_history_ref_t *ref);
/** Only after manual reconciliation. Matches the oldest outstanding request
 * and exact revision. Neither authorizes a new request nor replays an old one. */
const char *mu_history_review(mu_history_t *history, mu_history_pending_t pending);
/** Logically delete an exact revision including attempts, records and metadata.
 * Fails if this session has unresolved effects. No physical erasure guarantee. */
const char *mu_history_delete(mu_history_t *history, mu_history_ref_t ref);
#endif
