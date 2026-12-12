#define _POSIX_C_SOURCE 200809L
#include "tui.h"
#include "terminal.h"
#include "worker.h"
#include "demo.h"
#include "setup.h"
#include "picker.h"
#include "recall.h"
#include "presentation.h"
#include "queue.h"
#include "shared/posix_output.h"
#include "view.h"
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <langinfo.h>
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/random.h>
#include <unistd.h>

/* A trailing space lets Tab continue directly into arguments. Enter on a
 * partial name fills just the command, keeping its inspection form usable. */
static const mu_tui_choice_t commands[] = {
    {"/help", "Commands and keyboard shortcuts"},
    {"/model", "Choose a provider, model and thinking level"},
    {"/thinking", "Adjust reasoning for the current model"},
    {"/permissions ", "Review workspace access"},
    {"/status", "Show current settings and limits"},
    {"/tools ", "Change tool output detail"},
    {"/queue ", "List or manage pending follow-ups"},
    {"/login", "Sign in or view provider instructions"},
    {"/limits ", "Set session requests and steps per Run"},
    {"/settings ", "Save model, thinking and limits"},
    {"/clear", "Hide the transcript, keep history"},
    {"/new", "Start an empty session"},
    {"/quit", "Cancel work and exit"},
    {"/permissions read", "Allow reading and sending this workspace"},
    {"/permissions none", "Revoke access"},
    {"/permissions write on", "Ask before each file change"},
    {"/permissions write off", "Disable file changes"},
    {"/permissions exec on", "Ask before each command"},
    {"/permissions exec off", "Disable command execution"},
    {"/tools compact", "Show summaries"},
    {"/tools full", "Expand stored output"},
    {"/tools raw", "Inspect original payloads"},
    {"/queue add ", "Queue TEXT after this Run"},
    {"/queue pause", "Stop automatic follow-ups"},
    {"/queue take", "Restore oldest to the editor"},
    {"/queue clear", "Discard pending follow-ups"},
    {"/settings save", "Save model, thinking and limits"}
};

static const mu_tui_choice_t methods[] = {
    {"Device code", "SSH or remote session"},
    {"Browser", "Local browser link"}
};

typedef struct {
    mu_tui_setup_t setup;
    mu_tui_choice_t matches[sizeof(commands) / sizeof(*commands)];
    mu_tui_menu_t menu;
    mu_tui_picker_t picker;
    mu_tui_page_t page;
    mu_tui_editor_t input, approval, paste;
    mu_tui_recall_t recall;
    mu_tui_queue_t queue;
    int queue_panel;
    mu_tui_tool_view_t tools;
    mu_tui_snapshot_t view;
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
} ui_t;
static void notice(const char *text)
{
    uint64_t now = mu_posix_now_ms();
    if (now < UINT64_MAX - 1000) (void)mu_posix_notice(stderr, text, now + 1000, NULL);
}
static void suggest(ui_t *ui, int tab)
{
    const mu_tui_editor_t *e = &ui->input;
    size_t i;
    int subcommand;
    ui->menu = (mu_tui_menu_t){.items = ui->matches};
    if (e->cursor != e->length || e->text[0] != L'/' || !mu_tui_editor_utf8(e, ui->encoded)) return;
    subcommand = strchr(ui->encoded, ' ') != NULL;
    for (i = 0; i < sizeof(commands) / sizeof(*commands); ++i) {
        const char *name = commands[i].text, *space = strchr(name, ' ');
        size_t length = strlen(name);
        if (subcommand != (space != NULL && space[1] != 0) || strncmp(name, ui->encoded, e->bytes) != 0) continue;
        /* Once a complete name is typed, Enter belongs to the ordinary
         * command handler, including its missing-argument diagnostics. */
        if (name[length - 1] == ' ') --length;
        if (!tab && e->bytes >= length) continue;
        ui->matches[ui->menu.count++] = commands[i];
    }
}
static const char *complete(ui_t *ui, int tab)
{
    const char *text;
    if (ui->input.cursor != ui->input.length) return "Tab completion requires the cursor at the end";
    if (ui->input.text[0] != L'/') return "Tab completes slash commands; /help lists commands";
    if (!ui->menu.count) suggest(ui, tab);
    if (!ui->menu.count) return "No matching command; nothing submitted";
    text = ui->menu.items[ui->menu.selected].text;
    if (!mu_tui_editor_set(&ui->input, text)) return "Cannot insert command completion";
    if (!tab && text[strlen(text) - 1] == ' ') mu_tui_editor_delete(&ui->input, 1);
    suggest(ui, 0);
    return ui->menu.count ? NULL : "Command completed; Enter submits separately";
}
/* A provider can finish normally after reporting a denial. Only a *new*
 * denial stops existing follow-ups; retained history must not block future
 * explicit input. This cursor is independent of the /clear display offset. */
static int new_denial(mu_context_t committed, size_t previous_count)
{
    size_t i;
    for (i = previous_count; i < committed.count; ++i) {
        const mu_record_t *r = &committed.records[i];
        if (r->kind == MU_RECORD_OBSERVATION && r->data.observation.status == MU_ACTION_DENIED) return 1;
    }
    return 0;
}
static int draft_active(const ui_t *ui)
{
    return ui->input.length != 0 || mu_tui_recall_browsing(&ui->recall);
}
/* A rejection must leave the command itself in the editor. In particular, an
 * invalid add must not turn an occupied editor into an idle dispatch boundary. */
static const char *queue_command(ui_t *ui, int can_add)
{
    const char *command = ui->encoded;
    const char *message;
    if (strncmp(command, "/queue add ", 11) == 0) {
        if (!can_add) return "Queue requires an active/continuable session; input retained";
        message = mu_tui_queue_add(&ui->queue, command + 11);
        if (message != NULL) return message;
        message = "Follow-up queued, not submitted; /queue lists pending tasks";
    } else if (strcmp(command, "/queue take") == 0) {
        if (!mu_tui_queue_take(&ui->queue, &ui->input)) return "Follow-up queue empty; input retained";
        mu_tui_queue_pause(&ui->queue);
        mu_tui_recall_end(&ui->recall);
        return "Queued input restored; remaining tasks paused. Enter submits separately";
    } else if (strcmp(command, "/queue pause") == 0) {
        mu_tui_queue_pause(&ui->queue);
        message = "Follow-ups paused; /queue take or /queue clear. Current Run unchanged";
    } else if (strcmp(command, "/queue clear") == 0) {
        mu_tui_queue_clear(&ui->queue);
        message = "Pending follow-ups cleared; current Run unchanged";
    } else if (strcmp(command, "/queue") == 0) {
        message = "/queue add TEXT | pause | take | clear; queued text is not model history";
    } else return "Usage: /queue add TEXT | pause | take | clear; input retained";
    ui->input = (mu_tui_editor_t){0};
    mu_tui_recall_end(&ui->recall);
    return message;
}
int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel, mu_tui_login_fn login)
{
    mu_task_options_t options;
    mu_model_adapter_t model;
    mu_tui_worker_t *worker = NULL;
    mu_conversation_t *session = NULL;
    mu_terminal_t *terminal = NULL;
    mu_terminal_result_t drawn = MU_TERMINAL_OK;
#ifdef MU_WITH_RUN
    mu_provider_t *provider = NULL;
    mu_provider_options_t selection;
#endif
    ui_t *ui = NULL;
    static const char accepted[] = "Approval accepted for this request only";
    const char *error = NULL, *message = NULL;
    char challenge[80], nonce[17] = {0};
    size_t run_id = 0, approval_id = 0, from = 0, pending_from = 0, scroll = 0, page = 1;
    size_t previous_count = 0, previous_pending = 0;
    int previous_done = 0, previous_waiting = 0, previous_cancel = 0;
    int demo = 0, retained = 0;
    int result = 0, follow = 0, help = 0, dirty = 1, small = 0, pasting = 0, bad_paste = 0, exit_requested = 0;
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO)) {
        notice("TUI requires stdin/stdout on the same foreground TTY; use mu run explicitly for noninteractive work. No input was sent.\n");
        return 1;
    }
    if (setlocale(LC_ALL, "") == NULL || (strcasecmp(nl_langinfo(CODESET), "UTF-8") != 0 && strcasecmp(nl_langinfo(CODESET), "UTF8") != 0)) {
        notice("TUI requires a UTF-8 locale.\n"); return 2;
    }
    if (*cancel) return 130;
    ui = calloc(1, sizeof(*ui));
    if (ui == NULL) { error = "Cannot allocate bounded UI storage"; goto failed; }
    error = mu_tui_setup_init(&ui->setup, argc, argv);
    if (error != NULL) goto failed;
    options = ui->setup.options; demo = ui->setup.demo;
    if (options.text != NULL && !mu_tui_editor_set(&ui->input, options.text)) { error = "Initial draft is not supported UTF-8 text"; goto failed; }
    suggest(ui, 0);
    terminal = mu_terminal_open(cancel, &error);
    if (terminal == NULL) {
        if (error == NULL) { result = 130; goto done; }
        goto failed;
    }
    while (!exit_requested) {
        mu_tui_input_t key;
        mu_tui_editor_t *editor;
        int fresh = 0, queued = 0, can_queue;
        if (*cancel) { result = 130; break; }
        if (worker != NULL) mu_tui_worker_snapshot(worker, &ui->view);
        /* A session may exist before its first worker could be created. Only
         * an actual Run or a published continuable result can anchor follow-ups. */
        can_queue = !ui->view.cancelled && !ui->view.fault &&
            (ui->view.done ? ui->view.continuable : worker != NULL);
        if (ui->view.done && message == accepted) message = NULL;
        if (mu_tui_queue_armed(&ui->queue) && (!can_queue || new_denial(ui->view.committed, previous_count))) {
            mu_tui_queue_pause(&ui->queue); dirty = 1;
            message = "Follow-ups paused; /queue take restores the oldest draft. No automatic retry";
        }
        if (ui->view.waiting && approval_id != ui->view.approval.id) {
            ui->approval = (mu_tui_editor_t){0}; follow = 1; dirty = 1; message = NULL;
            if (pasting) bad_paste = 1;
            else {
                static const char hex[] = "0123456789abcdef";
                unsigned char random[8];
                size_t n;
                /* Flushing a partially arriving paste may lose its start marker.
                 * A fresh nonce prevents its remaining text from approving the
                 * predictable next run/request ID after that input boundary. */
                if (getrandom(random, sizeof(random), GRND_NONBLOCK) != (ssize_t)sizeof(random)) {
                    error = "Cannot create fresh authorization challenge"; goto failed;
                }
                for (n = 0; n < sizeof(random); ++n) { nonce[n * 2] = hex[random[n] >> 4]; nonce[n * 2 + 1] = hex[random[n] & 15]; }
                approval_id = ui->view.approval.id; fresh = 1;
            }
        }
        if (ui->view.committed.count != previous_count || ui->view.pending.count != previous_pending ||
            ui->view.done != previous_done || ui->view.waiting != previous_waiting || ui->view.cancelled != previous_cancel) dirty = 1;
        previous_count = ui->view.committed.count; previous_pending = ui->view.pending.count;
        previous_done = ui->view.done; previous_waiting = ui->view.waiting; previous_cancel = ui->view.cancelled;
        editor = ui->view.waiting ? &ui->approval : &ui->input;
        if (dirty) {
            mu_tui_view_t view = {
                .setup = &ui->setup, .snapshot = &ui->view, .queue = &ui->queue,
                .tools = ui->tools, .from = from, .pending_from = pending_from, .run = run_id,
                .active = worker != NULL, .help = help, .queue_panel = ui->queue_panel,
                .draft = draft_active(ui), .message = message,
                .menu = pasting && ui->menu.kind == MU_MENU_COMMANDS ? (mu_tui_menu_t){0} : ui->menu
            };
            if (fresh) {
                if (!mu_tui_page_build(&ui->page, &view)) { error = "Authorization display capacity exhausted"; goto failed; }
                drawn = mu_terminal_draw(terminal, &ui->page, editor, follow, &scroll, &page, &small);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot render authorization parameters"; goto render_failed; }
                if (!mu_terminal_fresh_input(terminal)) { error = "Cannot establish fresh authorization input"; goto failed; }
            }
            /* Reveal the nonce only after flushing old input; fresh responses
             * cannot be discarded by a flush performed after this frame. The
             * challenge belongs only in the wrapped review, never the status. */
            if (ui->view.waiting && approval_id == ui->view.approval.id) {
                (void)snprintf(challenge, sizeof(challenge), "yes %zu:%zu %s", run_id, approval_id, nonce);
                view.challenge = challenge;
            }
            if (!mu_tui_page_build(&ui->page, &view)) { error = "Transcript display capacity exhausted"; goto failed; }
            drawn = mu_terminal_draw(terminal, &ui->page, editor, follow, &scroll, &page, &small);
            if (drawn != MU_TERMINAL_OK) { error = "Terminal rendering failed"; goto render_failed; }
            dirty = 0;
        }
        key = mu_terminal_read(terminal);
        if (key.kind == MU_KEY_ERROR) { error = "Terminal input disconnected or failed"; goto failed; }
        if (key.kind == MU_KEY_NONE) continue;
        if (key.kind == MU_KEY_IDLE) {
            /* Never synthesize Enter: only pending USER text is eligible here,
             * not an editor command, a partial paste or an approval response. */
            if (!can_queue || !ui->view.done || !mu_tui_queue_armed(&ui->queue) ||
                pasting || small || draft_active(ui)) continue;
            queued = 1; dirty = 1; goto submit;
        }
        dirty = 1;
        if (key.kind == MU_KEY_RESIZE) continue;
        /* Paste is a separate atomic insertion, never a command/approval stream.
         * Even control bytes inside it cannot invoke quit, submit or cancel. */
        if (key.kind == MU_KEY_PASTE_BEGIN) {
            if (pasting) bad_paste = 1;
            else { pasting = 1; bad_paste = ui->view.waiting || ui->menu.kind != MU_MENU_COMMANDS || small; ui->paste = (mu_tui_editor_t){0}; }
            continue;
        }
        if (pasting) {
            if (key.kind == MU_KEY_PASTE_END) {
                if (ui->menu.kind != MU_MENU_COMMANDS) message = "Paste rejected; select an option or press Esc";
                else if (bad_paste || !mu_tui_editor_insert(editor, ui->paste.text, ui->paste.length)) message = "Paste rejected (approval, unsupported data or capacity); nothing inserted";
                else {
                    message = "Pasted text only; press Enter separately to submit";
                    suggest(ui, 0);
                }
                pasting = 0;
            } else if (!bad_paste) {
                wchar_t ch = key.kind == MU_KEY_ENTER ? L'\n' : key.text;
                if ((key.kind != MU_KEY_ENTER && key.kind != MU_KEY_TEXT) || !mu_tui_editor_insert(&ui->paste, &ch, 1)) bad_paste = 1;
            }
            continue;
        }
        if (key.kind == MU_KEY_PASTE_END) { message = "Unexpected paste terminator ignored"; continue; }
        if (!small && !ui->view.waiting && ui->menu.count && (key.kind == MU_KEY_UP || key.kind == MU_KEY_DOWN)) {
            size_t step = key.kind == MU_KEY_UP ? ui->menu.count - 1 : 1;
            ui->menu.selected = (ui->menu.selected + step) % ui->menu.count;
            message = NULL; continue;
        }
        /* Modal choices require no session owner, so a worker cannot ask for
         * approval while setup holds the keyboard. */
        if (ui->menu.kind != MU_MENU_COMMANDS) {
            if (key.kind == MU_KEY_ESCAPE || (key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4))) {
                exit_requested = key.kind == MU_KEY_TEXT && key.text == 4;
                message = ui->menu.kind == MU_MENU_LOGIN ? "Sign-in cancelled" : "Selection cancelled";
                ui->menu = (mu_tui_menu_t){0}; ui->setup.panel = 0;
                continue;
            }
            if (small) continue;
            if (ui->menu.kind != MU_MENU_LOGIN) {
                message = mu_tui_picker_key(&ui->picker, &ui->menu, &ui->setup, &ui->input, key);
                options = ui->setup.options;
            } else if (key.kind == MU_KEY_ENTER) {
                mu_auth_method_t method = ui->menu.selected == 0 ? MU_AUTH_DEVICE : MU_AUTH_BROWSER;
                ui->menu = (mu_tui_menu_t){0};
                drawn = mu_terminal_begin_prompt(terminal);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot prepare sign-in terminal"; goto render_failed; }
                ui->setup.login_error = login(method);
                drawn = mu_terminal_end_prompt(terminal);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot restore terminal after sign-in"; goto render_failed; }
                if (ui->setup.login_error) message = "Sign-in stopped; see details above";
                else { ui->setup.panel = 0; message = "Signed in to Codex. Model access and quota not checked"; }
            }
            continue;
        }
        /* Only a visible menu can consume navigation or Enter. The approval
         * editor, paste decoder and Ctrl-C cancellation path stay separate. */
        if (!small && !ui->view.waiting && ui->menu.count) {
            mu_tui_menu_t *menu = &ui->menu;
            if (key.kind == MU_KEY_ESCAPE) { menu->count = 0; message = NULL; continue; }
            if (key.kind == MU_KEY_ENTER) { message = complete(ui, 0); continue; }
            if (key.kind == MU_KEY_PAGE_UP || key.kind == MU_KEY_PAGE_DOWN) menu->count = 0;
        }
        if ((key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4)) || key.kind == MU_KEY_ESCAPE) {
            int armed = mu_tui_queue_armed(&ui->queue);
            ui->menu.count = 0;
            mu_tui_queue_pause(&ui->queue);
            if (worker != NULL && !ui->view.done) mu_tui_worker_cancel(worker, 0);
            if (key.kind == MU_KEY_TEXT && key.text == 4) exit_requested = 1;
            else if (armed) message = "Follow-ups paused; draft retained. /queue lists pending tasks";
            else if (worker == NULL || ui->view.done) {
                ui->input = (mu_tui_editor_t){0}; mu_tui_recall_end(&ui->recall);
            }
            continue;
        }
        if (small) { message = "Resize before editing or authorizing"; continue; }
        if (key.kind == MU_KEY_PAGE_UP) { follow = 0; scroll = scroll > page ? scroll - page : 0; continue; }
        if (key.kind == MU_KEY_PAGE_DOWN) { if (scroll <= (size_t)-1 - page) scroll += page; continue; }
        if (key.kind == MU_KEY_END && editor->length == 0) { follow = 1; continue; }
        if (key.kind == MU_KEY_TEXT && key.text == L'\t' && !ui->view.waiting) {
            message = complete(ui, 1); continue;
        }
        if (key.kind == MU_KEY_TEXT && (key.text == 16 || key.text == 14)) {
            if (ui->view.waiting) message = "Input recall disabled during approval";
            else message = mu_tui_recall_move(&ui->recall, editor, key.text == 16) ?
                "Recalled input only; Ctrl-N returns to saved draft. Moving away discards edits to recalled copies" :
                "No further input recall; nothing submitted";
            if (!ui->view.waiting) suggest(ui, 0);
            continue;
        }
        if (key.kind != MU_KEY_ENTER) {
            if (key.kind == MU_KEY_TEXT && key.text == 21 && !ui->view.waiting) mu_tui_recall_end(&ui->recall);
            message = NULL;
            if (!mu_tui_editor_key(editor, key)) message = "Input rejected: unsupported character/key or 16384-byte limit";
            else if (!ui->view.waiting) suggest(ui, 0);
            continue;
        }
        if (!mu_tui_editor_utf8(editor, ui->encoded)) { error = "Editor encoding failed"; goto failed; }
        if (ui->view.waiting) {
            int allow = approval_id == ui->view.approval.id && strcmp(ui->encoded, challenge) == 0;
            message = mu_tui_worker_respond(worker, run_id, ui->view.approval.id, allow) ?
                (allow ? accepted : "Request denied") : "Stale approval response rejected";
            ui->approval = (mu_tui_editor_t){0}; continue;
        }
        if (strncmp(ui->encoded, "/queue", 6) == 0 && (ui->encoded[6] == 0 || ui->encoded[6] == ' ')) {
            message = queue_command(ui, can_queue);
            ui->queue_panel = 1; help = 0; ui->setup.panel = 0; follow = 1;
            continue;
        }
        if (ui->encoded[0] == '/') {
            mu_tui_setup_action_t action;
            const char *setup_message = mu_tui_setup_command(&ui->setup, ui->encoded, session == NULL, &action);
            mu_tui_recall_end(&ui->recall);
            if (action != MU_SETUP_UNKNOWN) {
                options = ui->setup.options; message = setup_message;
                help = 0; follow = 0; scroll = 0;
                if (action == MU_SETUP_LOGIN && login) {
                    /* Typeahead that submitted /login cannot confirm it. */
                    if (!mu_terminal_fresh_input(terminal)) { error = "Cannot prepare sign-in selection"; goto failed; }
                    ui->menu = (mu_tui_menu_t){.items = methods, .count = sizeof(methods) / sizeof(*methods), .kind = MU_MENU_LOGIN};
                    message = NULL;
                } else if (action == MU_SETUP_MODELS || action == MU_SETUP_THINKING) {
                    message = mu_tui_picker_open(&ui->picker, &ui->menu, &ui->setup, action);
                }
                ui->input = (mu_tui_editor_t){0}; continue;
            }
            if (strcmp(ui->encoded, "/quit") == 0) exit_requested = 1;
            else if (strcmp(ui->encoded, "/help") == 0) { help = 1; follow = 0; scroll = 0; message = NULL; }
            else if (strcmp(ui->encoded, "/tools") == 0) message = "Usage: /tools compact|full|raw (display only; approval is always complete)";
            else if (strcmp(ui->encoded, "/tools compact") == 0 || strcmp(ui->encoded, "/tools full") == 0 || strcmp(ui->encoded, "/tools raw") == 0) {
                ui->tools = strcmp(ui->encoded, "/tools full") == 0 ? MU_TUI_TOOLS_FULL :
                    strcmp(ui->encoded, "/tools raw") == 0 ? MU_TUI_TOOLS_RAW : MU_TUI_TOOLS_COMPACT;
                message = "Tool display changed; stored history and approval unchanged";
                help = 0; ui->setup.panel = 0; follow = 0; scroll = 0;
            }
            else if (strcmp(ui->encoded, "/clear") == 0) {
                from = ui->view.committed.count; pending_from = ui->view.pending.count;
                help = 0; ui->setup.panel = 0; ui->queue_panel = 0; scroll = 0; message = "Display cleared; task history unchanged";
            }
            else if (strcmp(ui->encoded, "/new") == 0) {
                mu_tui_queue_pause(&ui->queue);
                if (worker != NULL && !ui->view.done) message = "Cancel and wait for cleanup before /new";
                else {
                    if (mu_tui_worker_close(worker) != 0) { error = "Worker cleanup incomplete; owner retained until exit"; worker = NULL; retained = 1;
#ifdef MU_WITH_RUN
                        provider = NULL;
#endif
                        goto failed;
                    }
                    worker = NULL;
                    if (mu_conversation_close(session) != 0) {
                        error = "Session cleanup incomplete; owner retained until exit"; session = NULL; retained = 1;
#ifdef MU_WITH_RUN
                        provider = NULL;
#endif
                        goto failed;
                    }
                    session = NULL;
#ifdef MU_WITH_RUN
                    mu_provider_close(provider); provider = NULL;
#endif
                    ui->view = (mu_tui_snapshot_t){0}; approval_id = from = pending_from = scroll = 0; ui->setup.panel = 0;
                    memset(&ui->recall, 0, sizeof(ui->recall)); ui->queue_panel = 0;
                    help = 0; follow = 0; message = "New empty session; no prior context is sent";
                }
            } else message = "Unknown slash command; not sent to the model";
            ui->input = (mu_tui_editor_t){0}; continue;
        }
        if (ui->encoded[0] == '!') { message = "User Shell mode is not implemented; input not sent"; continue; }
        if (ui->encoded[0] == 0) continue;
        if (worker != NULL && !ui->view.done) { message = "Run in progress; use /queue add TEXT explicitly, or wait. Input retained"; continue; }
        if (mu_tui_queue_armed(&ui->queue)) {
            message = "Pending follow-ups have priority; /queue pause or /queue clear before manual submit"; continue;
        }
submit:
        if (*cancel) { result = 130; break; }
        if (session != NULL && ((worker != NULL && !ui->view.continuable) || !mu_conversation_ready(session))) {
            mu_tui_queue_pause(&ui->queue);
            message = "Session stopped; use /new. No task was replayed"; continue;
        }
        message = mu_tui_setup_ready(&ui->setup);
        if (message != NULL) { mu_tui_queue_pause(&ui->queue); continue; }
        if (run_id == (size_t)-1) { error = "Run identity exhausted"; goto failed; }
        options.text = queued ? mu_tui_queue_get(&ui->queue, 0) : ui->encoded;
        if (worker != NULL) {
            if (mu_tui_worker_close(worker) != 0) {
                error = "Worker cleanup incomplete; owner retained until exit"; retained = 1; worker = NULL; goto failed;
            }
            worker = NULL;
            /* Keep a quiescent borrowed view if thread creation fails. Once the
             * next worker starts, only its immutable mirror may be displayed. */
            ui->view.committed = mu_conversation_context(session);
            ui->view.result.context = ui->view.committed;
            ui->view.pending = ui->view.result.pending = (mu_context_t){NULL, 0};
        }
        if (session == NULL) {
            if (demo) model = mu_tui_demo_model();
#ifdef MU_WITH_RUN
            else {
                selection = (mu_provider_options_t){options.provider, options.model, mu_task_policy(NULL), options.requests, (uint32_t)options.max_tokens, options.effort};
                provider = mu_provider_open(&selection, &model, &error);
                if (provider == NULL) { message = error; error = NULL; continue; }
            }
#endif
            session = mu_conversation_open(&options, &model, &error);
            if (session == NULL) {
#ifdef MU_WITH_RUN
                mu_provider_close(provider); provider = NULL;
#endif
                message = error; error = NULL; continue;
            }
        }
        if (*cancel) { result = 130; break; }
        worker = mu_tui_worker_start_session(&options, session, run_id + 1, &error);
        if (worker == NULL) { mu_tui_queue_pause(&ui->queue); message = error; error = NULL; continue; }
        ++run_id;
        /* start_session copied the exact task. Only now consume the queue head
         * and record the accepted input, never the /queue command itself. */
        options.text = NULL;
        if (queued && !mu_tui_queue_take(&ui->queue, &ui->input)) { error = "Queued input acceptance mismatch"; goto failed; }
        if (!mu_tui_recall_record(&ui->recall, &ui->input)) { error = "Cannot retain submitted input"; goto failed; }
        mu_tui_worker_snapshot(worker, &ui->view); approval_id = pending_from = 0;
        ui->input = (mu_tui_editor_t){0}; ui->setup.panel = 0; ui->queue_panel = 0; help = 0; follow = 1; message = NULL;
    }
    goto done;
render_failed:
    if (drawn == MU_TERMINAL_CANCELLED) { result = 130; error = NULL; goto done; }
failed:
    result = 1;
    if (worker != NULL) mu_tui_worker_cancel(worker, 1);
done:
    if (!retained && mu_tui_worker_close(worker) != 0) {
        result = 1; retained = 1; error = "Worker cleanup incomplete; resources/configuration retained until process exit";
    }
    if (!retained && mu_conversation_close(session) != 0) {
        result = 1; retained = 1; error = "Session cleanup incomplete; resources/configuration retained until process exit";
    }
#ifdef MU_WITH_RUN
    if (!retained) mu_provider_close(provider);
#endif
    {
        int restored = mu_terminal_close(terminal);
        char diagnostic[384];
        if (!restored) result = 1;
        /* One bounded diagnostic preserves both the initial error and restoration
         * failure without multiplying the output timeout on a blocked TTY. */
        if (error != NULL || !restored) {
            (void)snprintf(diagnostic, sizeof(diagnostic), "%s%s\n", error != NULL ? error : "",
                restored ? "" : "; terminal restoration failed");
            notice(diagnostic);
        }
    }
    /* Retained workers/providers may still borrow setup-owned model/path strings. */
    if (!retained) free(ui);
    return result;
}
