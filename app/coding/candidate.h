#ifndef MU_CANDIDATE_H
#define MU_CANDIDATE_H
#include "environment.h"
#include "shared/local_limits.h"
typedef struct mu_candidate mu_candidate_t;

/** @file candidate.h
 * @brief One serialized, private staging directory and an optional, separate
 * create-only delivery. All reads, execution and delivery require external
 * consent. Neither the staging directory nor a successful check is a grant.
 */
/** Explicit one-shot settings. A NULL output selects ordinary execution. */
typedef struct {
    const char *output; /**< New, non-hidden ASCII leaf in the candidate. */
    const char *destination; /**< Optional existing absolute delivery directory. */
    const char *reference; /**< Local UTF-8 oracle leaf there, required with destination. */
} mu_candidate_config_t;

/** Validate the explicit selection's name and delivery syntax without I/O.
 * A nonzero result permits embedding output as a literal ASCII JSON string,
 * not execution, file access or any assumption of platform support. */
int mu_candidate_valid(const mu_candidate_config_t *config);
/** Pin a private 0700 staging root, initially absent output, and up to 64
 * owner-controlled single-link regular inputs totaling at most MU_LOCAL_FILE_CAP
 * bytes. Names are 1..255 ASCII letters, digits, '_', '-' or '.', without a
 * leading dot. Do not use AGENTS.md as the output. Paths must be absolute
 * and free of links, empty and dot components; the output path must fit
 * 1023 bytes. Pin a separate local reference (at most 16 KiB of NUL-free
 * UTF-8) if requested. Compare complete bytes, not timestamps alone.
 * All parameters are non-NULL and borrowed for the call; id is the approved
 * workspace identity. No writes, process launch or unrestricted fallback.
 * Requires the experimental Darwin backend. The
 * caller must exclude other writers and directory moves in the private stage
 * for its lifetime. External destination creation is safe against competing
 * creation of the same name; directory owners must serialize moves. No
 * protection against a compromised OS, host or hostile same-UID peers.
 * @return Owned handle with copied paths, or NULL and a static diagnostic.
 */
mu_candidate_t *mu_candidate_open(const char *workspace, const mu_workspace_id_t *id,
    const mu_candidate_config_t *config, const mu_cancel_t *cancel, const char **error);
/** Borrow only the admitted execution stage through close, never the
 * private comparison or delivery configuration. */
mu_stage_t *mu_candidate_stage(mu_candidate_t *candidate);
/** Borrow the validated sole writable name until close. */
const char *mu_candidate_output(const mu_candidate_t *candidate);
/** Recheck the stage against the initial input set, contents, identities and
 * metadata. The sole writable name may be absent or a bounded single-link
 * regular file. NULL on success, otherwise a static diagnostic. This does not
 * certify the output or publish anything. All calls require a non-NULL cancel. */
const char *mu_candidate_check(mu_candidate_t *candidate, const mu_cancel_t *cancel);
/** After a successful Run, compare the current output to the fixed reference
 * and prepare a complete, escaped local publication preview. A fresh call
 * invalidates any earlier preview. NULL on success, static diagnostic on
 * failure (ignore the buffer). Supply caller-owned text storage, including
 * space for NUL; 96 KiB suffices. No delivery and no model disclosure. */
const char *mu_candidate_review(mu_candidate_t *candidate, const mu_cancel_t *cancel,
    char *text, size_t capacity);
/** Consume a separately confirmed preview once, rechecking inputs, candidate,
 * target and reference. Exclusively create the selected file and verify the
 * delivered snapshot independently. Returns NULL or a static diagnostic.
 * Supply at least MU_LOCAL_OUTPUT_CAP+1 bytes. Nonempty text is the actual
 * mutation receipt (untrusted UTF-8 JSON), including on post-creation failure;
 * never infer rollback.
 * After an attempt, close the owner. No retry, automatic removal or overwrite. */
const char *mu_candidate_accept(mu_candidate_t *candidate, const mu_cancel_t *cancel,
    char *text, size_t capacity);
/** Close after all borrows. Never deletes user data. NULL succeeds. Retain
 * the owner for explicit cleanup only on a nonzero result. */
int mu_candidate_close(mu_candidate_t *candidate);
#endif
