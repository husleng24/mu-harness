#ifndef MU_TUI_SHELL_H
#define MU_TUI_SHELL_H
#include "setup.h"
#include "worker.h"
/** @file shell.h
 * @brief User shell review, local session history and optional one-turn report.
 */
#define MU_TUI_SHELL_COUNT 16u /**< Session slots until explicit clear, no eviction. */
typedef struct {
    char line[MU_CONTEXT_TASK_CAP + 1u]; /**< Exact input including ! or !!. */
    char report[MU_LOCAL_OUTPUT_CAP + 1u]; /**< Owned JSON, empty on infrastructure error. */
    const char *error; /**< Static diagnostic if no report was available. */
    int local; /**< !! never participates in a USER attachment. */
    int cancelled; /**< Cancellation requested. Effects may remain. */
} mu_tui_shell_item_t;
/** Zero-initialized UI-thread owner. Fields are read-only to the UI except
 * visible (set to zero to hide). No borrows into model history. */
typedef struct {
    mu_execution_t latest; /**< Native facts for the last completed shell command only. */
    mu_tui_shell_item_t items[MU_TUI_SHELL_COUNT]; /**< Completed slots followed by at most one proposal. */
    size_t count, visible, pending; /**< Visible and pending slots are one-based, zero for none. */
    int reviewing; /**< Only a fresh, typed confirmation may launch the command. */
    int service; /**< Explicit MCP startup. No shell command or history slot. */
    const char *local_error; /**< Static service or checkout result after polling. */
    mu_tui_tree_t tree; /**< Worktree review, no shell or history slot. */
    int background; /**< Pending local job, one for pipes or two for explicit PTY. */
    mu_tui_worker_t *worker; /**< Non-NULL during execution. Cancel or close on teardown. */
} mu_tui_shell_t;
/** Prepare an idle, typed command for review. Caller excludes concurrent
 * model work. A static blocked reason prevents a future model submission
 * but allows local-only commands. Copies line, never executes. Static rejection or NULL. */
const char *mu_tui_shell_offer(mu_tui_shell_t *shell, const mu_tui_setup_t *setup, const char *line, const char *blocked);
/** Inspect an explicitly authorized private batch. No write until
 * mu_tui_shell_answer confirms a pending operation. Retains the directory
 * lease until denial, execution, or explicit close during teardown. */
const char *mu_tui_shell_tree(mu_tui_shell_t *shell, const mu_tui_setup_t *setup, const char *args);
/** Resolve the current review, rechecking workspace and permissions. On NULL
 * a worker borrows setup through completion or a task job owns the command.
 * On a background launch error a diagnostic may remain in /jobs. */
const char *mu_tui_shell_answer(mu_tui_shell_t *shell, const mu_tui_setup_t *setup, int allow);
/** Poll active work. Zero while running, one after closing and publishing
 * a local record, two after MCP startup, three after Git inspection,
 * four after confirmed dispatch. Negative on cleanup failure (retain for close). */
int mu_tui_shell_poll(mu_tui_shell_t *shell);
/** Inspect or clear local history when idle. No storage, model or command I/O.
 * Returns static feedback or NULL when showing the selected item. */
const char *mu_tui_shell_history(mu_tui_shell_t *shell, const char *args);
/** Borrow the sole pending ! result until acceptance or clear. NULL if absent. */
const char *mu_tui_shell_report(const mu_tui_shell_t *shell);
/** Consume exactly the report copied into an accepted manual submission. */
void mu_tui_shell_accepted(mu_tui_shell_t *shell);
#endif
