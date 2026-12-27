#ifndef MU_TUI_VIEW_H
#define MU_TUI_VIEW_H
#include "presentation.h"
#include "queue.h"
#include "setup.h"
#include "shell.h"
#include "worker.h"
/** @file view.h
 * @brief Immutable, terminal-independent projection of one published UI state.
 */
/** Trusted roles, never extracted from text supplied by a user, tool or model. */
typedef enum {
    MU_VIEW_PLAIN, MU_VIEW_TITLE, MU_VIEW_USER, MU_VIEW_ASSISTANT, MU_VIEW_REQUEST,
    MU_VIEW_OK, MU_VIEW_ERROR, MU_VIEW_REVIEW, MU_VIEW_QUEUED, MU_VIEW_MUTED
} mu_view_role_t;
/** A semantic marker on the first display line of a block. */
typedef struct {
    size_t offset; /**< Scalar offset in the safe body. */
    mu_view_role_t role; /**< Supplies the gutter symbol and emphasis. */
} mu_view_mark_t;
/** ASCII choice or validated single-line UTF-8 path, with an ASCII hint. */
typedef struct {
    const char *text; /**< Label or command insertion text, including argument space. */
    const char *hint; /**< Meaning or expected arguments. */
} mu_tui_choice_t;
/** Slash and path suggestions share the editable composer. */
typedef enum { MU_MENU_COMMANDS, MU_MENU_PATHS, MU_MENU_LOGIN, MU_MENU_MODELS, MU_MENU_LEVELS } mu_tui_menu_kind_t;
/** Whether the choice replaces the editor until explicitly dismissed. */
static inline int mu_tui_modal(mu_tui_menu_kind_t kind)
{
    return kind != MU_MENU_COMMANDS && kind != MU_MENU_PATHS;
}
/** Visible choices, borrowed unchanged through terminal drawing. */
typedef struct {
    const mu_tui_choice_t *items; /**< At least count entries when visible. */
    size_t count; /**< Zero hides the menu. */
    size_t selected; /**< Zero-based highlight, less than count when visible. */
    mu_tui_menu_kind_t kind; /**< Modal type or ordinary suggestions. */
    size_t current; /**< One-based applied choice; zero when not in this list. */
    const char *subject; /**< Provider, model ID or partial listing marker. */
    const char *tabs; /**< Optional wider heading marking the browsed provider. */
} mu_tui_menu_t;
/** Inputs borrowed for one projection; never read a running Host's storage. */
typedef struct {
    const mu_tui_setup_t *setup; /**< Current selection and settings panel. */
    const mu_tui_snapshot_t *snapshot; /**< Published worker snapshot. */
    const mu_tui_queue_t *queue; /**< Unsent user inputs. */
    const char *instruction; /**< Optional original text, separate from the follow-up FIFO. */
    int pending_instruction; /**< Offered to the current Run and not yet published. */
    mu_tui_tool_view_t tools; /**< Projection of committed tools, not approvals. */
    size_t from; /**< First visible committed record. */
    size_t pending_from; /**< First visible uncommitted diagnostic. */
    size_t run; /**< Application Run identity, independent of session turns. */
    size_t attempts; /**< HTTP attempts at the last quiescent session boundary. */
    size_t limit; /**< Instance ceiling, at most the remaining task allocation when opened. */
    int exhausted; /**< Provider budget blocks another Run, independent of finish. */
    int active; /**< A worker exists. */
    int help; /**< Show the command reference instead of the welcome panel. */
    int activity; /**< Inspect committed operations and separate pending diagnostics after completion. */
    const char *inspection; /**< Optional bounded, local-only task report. */
    const char *handoff; /**< Optional exact historical observation for a separate preview. */
    const char *sessions; /**< Optional local history panel, never authoritative UI control text. */
    int picking_session, previewing_session; /**< Empty Enter selects, or fills the resume command. */
    const char *saving; /**< Cached save policy/position between worker publications. */
    int saved; /**< Current Conversation has a confirmed persistent USER. */
    const mu_tui_shell_t *shell; /**< Optional local user command history and review state. */
    int queue_panel; /**< List the pending inputs. */
    int draft; /**< The draft or recall state blocks dispatch. */
    mu_tui_menu_t menu; /**< Slash suggestions or modal selection, never shown in approval. */
    int loading_image; /**< Awaiting asynchronous clipboard data. */
    const char *image; /**< Optional trusted pending or attached PNG label. */
    const char *message; /**< Optional trusted ASCII feedback. */
    const char *update; /**< Optional local update status, never a session record. */
    const char *challenge; /**< NULL until the approval input reset has succeeded. */
} mu_tui_view_t;
/** Fixed owner, too large for the stack. At most four escaped scalars per
 * byte, plus bounded labels and queued drafts. Approval and provisional
 * text are mutually exclusive and share the same page allowance. */
typedef struct {
    wchar_t body[4u * (MU_TASK_BYTES + (2u + MU_TUI_QUEUE_COUNT) * MU_CONTEXT_TASK_CAP +
        (MU_TUI_PREVIEW_CAP > MU_TASK_ACTION_BYTES ? MU_TUI_PREVIEW_CAP : MU_TASK_ACTION_BYTES)) + 65536u]; /**< Safe text, no SGR. */
    size_t used; /**< Body scalars excluding NUL. */
    mu_view_mark_t marks[MU_TASK_RECORDS + MU_TUI_QUEUE_COUNT + 16u]; /**< Records and fixed UI sections. */
    size_t count; /**< Used markers in display order. */
    wchar_t title[4u * (MU_SETTINGS_PATH + 256u)]; /**< Sanitized workspace or startup title. */
    const char *model; /**< Borrowed printable ASCII ID or NULL when not configured. */
    const char *level; /**< Borrowed printable ASCII effort label, including the default. */
    const char *mode; /**< Static tool view label. */
    char status[128]; /**< Trusted, single-line ASCII state. */
    char detail[96]; /**< Optional hint following the state when space permits. */
    char queued[32]; /**< Reserved right-hand status, empty with no pending tasks. */
    char usage[128]; /**< Latest context and session counts; empty without a production model. */
    char short_usage[40]; /**< Narrow form, with decimal magnitude suffixes for large counts. */
    mu_tui_menu_t menu; /**< Temporary overlay; never part of transcript scrolling. */
    mu_view_role_t state; /**< Status emphasis and approval input mode. */
    const char *placeholder; /**< Static editor hint, never actual input. */
    const char *footer; /**< Trusted ASCII hint, may borrow view.message. */
    const char *short_hint; /**< Alternative keyboard hints for a narrow screen, or NULL. */
} mu_tui_page_t;
/** Project into a separate page on the UI thread. The snapshot and settings
 * must be valid throughout the call; settings, message and menu remain borrowed until drawn. No I/O,
 * authorization or session mutation. Returns zero on failure; never draw a
 * partially built page. A NULL challenge must not reveal an approval nonce. */
int mu_tui_page_build(mu_tui_page_t *page, const mu_tui_view_t *view);
#endif
