#ifndef MU_KNOWLEDGE_H
#define MU_KNOWLEDGE_H

#include "mu_store.h"

/** @file mu_knowledge.h
 * @brief Explicit, text-only knowledge in a locked, workspace-bound Store.
 *
 * Open with mu_store_open and a trusted workspace. All calls are synchronous,
 * serialized, before starting a run. No callback may reenter or retain borrowed
 * arguments. No model or tool is invoked. Times are trusted Unix seconds within
 * signed 64-bit range; version is an exact application-supplied object revision,
 * never inferred from the task. One active note per key, at most 64 keys.
 */
/** Knowledge operation outcome, independent of the execution journal and Host. */
typedef enum {
    MU_KNOWLEDGE_OK,       /**< Successful operation; not independent verification. */
    MU_KNOWLEDGE_MISSING,  /**< No eligible record, including expiry or version mismatch. */
    MU_KNOWLEDGE_CONFLICT, /**< Expected collection revision is stale. */
    MU_KNOWLEDGE_INVALID,  /**< Invalid owner, request, source or bounds. */
    MU_KNOWLEDGE_FULL,     /**< Collection key quota reached; no automatic eviction. */
    MU_KNOWLEDGE_ERROR     /**< I/O, encoding or sink failure; discard partial output and inspect. */
} mu_knowledge_result_t;

/** A trusted caller accepts one statement, not a model-authored authorization.
 * Use either literal user text or an exact successful observation, never both.
 */
typedef struct {
    const char *key;        /**< Nonempty UTF-8 key, up to 128 bytes. */
    const char *version;    /**< Nonempty applicability token, up to 128 UTF-8 bytes. */
    size_t expires_at;      /**< Exclusive cutoff, zero for no time cutoff. */
    const char *text;       /**< Nonempty user text up to 8192 UTF-8 bytes, NULL for an observation. */
    size_t run;             /**< Observation source run, zero for user text. */
    size_t record;          /**< Published main observation index, zero for user text. */
} mu_knowledge_note_t;

/** Receive one JSON object (no trailing newline).
 * @param[in,out] context Caller state, borrowed through the enclosing operation.
 * @param[in] json Borrowed NUL-terminated UTF-8 text, valid for this call only.
 * @return Zero to continue. Nonzero aborts the operation with an error.
 */
typedef int (*mu_knowledge_emit_t)(void *context, const char *json);

/** @brief Explicitly upgrade a v1 store to v2, preserving the journal.
 * @param[in,out] store Workspace owner; binds this collection to its workspace and UID.
 * @return OK on durable creation at revision zero. Never implicitly upgrades on read.
 */
mu_knowledge_result_t mu_knowledge_enable(mu_store_t *store);

/** @brief Accept or replace one note, comparing the entire collection revision.
 * @param[in,out] store Enabled workspace owner; no active recall or journal.
 * @param[in] expected Revision from keys, not an individual note revision.
 * @param[in] now Acceptance time. Nonzero expires_at must be later than now.
 * @param[in] note Borrowed candidate. Observation sources must fit the same text limit.
 * @return OK advances the revision once. A stale write, missing source or invalid
 * candidate cannot overwrite an entry. After an I/O failure reopen and inspect.
 */
mu_knowledge_result_t mu_knowledge_save(mu_store_t *store, size_t expected, size_t now,
                                         const mu_knowledge_note_t *note);

/** @brief Delete an accepted note, including expired notes, not its source evidence.
 * @param[in,out] store Enabled workspace owner; no active recall or journal.
 * @param[in] expected Current collection revision, checked atomically.
 * @param[in] key Exact key to remove.
 * @return OK advances revision once, preventing stale writes from restoring the note.
 * This is logical deletion, not secure erasure or removal of external copies.
 */
mu_knowledge_result_t mu_knowledge_forget(mu_store_t *store, size_t expected, const char *key);

/** @brief Inspect collection revision and metadata for all keys, including expired ones.
 * @param[in,out] store Enabled workspace owner.
 * @param[in] emit Sink for the snapshot header then zero or more metadata objects.
 * @param[in,out] context Caller state passed to emit.
 * @return OK for a complete listing; never emits note text.
 */
mu_knowledge_result_t mu_knowledge_keys(mu_store_t *store, mu_knowledge_emit_t emit, void *context);

/** @brief Local literal substring search of eligible keys and text in key order.
 * @param[in,out] store Enabled workspace owner.
 * @param[in] version Exact object revision to include.
 * @param[in] query Nonempty literal UTF-8 substring up to 128 bytes, not SQL or a pattern.
 * @param[in] now Time of eligibility check.
 * @param[in] emit Sink for each matching note, including source metadata and text.
 * @param[in,out] context Caller state passed to emit.
 * @return OK includes a successful empty search. Failure is not an empty result.
 */
mu_knowledge_result_t mu_knowledge_find(mu_store_t *store, const char *version, const char *query,
                                        size_t now, mu_knowledge_emit_t emit, void *context);

/** @brief Select one explicitly authorized note for an ephemeral task.
 * @param[in,out] store Locked owner. After delivery begins this owner is read-only.
 * Keep it locked until the task and all derived views are discarded, then close.
 * @param[in] key Exact key, not a search pattern.
 * @param[in] version Current trusted applicability token.
 * @param[in] now Admission time; does not revoke data already sent to a model.
 * @param[in] emit Sink for one untrusted data object. Do not persist derived copies.
 * @param[in,out] context Caller state passed to emit.
 * @return OK only for a delivered note. MISSING never calls emit. On sink failure
 * discard partial data and close. Never use a note as authority or current proof.
 */
mu_knowledge_result_t mu_knowledge_recall(mu_store_t *store, const char *key, const char *version,
                                          size_t now, mu_knowledge_emit_t emit, void *context);

/** Visit accepted observations of an explicitly selected read-only tool for
 * an ephemeral task. Same locking and lifetime as mu_knowledge_recall, even
 * for an empty set. Caller applies its own experience policy before disclosure.
 * @param[in,out] store Locked workspace owner, consumed for recall until close.
 * @param[in] tool Exact registered reader name (1 to 128 UTF-8 bytes).
 * @param[in] version Exact authorized convention for the examples.
 * @param[in] now Eligibility time, as for mu_knowledge_recall.
 * @param[in] emit Sink for matching knowledge objects in key order, excluding
 * literal notes. Only linked, published main-stream successes are included.
 * @param[in,out] context Caller state passed to emit.
 * @return OK includes an empty set. On error discard all output and close.
 */
mu_knowledge_result_t mu_knowledge_examples(mu_store_t *store, const char *tool, const char *version,
                                            size_t now, mu_knowledge_emit_t emit, void *context);
#endif
