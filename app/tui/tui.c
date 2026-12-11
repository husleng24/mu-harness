#define _POSIX_C_SOURCE 200809L
#include "tui.h"
#include "terminal.h"
#include "worker.h"
#include "demo.h"
#include "setup.h"
#include "shared/posix_output.h"
#include "shared/json.h"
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

/* Each input byte needs at most four display scalars; extra space covers record
 * labels and the duplicated approval preview. No transcript grows without bound. */
#define VIEW_CAP (4u * (MU_TASK_BYTES + MU_TASK_ACTION_BYTES + MU_CONTEXT_TASK_CAP) + 65536u)
typedef struct {
    mu_tui_setup_t setup;
    char configuration[16384];
    mu_tui_editor_t input, approval, paste;
    mu_tui_snapshot_t view;
    wchar_t *body;
    size_t used;
    char prompt[MU_CONTEXT_TASK_CAP + 1u], encoded[MU_CONTEXT_TASK_CAP + 1u];
} ui_t;
static void notice(const char *text)
{
    uint64_t now = mu_posix_now_ms();
    if (now < UINT64_MAX - 1000) (void)mu_posix_notice(stderr, text, now + 1000, NULL);
}
static int add(ui_t *ui, mu_bytes_t text) { return mu_tui_text(ui->body, VIEW_CAP, &ui->used, text); }
static int literal(ui_t *ui, const char *text) { return add(ui, (mu_bytes_t){(const unsigned char *)text, strlen(text)}); }
static const char *finish_name(mu_finish_reason_t reason)
{
    switch (reason) {
    case MU_COMPLETED: return "COMPLETED (protocol; verify goal)";
    case MU_REFUSED: return "REFUSED";
    case MU_CANCELLED: return "CANCELLED (side effects may remain)";
    case MU_MODEL_FAILURE: return "MODEL FAILURE";
    case MU_BUDGET_EXHAUSTED: return "BUDGET EXHAUSTED";
    case MU_CAPACITY_EXHAUSTED: return "CAPACITY EXHAUSTED";
    case MU_RUNTIME_ERROR: return "KERNEL RUNTIME ERROR";
    }
    return "UNKNOWN OUTCOME";
}
static int record(ui_t *ui, const mu_record_t *r)
{
    char label[160];
    if (r->kind == MU_RECORD_USER) {
        mu_json_t envelope = {0};
        yyjson_val *task;
        int ok;
        if (!mu_json_read(&envelope, r->data.user.data, r->data.user.size, MU_TASK_BYTES)) return 0;
        task = yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "task");
        ok = yyjson_is_str(task) && literal(ui, "\n[user]\n") &&
            add(ui, (mu_bytes_t){(const unsigned char *)yyjson_get_str(task), yyjson_get_len(task)}) && literal(ui, "\n");
        mu_json_close(&envelope); return ok;
    }
    if (r->kind == MU_RECORD_DECISION) {
        if (r->data.decision.text.size == 0) return 1;
        return literal(ui, "\n[assistant]\n") && add(ui, r->data.decision.text) && literal(ui, "\n");
    }
    if (r->kind == MU_RECORD_ACTION) {
        (void)snprintf(label, sizeof(label), "\n[proposed turn=%zu model=%zu action=%zu] ", r->run_id, r->request_id, r->data.action.id);
        return literal(ui, label) && add(ui, r->data.action.name) && literal(ui, "\n") && add(ui, r->data.action.arguments) && literal(ui, "\n");
    }
    (void)snprintf(label, sizeof(label), "\n[observation turn=%zu request=%zu %s]\n", r->run_id, r->request_id,
        r->data.observation.status == MU_ACTION_OK ? "OK" : r->data.observation.status == MU_ACTION_DENIED ? "DENIED" : "ERROR");
    return literal(ui, label) && add(ui, r->data.observation.output) && literal(ui, "\n");
}
static int transcript(ui_t *ui, size_t from, size_t pending_from, int help, int demo)
{
    size_t i;
    ui->used = 0; ui->body[0] = 0;
    if (!literal(ui, demo ? "OFFLINE DEMO -- real local tools, no model/network\n" : "mu workbench -- continue the conversation after completion\n")) return 0;
    if (!literal(ui, "Bounded session. Protocol completion is not goal verification.\n")) return 0;
    if (help || ui->setup.panel) {
        if (!mu_tui_setup_describe(&ui->setup, ui->configuration, sizeof(ui->configuration)) ||
            !literal(ui, ui->configuration)) return 0;
    }
    if (help && !literal(ui,
        "Enter submits; Ctrl-J inserts newline; Left/Right/Home/End edit; Ctrl-U clears input.\n"
        "PgUp/PgDn scroll; End on empty input follows latest. Esc cancels; Ctrl-D exits.\n"
        "/help | /status | /model | /permissions | /limits REQUESTS STEPS | /login | /settings save\n"
        "Tab completes commands without submitting. /clear hides display; /new starts an empty session; /quit exits.\n"
        "After successful completion, type a follow-up. Other outcomes require /new; no replay or input queue.\n"
        "Bracketed paste inserts text only; it never submits or approves. No Shell or saved sessions.\n"
        "Writes/exec require enabled capabilities AND fresh per-request approval. This is not a sandbox.\n")) return 0;
    if (help && demo && !literal(ui, "Demo tasks: read PATH | write PATH TEXT (creates only) | wait (sleep 30).\n")) return 0;
    for (i = from; i < ui->view.committed.count; ++i) if (!record(ui, &ui->view.committed.records[i])) return 0;
    if (ui->view.pending.count > pending_from) {
        if (!literal(ui, "\n[UNCOMMITTED DIAGNOSTICS -- not model history]\n")) return 0;
        for (i = pending_from; i < ui->view.pending.count; ++i) if (!record(ui, &ui->view.pending.records[i])) return 0;
    }
    if (ui->view.error != NULL && (!literal(ui, "\n[notice] ") || !literal(ui, ui->view.error) || !literal(ui, "\n"))) return 0;
    if (ui->view.waiting) {
        const mu_action_t *action = &ui->view.approval.data.action.action;
        if (!literal(ui, "\n[AUTHORIZATION -- review complete parameters; scroll if needed]\n") ||
            !add(ui, action->name) || !literal(ui, "\n") || !add(ui, action->arguments) || !literal(ui, "\n")) return 0;
    }
    return 1;
}
static void edit_key(mu_tui_editor_t *e, mu_tui_input_t key, const char **message)
{
    switch (key.kind) {
    case MU_KEY_LEFT: if (e->cursor) --e->cursor; break;
    case MU_KEY_RIGHT: if (e->cursor < e->length) ++e->cursor; break;
    case MU_KEY_HOME: e->cursor = 0; break;
    case MU_KEY_END: e->cursor = e->length; break;
    case MU_KEY_BACKSPACE: mu_tui_editor_delete(e, 1); break;
    case MU_KEY_DELETE: mu_tui_editor_delete(e, 0); break;
    case MU_KEY_TEXT:
        if (key.text == 21) *e = (mu_tui_editor_t){0};
        else if (!mu_tui_editor_insert(e, &key.text, 1)) *message = "Input rejected: unsupported character or 16384-byte limit";
        break;
    default: break;
    }
}
static const char *complete(mu_tui_editor_t *editor, char *encoded)
{
    static const char *const choices[] = {
        "/help", "/status", "/model ", "/permissions read", "/permissions none",
        "/permissions write on", "/permissions write off", "/permissions exec on", "/permissions exec off",
        "/limits ", "/login", "/settings save", "/clear", "/new", "/quit"
    };
    const char *match = NULL;
    char text[64];
    size_t i, common = 0, length, count = 0;
    if (editor->cursor != editor->length || !mu_tui_editor_utf8(editor, encoded)) return "Tab completion requires the cursor at the end";
    length = strlen(encoded);
    if (length == 0 || encoded[0] != '/') return "Tab completes slash commands; /help lists commands";
    for (i = 0; i < sizeof(choices) / sizeof(choices[0]); ++i) if (strncmp(choices[i], encoded, length) == 0) {
        size_t j;
        if (match == NULL) { match = choices[i]; common = strlen(match); }
        else { for (j = 0; j < common && match[j] == choices[i][j]; ++j) {} common = j; }
        ++count;
    }
    if (match == NULL) return "No matching command; nothing submitted";
    if (common > length && common < sizeof(text)) {
        memcpy(text, match, common); text[common] = 0;
        if (!mu_tui_editor_set(editor, text)) return "Cannot insert command completion";
    }
    return count == 1 ? "Command completed; Enter submits separately" : "Multiple matches; type more or use /help. Permissions: read|none|write on|off|exec on|off";
}
int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    mu_task_options_t options;
    mu_model_adapter_t model;
    mu_tui_worker_t *worker = NULL;
    mu_session_t *session = NULL;
    mu_terminal_t *terminal = NULL;
    mu_terminal_result_t drawn = MU_TERMINAL_OK;
#ifdef MU_WITH_RUN
    mu_provider_t *provider = NULL;
    mu_provider_options_t selection;
#endif
    ui_t *ui = NULL;
    const char *error = NULL, *message = NULL;
    char status[256], challenge[80], nonce[17] = {0};
    size_t run_id = 0, approval_id = 0, from = 0, pending_from = 0, scroll = 0, page = 1;
    size_t previous_count = (size_t)-1, previous_pending = 0;
    int previous_done = 0, previous_waiting = 0, previous_cancel = 0;
    int demo = 0, retained = 0;
    int result = 0, follow = 0, help = 1, dirty = 1, small = 0, pasting = 0, bad_paste = 0, exit_requested = 0;
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO)) {
        notice("TUI requires stdin/stdout on the same foreground TTY; use mu run explicitly for noninteractive work. No input was sent.\n");
        return 1;
    }
    if (setlocale(LC_ALL, "") == NULL || (strcasecmp(nl_langinfo(CODESET), "UTF-8") != 0 && strcasecmp(nl_langinfo(CODESET), "UTF8") != 0)) {
        notice("TUI requires a UTF-8 locale.\n"); return 2;
    }
    if (*cancel) return 130;
    ui = calloc(1, sizeof(*ui));
    if (ui == NULL || (ui->body = calloc(VIEW_CAP, sizeof(wchar_t))) == NULL) { error = "Cannot allocate bounded UI storage"; goto failed; }
    error = mu_tui_setup_init(&ui->setup, argc, argv);
    if (error != NULL) goto failed;
    options = ui->setup.options; demo = ui->setup.demo;
    if (options.text != NULL && !mu_tui_editor_set(&ui->input, options.text)) { error = "Initial draft is not supported UTF-8 text"; goto failed; }
    terminal = mu_terminal_open(cancel, &error);
    if (terminal == NULL) {
        if (error == NULL) { result = 130; goto done; }
        goto failed;
    }
    while (!exit_requested) {
        mu_tui_input_t key;
        mu_tui_editor_t *editor;
        int fresh = 0;
        if (*cancel) { result = 130; break; }
        if (worker != NULL) mu_tui_worker_snapshot(worker, &ui->view);
        if (ui->view.waiting && approval_id != ui->view.approval.id) {
            ui->approval = (mu_tui_editor_t){0}; follow = 1; dirty = 1;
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
            if (ui->view.waiting) {
                (void)snprintf(challenge, sizeof(challenge), "yes %zu:%zu %s", run_id, ui->view.approval.id, nonce);
                if (approval_id == ui->view.approval.id)
                    (void)snprintf(status, sizeof(status), "APPROVAL: type %s | Enter otherwise denies", challenge);
                else (void)snprintf(status, sizeof(status), "APPROVAL: finish paste before fresh input");
            } else if (ui->view.done) {
                if (ui->view.fault) (void)snprintf(status, sizeof(status), "FRONTEND FAILURE | /new or /quit");
                else if (ui->view.result.error != MU_HOST_NO_ERROR)
                    (void)snprintf(status, sizeof(status), "HOST FAILURE error=%d stage=%d | /new or /quit", (int)ui->view.result.error, (int)ui->view.result.stage);
                else (void)snprintf(status, sizeof(status), "%s | run=%zu | %s", ui->view.result.has_finish ? finish_name(ui->view.result.finish) : "CANCELLED before execution", run_id,
                    ui->view.continuable ? "Enter follow-up | /new resets" : "session stopped; /new");
            } else if (worker != NULL) (void)snprintf(status, sizeof(status), "%s | run=%zu steps=%zu requests=%zu", ui->view.cancelled ? "CANCELLING" : "RUNNING", run_id, options.steps, options.requests);
            else (void)snprintf(status, sizeof(status), "READY | %s | steps=%zu requests=%zu",
                demo ? "offline demo" : mu_tui_setup_ready(&ui->setup) == NULL ? "configured; credentials checked on submit" : "setup required; /model /permissions", options.steps, options.requests);
            if (!transcript(ui, from, pending_from, help, demo)) { error = "Transcript display capacity exhausted"; goto failed; }
            if (fresh) {
                drawn = mu_terminal_draw(terminal, ui->body, ui->used, editor, "Preparing fresh approval input...",
                    "Review parameters; the approval challenge follows input reset", follow, &scroll, &page, &small);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot render authorization parameters"; goto render_failed; }
                if (!mu_terminal_fresh_input(terminal)) { error = "Cannot establish fresh authorization input"; goto failed; }
            }
            /* Reveal the nonce only after flushing old input; fresh responses
             * cannot be discarded by a flush performed after this frame. Put
             * the complete challenge in the wrapped body as well: a narrow
             * status line must not hide part of an authorization requirement. */
            if (ui->view.waiting && approval_id == ui->view.approval.id &&
                (!literal(ui, "\nApprove exactly (Enter otherwise denies):\n") ||
                 !literal(ui, challenge) || !literal(ui, "\n"))) {
                error = "Authorization display capacity exhausted"; goto failed;
            }
            drawn = mu_terminal_draw(terminal, ui->body, ui->used, editor, status,
                message != NULL ? message : "Enter submit | Ctrl-J newline | PgUp/PgDn scroll | /help | Ctrl-D exit", follow, &scroll, &page, &small);
            if (drawn != MU_TERMINAL_OK) { error = "Terminal rendering failed"; goto render_failed; }
            dirty = 0;
        }
        key = mu_terminal_read(terminal);
        if (key.kind == MU_KEY_ERROR) { error = "Terminal input disconnected or failed"; goto failed; }
        if (key.kind == MU_KEY_NONE) continue;
        dirty = 1;
        if (key.kind == MU_KEY_RESIZE) continue;
        /* Paste is a separate atomic insertion, never a command/approval stream.
         * Even control bytes inside it cannot invoke quit, submit or cancel. */
        if (key.kind == MU_KEY_PASTE_BEGIN) {
            if (pasting) bad_paste = 1;
            else { pasting = 1; bad_paste = ui->view.waiting || small; ui->paste = (mu_tui_editor_t){0}; }
            continue;
        }
        if (pasting) {
            if (key.kind == MU_KEY_PASTE_END) {
                if (bad_paste || !mu_tui_editor_insert(editor, ui->paste.text, ui->paste.length)) message = "Paste rejected (approval, unsupported data or capacity); nothing inserted";
                else message = "Pasted text only; press Enter separately to submit";
                pasting = 0;
            } else {
                wchar_t ch = key.kind == MU_KEY_ENTER ? L'\n' : key.text;
                if ((key.kind != MU_KEY_ENTER && key.kind != MU_KEY_TEXT) || !mu_tui_editor_insert(&ui->paste, &ch, 1)) bad_paste = 1;
            }
            continue;
        }
        if (key.kind == MU_KEY_PASTE_END) { message = "Unexpected paste terminator ignored"; continue; }
        if ((key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4)) || key.kind == MU_KEY_ESCAPE) {
            if (worker != NULL && !ui->view.done) mu_tui_worker_cancel(worker, 0);
            if (key.kind == MU_KEY_TEXT && key.text == 4) exit_requested = 1;
            else if (worker == NULL || ui->view.done) ui->input = (mu_tui_editor_t){0};
            continue;
        }
        if (small) { message = "Resize before editing or authorizing"; continue; }
        if (key.kind == MU_KEY_PAGE_UP) { follow = 0; scroll = scroll > page ? scroll - page : 0; continue; }
        if (key.kind == MU_KEY_PAGE_DOWN) { if (scroll <= (size_t)-1 - page) scroll += page; continue; }
        if (key.kind == MU_KEY_END && editor->length == 0) { follow = 1; continue; }
        if (key.kind == MU_KEY_TEXT && key.text == L'\t' && !ui->view.waiting) {
            message = complete(editor, ui->encoded); continue;
        }
        if (key.kind != MU_KEY_ENTER) { edit_key(editor, key, &message); continue; }
        if (!mu_tui_editor_utf8(editor, ui->encoded)) { error = "Editor encoding failed"; goto failed; }
        if (ui->view.waiting) {
            int allow = strcmp(ui->encoded, challenge) == 0;
            message = mu_tui_worker_respond(worker, run_id, ui->view.approval.id, allow) ?
                (allow ? "Approval accepted for this request only" : "Request denied") : "Stale approval response rejected";
            ui->approval = (mu_tui_editor_t){0}; continue;
        }
        if (ui->encoded[0] == '/') {
            int handled;
            const char *setup_message = mu_tui_setup_command(&ui->setup, ui->encoded, session == NULL, &handled);
            if (handled) {
                options = ui->setup.options; message = setup_message;
                help = 0; follow = 0; scroll = 0;
                ui->input = (mu_tui_editor_t){0}; continue;
            }
            if (strcmp(ui->encoded, "/quit") == 0) exit_requested = 1;
            else if (strcmp(ui->encoded, "/help") == 0) { help = 1; follow = 0; scroll = 0; }
            else if (strcmp(ui->encoded, "/clear") == 0) {
                from = ui->view.committed.count; pending_from = ui->view.pending.count;
                help = 0; ui->setup.panel = 0; scroll = 0; message = "Display cleared; task history unchanged";
            }
            else if (strcmp(ui->encoded, "/new") == 0) {
                if (worker != NULL && !ui->view.done) message = "Cancel and wait for cleanup before /new";
                else {
                    if (mu_tui_worker_close(worker) != 0) { error = "Worker cleanup incomplete; owner retained until exit"; worker = NULL; retained = 1;
#ifdef MU_WITH_RUN
                        provider = NULL;
#endif
                        goto failed;
                    }
                    worker = NULL;
                    if (mu_session_close(session) != 0) {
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
                    help = 1; follow = 0; message = "New empty session; no prior context is sent";
                }
            } else message = "Unknown slash command; not sent to the model";
            ui->input = (mu_tui_editor_t){0}; continue;
        }
        if (ui->encoded[0] == '!') { message = "User Shell mode is not implemented; input not sent"; continue; }
        if (worker != NULL && !ui->view.done) { message = "Run in progress; no input queue. Cancel or wait before submitting"; continue; }
        if (session != NULL && ((worker != NULL && !ui->view.continuable) || !mu_session_ready(session))) {
            message = "Session stopped; use /new. No task was replayed"; continue;
        }
        if (ui->encoded[0] == 0) continue;
        message = mu_tui_setup_ready(&ui->setup);
        if (message != NULL) continue;
        if (run_id == (size_t)-1) { error = "Run identity exhausted"; goto failed; }
        strcpy(ui->prompt, ui->encoded); options.text = ui->prompt;
        if (worker != NULL) {
            if (mu_tui_worker_close(worker) != 0) {
                error = "Worker cleanup incomplete; owner retained until exit"; retained = 1; worker = NULL; goto failed;
            }
            worker = NULL;
            /* Keep a quiescent borrowed view if thread creation fails. Once the
             * next worker starts, only its immutable mirror may be displayed. */
            ui->view.committed = mu_session_context(session);
            ui->view.result.context = ui->view.committed;
            ui->view.pending = ui->view.result.pending = (mu_context_t){NULL, 0};
        }
        if (session == NULL) {
        if (demo) model = mu_tui_demo_model();
#ifdef MU_WITH_RUN
        else {
            selection = (mu_provider_options_t){options.provider, options.model, mu_task_policy(), options.requests, (uint32_t)options.max_tokens, options.effort};
            provider = mu_provider_open(&selection, &model, &error);
            if (provider == NULL) { message = error; error = NULL; continue; }
        }
#endif
            session = mu_session_open(&options, &model, &error);
            if (session == NULL) {
#ifdef MU_WITH_RUN
                mu_provider_close(provider); provider = NULL;
#endif
                message = error; error = NULL; continue;
            }
        }
        worker = mu_tui_worker_start_session(&options, session, ++run_id, &error);
        if (worker == NULL) { message = error; error = NULL; continue; }
        mu_tui_worker_snapshot(worker, &ui->view); approval_id = pending_from = 0;
        ui->input = (mu_tui_editor_t){0}; ui->setup.panel = 0; help = 0; follow = 1; message = NULL;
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
    if (!retained && mu_session_close(session) != 0) {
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
    if (ui != NULL && !retained) { free(ui->body); free(ui); }
    return result;
}
