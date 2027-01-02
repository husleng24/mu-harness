#ifndef MU_RECEIPT_H
#define MU_RECEIPT_H
#include "mu_bytes.h"
#include <stddef.h>

/** @file receipt.h
 * @brief Explicit task allowance and optional application evidence. Serialized
 * access by the task owner only, including while handling a journal entry.
 */
#define MU_RECEIPT_CAP 1048576u /**< Maximum bytes in one optional evidence snapshot. */
/** Counts for one task across model instances. Jobs and children borrow
 * reservations until settlement. A limit of zero identifies an offline task. */
typedef struct {
    size_t granted, charged, held; /**< Authorized total, spent, reserved (all in model dispatches). */
    size_t http; /**< Known lower bound on HTTP attempts, independent of dispatches. */
} mu_budget_t;
/** Unallocated dispatches. Corrupt/overcommitted states fail closed. */
static inline size_t mu_budget_left(mu_budget_t b)
{
    return b.charged <= b.granted && b.held <= b.granted - b.charged ? b.granted - b.charged - b.held : 0;
}
/** Add a user-confirmed amount only. Returns zero without change on overflow. */
static inline int mu_budget_add(mu_budget_t *b, size_t n)
{
    if (!n || n > (size_t)-1 - b->granted) return 0;
    b->granted += n;
    return 1;
}
/** Local receipt. The journal calls save only for explicitly selected file
 * snapshots. The owner supplies restore to inspect or resume the saved copy.
 * Both callbacks are synchronous, have no external effects and return zero
 * on success. save returns owned bytes freed by free() or an empty span for
 * a capacity gap. restore consumes a borrowed span; discard owner on error. */
typedef struct {
    mu_budget_t budget; /**< Per-task pool. */
    void *context; /**< Application report, borrowed through last write. */
    int (*save)(void *, unsigned char **data, size_t *size);
    int (*restore)(void *, mu_bytes_t data);
    int known, gap, uncertain; /**< Stored counters present, missing evidence, possible effects. */
    size_t planning; /**< Nonzero revision requires read-only continuation. Never conveys approval. */
    int service_live; /**< Volatile status, never reconnect from it. */
    char service[128]; /**< Volatile local service status without arguments. */
    size_t live; /**< Resources awaiting a confirmed stop. Never a PID. */
    char resources[4096]; /**< Local process metadata only. No input, command or logs. */
    size_t local_run, local_request; /**< Unconfirmed effect. Run zero denotes a local operator transfer recorded as a resource. */
    int native; /**< Immutable native-session policy, never restored from a journal. */
    size_t confined_request; /**< Volatile one-shot evidence. Only the trusted action adapter may set
        this after a confirmed confined failure, including a settled native repository
        timeout or signal. Never set from observation text, load or replay. */
    size_t checked_request; /**< Volatile one-shot evidence from the trusted action adapter only.
        Set before OBSERVED for a normally exited, failed check after verified isolation and
        cleanup. Neither a command name nor the observation is evidence. Never restored. */
    size_t edit_attempt; /**< Request eligible for exact edit evidence. Set by the journal at
        attempt or the volatile owner at approval. Does not prove execution or grant authority. */
    size_t conflict_request; /**< Volatile native edit conflict detected before publication,
        with complete target cleanup. Only the file adapter may attest this request. */
    size_t missing_request; /**< Exact edit stopped before matching because the inspected
        leaf was absent. Attested by the file adapter only after complete cleanup. */
} mu_receipt_t;

/** Which failure evidence the owner admits for an effectful action. */
typedef enum {
    MU_RECEIPT_EFFECT, /**< Ordinary effect, including any unrecognized tool. */
    MU_RECEIPT_CHECK, /**< Check routed to the trusted isolated supervisor. */
    MU_RECEIPT_EDIT, /**< Exact edit with matching enforced before publication. */
    MU_RECEIPT_PROCESS /**< Foreground command. Its execution environment determines the proof. */
} mu_receipt_effect_t;

/** Clear transient evidence on a new attempt or change of owner. */
static inline void mu_receipt_reset_attempt(mu_receipt_t *r)
{
    r->confined_request = r->checked_request = r->missing_request = 0;
    r->edit_attempt = r->conflict_request = 0;
}

/** Start collecting evidence for this request. The owner retains the original
 * classification through publication. No adapter claim survives this call. */
static inline void mu_receipt_prepare(mu_receipt_t *r, size_t request, mu_receipt_effect_t effect)
{
    mu_receipt_reset_attempt(r);
    if (effect == MU_RECEIPT_EDIT) r->edit_attempt = request;
}

/** Count all transient claims, including stale or contradictory ones. */
static inline int mu_receipt_claims(const mu_receipt_t *r)
{
    return !!r->checked_request + !!r->conflict_request + !!r->missing_request + !!r->confined_request;
}

/** Return the static name of a uniquely attested failure for the owner's
 * request, or NULL. Disposable repositories require confinement even on
 * normal exit. This only matches evidence. The owner must also confirm
 * publication of the corresponding failed observation before settlement. */
static inline const char *mu_receipt_failure(const mu_receipt_t *r, size_t request,
                                            mu_receipt_effect_t effect, int disposable)
{
    if (!request || mu_receipt_claims(r) != 1) return NULL;
    if (effect == MU_RECEIPT_EDIT && request == r->edit_attempt) {
        if (request == r->conflict_request) return "conflict";
        if (request == r->missing_request) return "missing";
    }
    if (disposable)
        return effect == MU_RECEIPT_PROCESS && request == r->confined_request ? "confined" : NULL;
    if (effect == MU_RECEIPT_CHECK && request == r->checked_request) return "checked";
    return NULL;
}
#endif
