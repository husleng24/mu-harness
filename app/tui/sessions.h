#ifndef MU_TUI_SESSIONS_H
#define MU_TUI_SESSIONS_H
#include "setup.h"
#include "resume.h"
#include "input.h"
#include "conversation.h"

/** @file sessions.h
 * @brief Local workbench selection and storage policy. All calls on the UI
 * thread, outside an active worker. The UI may display cached text at any time.
 */
#define MU_SESSION_PAGE 8u /**< Local entries per page. */
typedef struct {
    mu_history_t *store; /**< Borrowed by the active Conversation. */
    const mu_tui_setup_t *setup; /**< Borrowed selection, immutable through each preview. */
    char base[MU_SETTINGS_PATH], parent[MU_SETTINGS_PATH], directory[MU_SETTINGS_PATH]; /**< Stable paths. */
    mu_history_scope_t scope; /**< Borrows directory and immutable setup strings. */
    mu_history_limits_t consent; /**< Proposed limits before explicit opt-in. */
    int enabling, enabled; /**< Consent panel and save policy shown in status. */
    int saved; /**< At least one confirmed USER in the current saved session. */
    size_t expires; /**< Earliest UTC expiry for text on the visible local panel, zero if none. */
    char status[512]; /**< Cached between turns. */
    char warning[256]; /**< Oldest unconfirmed effect or inspection failure. */
    mu_history_pending_t reviewing; /**< Nonzero only while previewing reconciliation. */
    mu_history_ref_t deleting; /**< Revision displayed for deletion. */
    char panel[MU_TASK_BYTES]; /**< Local text only, escaped when rendered. */
    size_t used; /**< Panel byte count, zero while hidden. */
    mu_history_item_t items[MU_SESSION_PAGE]; /**< Browsing page. */
    size_t offset, count, selected; /**< Page start, valid rows and cursor. */
    int more; /**< Another page exists. */
    mu_resume_t resume; /**< Owned immutable attachment through submission. */
    mu_receipt_t receipt; /**< Counters and optional file snapshots from this revision. */
    mu_changes_t *changes; /**< Local preview owner, transferred only on explicit submission. */
    size_t extra; /**< Explicit add request, confirmed only by /resume send. */
    int preview; /**< Eligible only until the next dismissal or setup command. */
} mu_tui_sessions_t;

/** Discover an explicitly enabled collection. No creation or model access.
 * The zeroed owner and setup must stay stationary through close. */
const char *mu_tui_sessions_init(mu_tui_sessions_t *sessions, const mu_tui_setup_t *setup);
/** Refresh the policy, unresolved effects and confirmed position while idle.
 * Pass current for a recording Conversation. On failure display an error
 * and keep the prior policy for the next admission check.
 * @return NULL on success or a static diagnostic. */
const char *mu_tui_sessions_status(mu_tui_sessions_t *sessions, int current);
/** Recheck workspace opt-in before manual or queued submission. A different
 * policy cannot attach to a running Conversation or silently consume a draft.
 * Pass NULL for a new Conversation. A selected preview has its own check. */
const char *mu_tui_sessions_admit(mu_tui_sessions_t *sessions, const mu_conversation_t *current);
/** Manage local history only. Arguments are mutable through return. Only an
 * empty workbench may change save policy. Returns static footer or NULL. */
const char *mu_tui_sessions_command(mu_tui_sessions_t *sessions, char *args, int empty);
/** Local picker or exact attachment preview. Never starts a worker. */
const char *mu_tui_sessions_resume(mu_tui_sessions_t *sessions, char *args);
/** Navigate a visible list with an empty editor. Requires a nonempty page.
 * Enter opens the highlighted revision. Never submits a task. */
const char *mu_tui_sessions_key(mu_tui_sessions_t *sessions, mu_tui_key_t key);
/** Validate the one visible preview and fill a borrowed handoff. The caller
 * must pause the queue, end the old Conversation and bind resume.source.ref
 * before starting the worker. Returns a static diagnostic on rejection. */
const char *mu_tui_sessions_confirm(mu_tui_sessions_t *sessions, const char *task, mu_turn_input_t *input);
/** Check pending effects at offer, then obtain the exclusive lock again at
 * confirmation if hold is true. Pair a successful hold with shell_done. */
const char *mu_tui_sessions_shell(mu_tui_sessions_t *sessions, int hold);
/** Release the optional lock after the shell worker has joined. */
const char *mu_tui_sessions_shell_done(mu_tui_sessions_t *sessions);
/** Dismiss the local panel without modifying stored history. */
void mu_tui_sessions_hide(mu_tui_sessions_t *sessions);
/** Hide local text as soon as the earliest visible expiry is reached.
 * Returns nonzero if the display must be redrawn. No store access. */
int mu_tui_sessions_expire(mu_tui_sessions_t *sessions);
#endif
