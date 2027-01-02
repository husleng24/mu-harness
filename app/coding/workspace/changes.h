#ifndef MU_CHANGES_H
#define MU_CHANGES_H
#include "env.h"
#include "shared/local_limits.h"
#define MU_CHANGE_PATHS 64u /**< Maximum distinct paths per workspace report. */
typedef struct mu_changes mu_changes_t; /**< Optional caller-owned local task report. */
#include "shared/receipt.h"

/** @file changes.h
 * @brief Task-local observations. All calls on one owner must be serialized.
 * No calls execute commands, alter the workspace or send data to a provider.
 */
typedef enum {
    MU_CHECK_UNKNOWN, /**< No complete evidence for the selected snapshots. */
    MU_CHECK_UNCHECKED, /**< A tracked replacement followed the latest check. */
    MU_CHECK_FAIL, /**< The selected complete byte sequences differed. */
    MU_CHECK_PASS /**< The selected complete byte sequences matched. */
} mu_check_t;

/** Create an empty report for an already selected workspace. Copies both
 * arguments. No file reads. NULL on invalid arguments or allocation failure. */
mu_changes_t *mu_changes_open(const char *workspace, const mu_workspace_id_t *id);
/** Release after all adapters using this report close. NULL is accepted. */
void mu_changes_close(mu_changes_t *changes);
/** Attach an owner to a local receipt. Set snapshots only with explicit
 * permission to persist selected file contents. The receipt borrows changes
 * until detached with NULL. Restore only into a fresh, empty report. */
void mu_changes_bind(mu_changes_t *changes, mu_receipt_t *receipt, int snapshots);
/** Mark coverage lost across a restart, including any unresolved effects.
 * Called once after loading a receipt and before using the new owner. */
void mu_changes_resume(mu_changes_t *changes, const mu_receipt_t *receipt);
/** Pin an explicitly selected path before work starts. An absent path is
 * distinct from an empty file. Later calls never change the baseline.
 * Returns NULL or a static diagnostic. Requires local read consent. */
const char *mu_changes_track(mu_changes_t *changes, const char *path);
/** Select an exact comparison before work. The reference must already
 * exist. The output may be absent. Returns NULL or a static diagnostic. */
const char *mu_changes_select(mu_changes_t *changes, const char *actual, const char *reference);
/** Select as above and explicitly permit the file tools to include the
 * resulting comparison verdict after an approved write/edit of actual.
 * Only one pair per owner, selected before the run. No reference path,
 * reference bytes or diff in the feedback. The grant is not persisted.
 * Returns NULL on success, a static diagnostic on invalid selection. */
const char *mu_changes_select_feedback(mu_changes_t *changes, const char *actual, const char *reference);
/** Compare a complete file with the baseline of a different reference file.
 * The first selection pins the reference. A changed reference never silently
 * becomes a new oracle. Requires read consent for both relative paths.
 * Returns a snapshot verdict only; neither file is locked against writers. */
mu_check_t mu_changes_check(mu_changes_t *changes, const char *actual, const char *reference);
/** Evidence for one selected exact comparison. Sequence numbers are local
 * to a report, not Host, journal or filesystem revision numbers. */
typedef struct {
    mu_check_t current; /**< Applicable at last inspection; no guarantee about later changes. */
    mu_check_t history; /**< Last complete comparison, even after invalidation. */
    size_t tested; /**< Comparison sequence or zero without a complete comparison. */
    size_t version; /**< Matching tracked replacement sequence, zero if not established. */
    size_t run, request; /**< Replacement's local Run and request if version is set. Request zero denotes operator. */
} mu_comparison_t;
/** Read the last evidence for this exact pair, without I/O or a new check.
 * Unknown pairs yield an all-zero result. A matching replacement means byte
 * equality, not authorship, Host commitment or independent verification. */
mu_comparison_t mu_changes_evidence(const mu_changes_t *changes, const char *actual, const char *reference);
/** Advance the report's local Run number before dispatch. Nonzero on success. */
int mu_changes_enter(mu_changes_t *changes);
/** Record native command facts for a request, not proof of Host publication. */
void mu_changes_command(mu_changes_t *changes, size_t request, const mu_execution_t *facts);
/** Before a conditional write, stage copies of both images. NULL old means
 * absent. Success requires exactly one finish, even if the write fails. */
int mu_changes_prepare(mu_changes_t *changes, const char *path, const char *old, size_t old_size,
                       const char *next, size_t new_size);
/** Settle an optional prepared change without allocating. Request zero is
 * reserved for a local operator. Applied can be -1 for an unknown effect. */
void mu_changes_finish(mu_changes_t *changes, size_t request, int applied, int durable, int cleanup);
/** After finish, return a static verdict for the explicitly selected public
 * output, or NULL. No retry or implication of final acceptance. */
const char *mu_changes_feedback(mu_changes_t *changes, const char *path, int applied, int failed,
                                const mu_cancel_t *cancel);
/** Withdraw live applicability after a possible untracked effect. NULL is a no-op. */
void mu_changes_untracked(mu_changes_t *changes);
/** Shell proposal for optional local Git observations. Requires the same
 * explicit confirmation as other local commands on every invocation. */
#define MU_CHANGES_GIT "!!git --no-optional-locks -c core.fsmonitor=false status --porcelain=v2 --branch --no-ahead-behind --untracked-files=all -- ."
/** Consume native shell facts for MU_CHANGES_GIT. The first complete
 * observation is immutable. Later observations replace only the latest.
 * A static error leaves a visible coverage warning. */
const char *mu_changes_git(mu_changes_t *changes, const mu_execution_t *facts);
/** Additional facts about this inspection. Zero-initialize before use. */
typedef struct {
    int updated; /**< New drift or invalidation to checkpoint. */
    int incomplete; /**< Unreadable input or newly invalidated check. */
} mu_report_status_t;
/** Inspect tracked files again. A newly observed mismatch invalidates old
 * verification until a fresh check. path may restrict the diff to one file;
 * detail includes escaped text changes. When status is non-NULL, set flags
 * for any newly observed issues. An incomplete report can still be displayed.
 * Output is local, never authorization.
 * Returns NULL or a static diagnostic. On error ignore the entire buffer. */
const char *mu_changes_report(mu_changes_t *changes, const char *path, int detail, char *text, size_t capacity,
                              mu_report_status_t *status);
#endif
