#ifndef MU_REPOSITORY_H
#define MU_REPOSITORY_H
#include "env.h"

/** @file repository.h
 * @brief One bounded repository attempt. Serialized trusted calls only.
 * The source, destination and private slot are disjoint absolute roots,
 * without symlinks or bind aliases. Keep source and destination outside all
 * candidate mounts. Exclude concurrent writers during each call. Never pass
 * this owner, the baseline, verifier or destination to a model or action.
 * Supply non-NULL output slots, cancellation descriptors and immutable inputs.
 * A NULL diagnostic means success. On failure never retry an effect.
 */
typedef struct mu_repository mu_repository_t;
typedef struct {
    const char *path; /**< Existing single-link file, UTF-8 text unless a full-build dependency.
        Relative path under 256 bytes, 1..12 components of ASCII letters, digits, '_', '.', '-'; no leading dots or hyphens. */
    int editable; /**< Content changes allowed, independently of path authority. */
} mu_repository_input_t;
/** A pair of relative paths. NULL before denotes creation, NULL after
 * deletion. Distinct non-NULL names specify an explicit rename. The input's
 * editable flag controls whether a rename may also change its content. */
typedef struct {
    const char *before, *after;
} mu_repository_path_t;
typedef struct {
    const char *source, *destination, *patch; /**< Separate roots and absent leaf (same name rules as path). */
    mu_workspace_id_t source_id, destination_id; /**< Identities confirmed by the caller. */
    const char *slot, *group; /**< Provisioned tmpfs and cgroup per docs/repository-runtime.md. */
    const mu_repository_input_t *files; /**< Explicit read and copy consent, not inferred from Git. */
    size_t count; /**< 1..64 normally. Each text file must fit MU_LOCAL_FILE_CAP. */
    size_t version_bytes; /**< Total file bytes per version, excluding terminators.
        Normally zero selects 65,536 and explicit limits are 1..524,288.
        Applies independently to source and candidate. Does not increase
        the patch or file limits. */
    const mu_repository_path_t *transitions; /**< Optional allowed path changes.
        Each before must be a distinct input. Each after must be absent and
        distinct from all inputs and other destinations. Forbid ambiguous
        case spellings and file/directory prefix conflicts. Authorizes
        checking source parent names for collisions, never copying siblings. */
    size_t transition_count; /**< Zero preserves fixed paths and legacy patch
        format. Inputs plus non-NULL destinations must fit the profile limit. */
    int full_build; /**< Set to 1 only for a dedicated full build lease.
        Allows up to 1024 paths and 16 MiB per version (zero version_bytes
        selects this maximum). Inputs with neither editable nor a path
        transition may contain arbitrary bytes up to 1 MiB each. Any
        difference to these dependencies invalidates the candidate. Text
        input, patch and model limits are unchanged. Default 0. */
    int autonomous; /**< Set to 1 only with full_build and no transitions.
        Accept deletions of editable inputs and discover new text files at
        review. Count inputs plus new paths against the 1024-path limit.
        Renames are represented by deletion and creation. The source must
        lack the new paths. Both the candidate and optional independent
        verification use mu_runtime_open_development in a disposable guest. */
} mu_repository_config_t;
/** Borrow immutable config and strings through close. Capture the authorized
 * inputs, create the working copy and admit both leases without launching a
 * program. slot contains fresh private workspace, scratch, frozen and check
 * directories. On any failure discard the entire slot; partial copies may
 * exist. Always close a non-NULL owner, even on error. All diagnostics static. */
const char *mu_repository_open(const mu_repository_config_t *config, const mu_cancel_t *cancel,
    mu_repository_t **owner);
/** Borrow only the candidate lease and its location for a one-shot task.
 * NULL after review starts. End all borrows before review or close. */
mu_runtime_t *mu_repository_candidate(mu_repository_t *owner, const char **workspace,
    const mu_workspace_id_t **identity);
/** After task cleanup, freeze the complete candidate, reject extra or
 * unauthorized changes, then discard development scratch before preparing
 * the verifier copy. Failure to discard prevents execution and publication.
 * Execute the independently authorized argv with read-only workspace and
 * fresh scratch. expected is private exact stdout
 * (at most MU_PROCESS_CAPTURE_CAP bytes); require exit zero, empty stderr and
 * complete output. Inspect facts even on failure. At most once per owner.
 * Success lends a complete unified patch (at most MU_LOCAL_FILE_CAP bytes)
 * through close. Accept only single-link 0600 files. An autonomous candidate
 * may also contain 0644 files, normalized to 0600 in the verifier copy. Empty
 * directories do not enter an autonomous version.
 * Path changes use Git extended headers (regular, non-executable files).
 * The verifier deadline is 30 s normally, 180 s for full builds. Only
 * full builds can verify an unchanged candidate. In that case success sets
 * *patch to NULL, and the owner cannot publish.
 * In autonomous mode only, a NULL argv or NULL first entry omits verification
 * (expected can be NULL, facts.error is "not_executed"). In this case the
 * development scratch is left alone, the frozen bytes remain in the owner
 * and the verifier directory must stay empty. Source and candidate are
 * still rechecked through publication.
 * A failed check can still produce a reviewable patch. Always use mu_repository_verified
 * for the verdict. Cancellation, cleanup failure or version drift still
 * preclude review and publication.
 * Review as untrusted text together with the configured target. Keep an
 * independent approved copy for reconciliation. Refuse by closing the owner. */
const char *mu_repository_review(mu_repository_t *owner, const char *const *argv, const char *expected,
    const mu_cancel_t *cancel, mu_execution_t *facts, const char **patch);
/** Nonzero only after a successful review whose independent verifier
 * passed on the frozen version. NULL owners and omitted checks return 0.
 * Historical verdict, not a check against later workspace changes. */
int mu_repository_verified(const mu_repository_t *owner);
/** Lend the exact operations of a successful review through close, in patch
 * order (input order followed by creations in transition order, or sorted
 * by path for autonomous creations). An edit
 * has equal names. Return zero and set *operations to NULL before success.
 * Review together with the patch and target before approving publication. */
size_t mu_repository_operations(const mu_repository_t *owner, const mu_repository_path_t **operations);
/** True only for an original review diagnostic rejecting the candidate
 * inventory or difference before verification. Does not attest cleanup or
 * authorize any publication. NULL and other diagnostics return false. */
int mu_repository_candidate_rejected(const char *diagnostic);
/** Call only on fresh approval of the exact review and target. Consumes
 * approval even on failure. Rechecks source and candidate; create-only, no
 * automatic retry. Inspect publication facts even if readback fails. A NULL
 * diagnostic means synced and matched, not applied to the input repository. */
const char *mu_repository_publish(mu_repository_t *owner, const mu_cancel_t *cancel, mu_replacement_t *effect);
/** Independently inspect a possible previous export. Requires the exact
 * separately retained approved bytes, original destination identity and
 * leaf. Missing approval fails closed. NULL confirms current bytes only, not
 * who created them, whether acknowledged, or durability. Never writes. */
const char *mu_repository_reconcile(const char *destination, const mu_workspace_id_t *id,
    const char *name, const char *approved, const mu_cancel_t *cancel);
/** Close after all borrows. Nonzero retains cleanup ownership. The trusted
 * deployment discards the slot and group, even after admission failure.
 * NULL is accepted. After failure the only valid call is close again. */
int mu_repository_close(mu_repository_t *owner);
#endif
