#ifndef MU_CHANGES_H
#define MU_CHANGES_H
#include "local_tools.h"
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
/** Select as above and authorize one additional disclosure in this owner.
 * Successful writes and exact edits of actual (including no-ops) may report
 * whether their resulting bytes match the pinned baseline, and the common
 * prefix length on mismatch. This can reveal reference information. Use
 * only with explicit consent before opening the tools. A second selection
 * fails without changing the first. Consent is not saved in a receipt.
 * Returns NULL or a static diagnostic. No check verdict is recorded. */
const char *mu_changes_select_feedback(mu_changes_t *changes, const char *actual, const char *reference);
/** Compare a complete file with the baseline of a different reference file.
 * The first selection pins the reference. A changed reference never silently
 * becomes a new oracle. Requires read consent for both relative paths.
 * Returns a snapshot verdict only; neither file is locked against writers. */
mu_check_t mu_changes_check(mu_changes_t *changes, const char *actual, const char *reference);
/** Withdraw live applicability after a possible untracked effect. NULL is a no-op. */
void mu_changes_untracked(mu_changes_t *changes);
/** Shell proposal for optional local Git observations. Requires the same
 * explicit confirmation as other local commands on every invocation. */
#define MU_CHANGES_GIT "!!git --no-optional-locks -c core.fsmonitor=false status --porcelain=v2 --branch --no-ahead-behind --untracked-files=all -- ."
/** Consume a local shell receipt for MU_CHANGES_GIT. The first complete
 * observation is immutable. Later observations replace only the latest.
 * A static error leaves a visible coverage warning. */
const char *mu_changes_git(mu_changes_t *changes, const char *report);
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
