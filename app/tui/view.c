#include "view.h"
#include "tools/mcp.h"
#include "catalog.h"
#include "activity.h"
#include "shared/json.h"
#include <stdio.h>
#include <string.h>

static size_t capacity(const mu_tui_page_t *p) { return sizeof(p->body) / sizeof(*p->body); }
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int add(mu_tui_page_t *p, mu_bytes_t text) { return mu_tui_text(p->body, capacity(p), &p->used, text); }
static int literal(mu_tui_page_t *p, const char *s) { return add(p, bytes(s)); }
static int activity_line(void *page, const char *text) { return literal(page, text); }

/* Only this boundary assigns a role. Embedded line breaks in a tool payload
 * cannot create another role, even if its text looks like a permission prompt. */
static int block(mu_tui_page_t *p, mu_view_role_t role, int gap)
{
    if (p->count == sizeof(p->marks) / sizeof(*p->marks)) return 0;
    if (gap && !literal(p, "\n")) return 0;
    p->marks[p->count++] = (mu_view_mark_t){p->used, role};
    return 1;
}
static int heading(mu_tui_page_t *p, const char *name)
{
    return block(p, MU_VIEW_TITLE, 1) && literal(p, name) && literal(p, "\n");
}
static int commands(mu_tui_page_t *p)
{
    return heading(p, "Session") && literal(p,
        "/model    /thinking    /permissions    /login    /status    /settings save\n"
        "/limits REQUESTS STEPS    /new  reset session    /quit  exit\n"
        "/tools compact | full | raw    /activity  inspect operations    /clear  hide transcript only\n"
#ifdef MU_WITH_STORE
        "/sessions    Browse local sessions    /sessions enable    Review saving and retention\n"
        "/resume [ID]    Preview saved turns    /resume send TASK    Continue with this history\n"
#endif
        "!cmd  share output next task    !!cmd  local only    /shell [NUMBER]    /shell clear\n"
        "Ctrl-V or /image  paste PNG    /image PATH  workspace PNG    Esc  remove before send\n"
        "/handoff TURN REQUEST    Preview one result before /new    /handoff clear\n") &&
        heading(p, "Follow-ups") && literal(p,
        "/queue add TEXT   Send after completion and an empty draft (up to 4)\n"
        "/queue   List pending    /queue pause    /queue take    /queue clear\n"
        "/steer add TEXT   Once in this Run after tools    /steer take | clear if unused\n"
        "Esc pauses and cancels active work. Denial, failure or /new pauses.\n") &&
        heading(p, "Editing") && literal(p,
        "/  commands    @path Tab  list names    Up / Down  select    Esc  close menu\n"
        "Enter  send or fill a partial command    Ctrl-J  newline\n"
        "Arrows  move    Home / End  line    Ctrl-Home / End  draft\n"
        "Ctrl-Left / Right  word    Ctrl-W  delete word    Ctrl-K  cut to end\n"
        "Ctrl-U  clear    Ctrl-P / N  recall or restore    Ctrl-D  exit\n"
        "PgUp / PgDn  scroll    End on empty input  follow latest\n") &&
        heading(p, "Review") && literal(p,
        "/track PATH    /diff [PATH]    /check ACTUAL REFERENCE    /checks  local snapshots\n"
        "/plan GOAL    /plan revise TEXT    /plan accept    /plan start    /plan discard\n"
        "/skills [ID]    preview enabled methods    /skills use ID TASK    include a method\n"
        "/jobs enable    /jobs start COMMAND    /jobs pty COMMAND    /jobs   controls and logs\n"
        "/continue [N]    preview in-memory restart    /review    reconcile a local effect\n"
        "Regular paste inserts text only. Writes and commands need fresh approval.\n"
        "Cancellation does not undo changes. This is not a sandbox.\n");
}
static int welcome(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    const mu_tui_setup_t *s = v->setup;
    char config[16384];
    if (!mu_tui_setup_describe(s, config, sizeof(config)) || !block(p, MU_VIEW_TITLE, 1) || !literal(p, config)) return 0;
    if (v->saving && *v->saving && (s->panel == MU_TUI_STATUS_PANEL || !s->panel) &&
        (!literal(p, v->saving) || !literal(p, "\n"))) return 0;
    if (s->panel == MU_TUI_STATUS_PANEL && v->snapshot->committed.count) {
        int n = snprintf(config, sizeof(config), "In memory    %zu/%u records    %zu/%u bytes\n",
            v->snapshot->committed.count, MU_TASK_RECORDS, v->snapshot->committed_bytes, MU_TASK_BYTES);
        if (n < 0 || (size_t)n >= sizeof(config) || !literal(p, config)) return 0;
    }
    if (s->panel == MU_TUI_STATUS_PANEL && (!v->active || v->snapshot->done) && s->options.receipt &&
        *s->options.receipt->resources && (!literal(p, "Last job observations    /jobs to refresh\n") ||
        !literal(p, s->options.receipt->resources))) return 0;
    if (s->panel == MU_TUI_STATUS_PANEL && p->usage[0]) {
        if (v->active && !v->snapshot->done) {
            if (!literal(p, "HTTP attempts: pending until the Run stops\n")) return 0;
        } else if (v->snapshot->done) {
            size_t limit = v->limit ? v->limit : s->options.requests;
            size_t remaining = v->attempts < limit ? limit - v->attempts : 0;
            int n;
            if (s->options.receipt && s->options.receipt->budget.granted)
                remaining = mu_budget_left(s->options.receipt->budget);
            n = snprintf(config, sizeof(config), "%sHTTP attempts: %zu/%zu this session    %zu remaining\n",
                s->options.scope.delegate ? "Parent " : "",v->attempts,limit,remaining);
            if (n < 0 || (size_t)n >= sizeof(config) || !literal(p, config)) return 0;
            if (s->options.receipt && !s->demo) {
                mu_budget_t b = s->options.receipt->budget;
                n = snprintf(config, sizeof(config), "Task    %zu granted    %zu charged    %zu held    %zu left\n",
                    b.granted, b.charged, b.held, mu_budget_left(b));
                if (n < 0 || (size_t)n >= sizeof(config) || !literal(p, config)) return 0;
            }
        }
        return heading(p, "Tokens") && literal(p, p->usage) && literal(p,
            "\nCtx = last response input + output; ~left uses the local model window.\n"
            "In / Out = session totals. ? means unavailable.\n");
    }
    if (s->panel) return 1;
    if (s->demo && s->options.allow_read)
        return heading(p, "Try a local task") && literal(p, "read PATH    write PATH TEXT (create only)    wait (sleep 30)\n");
    if (mu_tui_setup_ready(s) == NULL) {
        if (!heading(p, "Ready to start")) return 0;
    } else {
        if (!heading(p, "Get started")) return 0;
        if (!s->demo && !literal(p, "/model   Choose model     /thinking   Set level     /login   Sign in\n"
            "/model PROVIDER MODEL    Enter a custom ID\n")) return 0;
        if (!s->options.allow_read && !literal(p, "/permissions read        Allow this workspace for this process\n")) return 0;
    }
    return literal(p, s->demo ? "The offline demo never sends data to a service.\n" :
        "On submit, tasks, root AGENTS.md, directory rules and tool results may go to the provider.\n");
}
static int user(mu_tui_page_t *p, const mu_record_t *record)
{
    mu_bytes_t data = record->data.user;
    mu_json_t envelope = {0};
    yyjson_val *task;
    char label[64] = "";
    int ok;
    if (record->kind == MU_RECORD_STEERING)
        (void)snprintf(label, sizeof(label), "Instruction for request #%zu\n", record->request_id);
    if (!mu_json_read(&envelope, data.data, data.size, MU_TASK_BYTES)) {
        mu_json_close(&envelope); return 0;
    }
    task = yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "task");
    ok = yyjson_is_str(task) && block(p, MU_VIEW_USER, 1) && literal(p, label) &&
        add(p, (mu_bytes_t){(const unsigned char *)yyjson_get_str(task), yyjson_get_len(task)}) && literal(p, "\n");
    if (ok && yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "handoff")) {
        yyjson_val *item = yyjson_arr_get_first(yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "handoff"));
        ok = literal(p, yyjson_equals_str(yyjson_obj_get(item, "kind"), "mu_session_history") ?
            "Included selected session history as unverified evidence\n" :
            "Included one unverified historical observation\n");
    }
    if (ok && yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "user_shell"))
        ok = literal(p, "Included one user shell report without the command\n");
    if (ok && yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "plan")) {
        yyjson_val *plan = yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "plan");
        ok = literal(p, yyjson_equals_str(yyjson_obj_get(plan, "mode"), "propose") ?
            "Plan mode    read-only\n" : "Executing an accepted plan    /plan to inspect\n");
    }
    if (ok && yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "skills")) {
        yyjson_val *skills = yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "skills");
        yyjson_val *active = yyjson_obj_get(skills, "active");
        const char *name = mu_json_string(yyjson_obj_get(active, "name"));
        const char *source = mu_json_string(yyjson_obj_get(active, "source"));
        if (name && source) ok = literal(p, "Selected skill    ") && literal(p, source) &&
            literal(p, ":") && literal(p, name) && literal(p, "\n");
        else ok = literal(p, "Included skill catalog    /skills for sources and warnings\n");
    }
    if (ok && yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "png_bytes"))
        ok = literal(p, "Included one PNG in this session\n");
    mu_json_close(&envelope); return ok;
}
/* Only decorate line prefixes within one decision. Never turn Markdown
 * into terminal commands, clickable links, UI roles or approval prompts. */
static int message(mu_tui_page_t *p, mu_bytes_t text)
{
    int code = 0;
    while (text.size) {
        const unsigned char *line = text.data, *lf = memchr(line, '\n', text.size);
        size_t bytes_on_line = lf ? (size_t)(lf - line) : text.size, n = bytes_on_line, skip = 0;
        if (lf && n && line[n - 1] == '\r') --n;
        if (n >= 3 && !memcmp(line, "```", 3) && (n == 3 || (!code && !memchr(line + 3, '`', n - 3)))) {
            if (!literal(p, code ? "└─" : n == 3 ? "┌─" : "┌─ ")) return 0;
            skip = 3; code = !code;
        } else if (code) {
            if (!literal(p, "│ ")) return 0;
        } else if (n >= 2 && (line[0] == '-' || line[0] == '*' || line[0] == '+') && line[1] == ' ') {
            if (!literal(p, "•")) return 0;
            skip = 1;
        } else if (n && line[0] == '#') {
            size_t level = 1;
            while (level < n && line[level] == '#') ++level;
            if (level <= 6 && level < n && line[level] == ' ') {
                for (skip = 0; skip < level; ++skip) if (!literal(p, "━")) return 0;
            }
        }
        if (!add(p, (mu_bytes_t){line + skip, n - skip})) return 0;
        if (!lf) break;
        if (!literal(p, "\n")) return 0;
        text.data += bytes_on_line + 1; text.size -= bytes_on_line + 1;
    }
    return 1;
}
static int records(mu_tui_page_t *p, const mu_tui_view_t *v, int committed)
{
    size_t i;
    mu_context_t ctx = committed ? v->snapshot->committed : v->snapshot->pending;
    size_t from = committed ? v->from : v->pending_from;
    mu_tui_tool_view_t mode = v->tools;
    for (i = from; i < ctx.count; ++i) {
        const mu_record_t *r = &ctx.records[i];
        if (r->kind == MU_RECORD_USER || r->kind == MU_RECORD_STEERING) {
            if (!user(p, r)) return 0;
        } else if (r->kind == MU_RECORD_DECISION) {
            mu_bytes_t text = r->data.decision.text;
            if (!text.size) continue;
            if (!block(p, MU_VIEW_ASSISTANT, 1)) return 0;
            /* The offline demo literally echoes its observation. Collapse only
             * that exact duplicate, never an independent provider response. */
            if (v->setup->demo && mode == MU_TUI_TOOLS_COMPACT && i > from &&
                ctx.records[i - 1].kind == MU_RECORD_OBSERVATION) {
                mu_bytes_t last = ctx.records[i - 1].data.observation.output;
                if (last.size == text.size && !memcmp(last.data, text.data, text.size))
                    text = bytes("Demo echo folded   /tools raw");
            }
            if (!(committed && mode != MU_TUI_TOOLS_RAW ? message(p, text) : add(p, text)) || !literal(p, "\n")) return 0;
        } else {
            mu_view_role_t role = r->kind == MU_RECORD_ACTION ? MU_VIEW_REQUEST :
                r->data.observation.status == MU_ACTION_OK ? MU_VIEW_OK : MU_VIEW_ERROR;
            /* Request IDs restart each turn. Only the current proposal has
             * its original arguments in the independent review below. */
            int reviewing = committed && r->kind == MU_RECORD_ACTION && v->snapshot->waiting &&
                r->run_id == ctx.records[ctx.count - 1].run_id &&
                r->request_id == v->snapshot->approval.data.action.model_request_id &&
                r->data.action.id == v->snapshot->approval.data.action.action.id;
            mu_tui_tool_source_t source = !committed ? MU_TUI_DIAGNOSTIC : reviewing ? MU_TUI_REVIEWING : MU_TUI_COMMITTED;
            if (!block(p, role, 0) || !mu_tui_tool_present(p->body, capacity(p), &p->used, r, mode, source)) return 0;
        }
    }
    return 1;
}
static int shell_page(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    const mu_tui_shell_t *s = v->shell;
    const mu_tui_shell_item_t *item = &s->items[s->visible - 1];
    int local = item->local;
    char title[112];
    const char *use = local ? "local only" : s->reviewing || s->worker || s->visible == s->pending ?
        "report for next manual task" : item->cancelled || item->error ? "local only" : "submitted with task";
    if (s->tree.owner) {
        if (!heading(p,"Detached Git worktree   local only")) return 0;
        if (s->worker) return literal(p,"Checking Git state. Esc cancels. Effects may remain.\n");
        return block(p,MU_VIEW_USER,1) && literal(p,s->tree.text) && block(p,MU_VIEW_REVIEW,1) &&
            (!v->challenge || (literal(p,"Approve exactly:\n") && literal(p,v->challenge) && literal(p,"\n")));
    }
    if (s->service) {
        if (!heading(p, "Start local MCP service   stdio   no sandbox") || !literal(p, "Workspace   ") ||
            !literal(p, v->setup->workspace) || !block(p, MU_VIEW_USER, 1) ||
            !literal(p, mu_mcp_command(v->setup->options.scope.mcp)) || !literal(p, "\n")) return 0;
        if (s->worker) return literal(p, "Discovering tools. Esc cancels; effects may remain.\n");
        return block(p, MU_VIEW_REVIEW, 1) &&
            literal(p, "Runs the displayed argv directly. Tool parameters need separate confirmation.\n") &&
            (!v->challenge || (literal(p, "Approve exactly:\n") && literal(p, v->challenge) && literal(p, "\n")));
    }
    (void)snprintf(title, sizeof(title), "User shell #%zu   %s   /bin/sh -c   %llu ms",
        s->visible, use, (unsigned long long)v->setup->options.command_timeout_ms);
    if (!heading(p, title) || !literal(p, "Workspace   ") || !literal(p, v->setup->workspace) ||
        !literal(p, "\n") || !block(p, MU_VIEW_USER, 1) || !literal(p, item->line) || !literal(p, "\n")) return 0;
    if (s->reviewing) {
        return block(p, MU_VIEW_REVIEW, 1) && literal(p, "Real system access. No sandbox or automatic retry.\n") &&
            literal(p, s->background == 2 ? "Background PTY. Echo and merged logs may include input. No secrets.\n" :
                s->background ? "Background pipes. Input is open. Sharing logs requires separate consent.\n" :
                local ? "Local record only. No model input.\n" :
                "Output may contain secrets. Report joins your next manual task. /shell clear discards it.\n") &&
            (!v->challenge || (literal(p, "Approve exactly:\n") && literal(p, v->challenge) && literal(p, "\n")));
    }
    if (s->worker) return literal(p, "Running user command. Esc cancels; effects may remain.\n");
    if (item->cancelled && !literal(p, "Cancellation requested; effects may remain. Report kept local.\n")) return 0;
    if (item->error) return block(p, MU_VIEW_ERROR, 1) && literal(p, item->error) && literal(p, "\n");
    return heading(p, "Process report   /shell NUMBER to inspect   /shell clear to discard local records") &&
        mu_tui_shell_present(p->body, capacity(p), &p->used, bytes(item->report), v->tools);
}
static int transcript(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    const mu_tui_snapshot_t *s = v->snapshot;
    size_t i;
    if (v->shell && v->shell->visible && !s->waiting) return shell_page(p, v);
    if (v->inspection && !s->waiting)
        return heading(p, "Task report    Local only") && block(p, MU_VIEW_PLAIN, 1) && literal(p, v->inspection);
    if (v->sessions && !s->waiting)
        return heading(p, "Sessions    Local only") && block(p, MU_VIEW_PLAIN, 1) && literal(p, v->sessions);
    if (v->handoff && !s->waiting) {
        char config[16384];
        return heading(p, "Selected observation   Preview only") &&
            mu_tui_setup_describe(v->setup, config, sizeof(config)) && literal(p, config) &&
            literal(p, "Other results, arguments, tasks and approvals omitted. Recheck current files.\n"
                       "Use /new, review model and /permissions read, then /handoff and /handoff send TASK.\n"
#ifdef MU_WITH_STORE
                       "Save or replace a local user note without expiry: /handoff save KEY VERSION REVISION /store\n"
#endif
                       "/handoff clear discards this selection. Ordinary tasks omit it.\n") &&
            block(p, MU_VIEW_PLAIN, 1) && literal(p, v->handoff) && literal(p, "\n");
    }
    if (v->activity && s->done && !s->waiting) {
        mu_host_result_t result = s->result;
        result.context = s->committed;
        result.pending = s->pending;
        if (!heading(p, "Session operations   /activity to return") ||
            !literal(p, "IDs restart each turn. Zero means no recorded request. A command exit does not verify the task.\n")) return 0;
        if (!mu_activity_visit(&result, NULL, activity_line, p) || s->fault)
            return block(p, MU_VIEW_ERROR, 1) && literal(p, "Activity report incomplete. Inspect the original history.\n");
        return 1;
    }
    if (v->help) {
        if (!commands(p)) return 0;
    } else if (v->setup->panel || (!v->active && !s->done && !v->queue_panel)) {
        if (!welcome(p, v)) return 0;
    }
    if (!records(p, v, 1)) return 0;
    if (v->update && *v->update && (!block(p, MU_VIEW_MUTED, 1) ||
        !literal(p, v->update) || !literal(p, "\n"))) return 0;
    if (s->interrupted) {
        char notice[96];
        (void)snprintf(notice, sizeof(notice), "Preview incomplete   request #%zu\n", s->interrupted);
        if (!block(p, MU_VIEW_ERROR, 1) || !literal(p, notice)) return 0;
    }
    if (s->preview_size && !s->waiting &&
        (!heading(p, "Live preview   uncommitted") || !block(p, MU_VIEW_PLAIN, 0) ||
         !add(p, (mu_bytes_t){s->preview, s->preview_size}) || !literal(p, "\n"))) return 0;
    if (s->pending.count > v->pending_from && (!block(p, MU_VIEW_ERROR, 1) ||
        !literal(p, "UNCOMMITTED DIAGNOSTICS   Not model history\n") ||
        !records(p, v, 0))) return 0;
    if (s->error && (!block(p, MU_VIEW_ERROR, 1) || !literal(p, s->error) || !literal(p, "\n"))) return 0;
    if (v->queue_panel) {
        if (!heading(p, "Queued follow-ups   Not submitted")) return 0;
        if (!mu_tui_queue_count(v->queue) && !literal(p, "No pending tasks\n")) return 0;
        for (i = 0; i < mu_tui_queue_count(v->queue); ++i) {
            char label[32];
            (void)snprintf(label, sizeof(label), "%zu. ", i + 1);
            if (!block(p, MU_VIEW_QUEUED, 0) || !literal(p, label) ||
                !literal(p, mu_tui_queue_get(v->queue, i)) || !literal(p, "\n")) return 0;
        }
    }
    if (v->instruction && !s->waiting) {
        if (!heading(p, v->pending_instruction ? "Pending instruction   After a complete tool batch" :
                     "Unsent instruction   /steer take or /steer clear") ||
            !block(p, MU_VIEW_QUEUED, 0) || !literal(p, v->instruction) || !literal(p, "\n")) return 0;
    }
    if (s->waiting) {
        const mu_action_t *a = &s->approval.data.action.action;
        mu_local_operation_t op = mu_local_request(a->name, v->setup->options.scope);
        if (*s->approval_note && (!block(p,MU_VIEW_REVIEW,1) || !literal(p,s->approval_note))) return 0;
        if (!block(p, MU_VIEW_REVIEW, 1) || !literal(p, "Review request   ") || !add(p, a->name) ||
            !literal(p, "\n") || !add(p, a->arguments) || !literal(p, "\n")) return 0;
        if (s->expands && !literal(p, "Beyond the listed plan scope. Review additional file or external effects above.\n"))
            return 0;
        if (op == MU_LOCAL_MCP && !literal(p, "Sends these parameters to the named service. May have external effects.\n")) return 0;
        if (op == MU_LOCAL_PROCESS &&
            !literal(p, "Runs /bin/bash with pipefail. This script can access files outside the workspace.\n")) return 0;
        if (op == MU_LOCAL_LOG && !literal(p, "Sends log bytes, including possible PTY echo, to the model.\n")) return 0;
        if ((op == MU_LOCAL_START || op == MU_LOCAL_INPUT) &&
            !literal(p, "Can execute commands. PTY may echo. Do not enter secrets.\n")) return 0;
        if (v->challenge && (!block(p, MU_VIEW_REVIEW, 1) || !literal(p, "Approve exactly:\n") ||
            !literal(p, v->challenge) || !literal(p, "\n"))) return 0;
    }
    return 1;
}
static const char *finish_name(mu_finish_reason_t reason)
{
    switch (reason) {
    case MU_COMPLETED: return "COMPLETED";
    case MU_REFUSED: return "REFUSED";
    case MU_CANCELLED: return "CANCELLED  side effects may remain";
    case MU_MODEL_FAILURE: return "MODEL FAILURE";
    case MU_BUDGET_EXHAUSTED: return "BUDGET EXHAUSTED";
    case MU_CAPACITY_EXHAUSTED: return "CAPACITY EXHAUSTED";
    case MU_RUNTIME_ERROR: return "KERNEL RUNTIME ERROR";
    }
    return "UNKNOWN OUTCOME";
}
static int format_tokens(char *line, size_t size, int narrow, size_t window,
                         mu_token_usage_t last, mu_token_usage_t total)
{
    size_t used = last.known ? last.input + last.output : 0;
    size_t counts[] = {used, used < window ? window - used : 0, total.input, total.output};
    int known[] = {last.known, last.known && window, total.known, total.known};
    char value[4][24];
    size_t i;
    int n;
    for (i = 0; i < 4; ++i) {
        size_t count = counts[i], scale = 0;
        if (!known[i]) { strcpy(value[i], "?"); continue; }
        /* Four cells per count leave room for all labels at 40 columns. */
        if (narrow && count >= 10000) {
            while (count >= 1000) { count /= 1000; ++scale; }
            if (scale > 6) return 0;
        }
        n = scale ? snprintf(value[i], sizeof(value[i]), "%zu%c", count, " kMGTPE"[scale]) :
                    snprintf(value[i], sizeof(value[i]), "%zu", count);
        if (n < 0 || (size_t)n >= sizeof(value[i])) return 0;
    }
    n = snprintf(line, size, narrow ? "Ctx %s %s%s left In %s Out %s" : "Ctx %s used   %s%s left   In %s   Out %s",
                 value[0], known[1] ? "~" : "", value[1], value[2], value[3]);
    return n >= 0 && (size_t)n < size;
}
/* The bounded mirror survives /clear and worker replacement. Overlapping
 * prompts count toward traffic, not context. A later response can restore
 * the latter after a missing report, never the session totals. */
static int token_line(mu_tui_page_t *p, const mu_task_options_t *o, mu_context_t history)
{
    const mu_catalog_item_t *model = mu_catalog_find(o->provider, o->model);
    size_t i, window = model ? model->window : 0;
    mu_token_usage_t last = {0, 0, 1}, total = last;
    for (i = 0; i < history.count; ++i) {
        const mu_record_t *r = &history.records[i];
        if (r->kind != MU_RECORD_DECISION) continue;
        last = r->data.decision.usage;
        if (last.input > (size_t)-1 - last.output) last.known = 0;
        if (!last.known || last.input > (size_t)-1 - total.input || last.output > (size_t)-1 - total.output)
            total.known = 0;
        if (total.known) { total.input += last.input; total.output += last.output; }
    }
    return format_tokens(p->usage, sizeof(p->usage), 0, window, last, total) &&
           format_tokens(p->short_usage, sizeof(p->short_usage), 1, window, last, total);
}
static int chrome(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    const mu_tui_snapshot_t *s = v->snapshot;
    const mu_task_options_t *o = &v->setup->options;
    const char *base = strrchr(o->workspace, '/');
    const char *unconfigured = v->setup->demo ? "Offline demo" : "No model";
    char title[MU_SETTINGS_PATH + 256u];
    size_t n = 0, i, queued = mu_tui_queue_count(v->queue);
    int armed = mu_tui_queue_armed(v->queue), rc;
    const char *workspace = base && base[1] ? base + 1 : o->workspace;
    p->usage[0] = p->short_usage[0] = 0;
    p->model = v->setup->demo ? NULL : o->model;
    p->level = o->effort ? o->effort : "default";
    if (p->model) {
        if (!token_line(p, o, s->committed)) return 0;
        rc = snprintf(title, sizeof(title), "%s", workspace);
    } else rc = snprintf(title, sizeof(title), "μ   %s   ·   %s", workspace, unconfigured);
    if (rc < 0 || (size_t)rc >= sizeof(title) || !mu_tui_text(p->title, sizeof(p->title) / sizeof(*p->title), &n, bytes(title))) return 0;
    for (i = 0; i < n; ++i) if (p->title[i] == L'\n') p->title[i] = L' ';
    p->mode = v->tools == MU_TUI_TOOLS_RAW ? "Tools: raw" : v->tools == MU_TUI_TOOLS_FULL ? "Tools: full" : "Tools: compact";
    p->state = MU_VIEW_TITLE;
    p->detail[0] = 0;
    p->placeholder = "Describe a task or type /help";
    p->footer = "Enter send   Ctrl-J newline   Ctrl-V PNG   PgUp/PgDn scroll   Ctrl-D exit";
    p->short_hint = "Enter send    Ctrl-J newline    /help";
    if (s->waiting || (v->shell && v->shell->reviewing)) {
        p->state = MU_VIEW_REVIEW;
        p->placeholder = "Type the exact approval above";
        p->footer = "Enter denies unless exact    Esc cancel    PgUp/PgDn review parameters";
        p->short_hint = "Enter denies unless exact   PgUp/PgDn";
        strcpy(p->detail, v->challenge ? "Check the parameters" : "Preparing input");
        rc = s->waiting ? snprintf(p->status, sizeof(p->status), "APPROVAL   Run %zu:%zu", v->run, s->ticket) :
            v->shell->tree.owner ? snprintf(p->status,sizeof(p->status),"WORKTREE REVIEW") :
            v->shell->service ? snprintf(p->status, sizeof(p->status), "MCP START REVIEW") :
            snprintf(p->status, sizeof(p->status), "USER SHELL REVIEW   #%zu", v->shell->visible);
    } else if (v->shell && v->shell->worker) {
        p->placeholder = "Draft only, wait for shell";
        p->footer = p->short_hint = "Esc cancel    Ctrl-D exit";
        rc = v->shell->tree.owner ? snprintf(p->status,sizeof(p->status),"GIT WORKTREE") :
            v->shell->service ? snprintf(p->status, sizeof(p->status), "MCP DISCOVERY") :
            snprintf(p->status, sizeof(p->status), "USER SHELL RUNNING   #%zu", v->shell->visible);
    } else if (v->shell && v->shell->pending) {
        p->footer = "Enter sends task with shell report    /shell NUMBER review    /shell clear discard";
        p->short_hint = "Enter shares report   /shell clear";
        rc = snprintf(p->status, sizeof(p->status), "ATTACH SHELL #%zu ON SEND", v->shell->pending);
    } else if (s->done) {
        p->state = s->continuable ? MU_VIEW_OK : MU_VIEW_ERROR;
        p->placeholder = s->continuable && !v->exhausted ? "Ask a follow-up" : "Use /new to start another session";
        if (s->fault) rc = snprintf(p->status, sizeof(p->status), "FRONTEND FAILURE   /new or /quit");
        else if (s->result.error == MU_HOST_BUDGET)
            rc = snprintf(p->status, sizeof(p->status), "REQUEST LIMIT   Review /activity and task allowance");
        else if (s->result.error != MU_HOST_NO_ERROR)
            rc = snprintf(p->status, sizeof(p->status), "HOST FAILURE   error=%d stage=%d   /new or /quit", (int)s->result.error, (int)s->result.stage);
        else {
            if (p->model && s->continuable) {
                rc = snprintf(p->detail, sizeof(p->detail), "HTTP %zu/%zu   %s", v->attempts, v->limit ? v->limit : o->requests,
                              v->exhausted ? "Limit reached; /new" : "Verify the result");
                if (rc < 0 || (size_t)rc >= sizeof(p->detail)) return 0;
            } else strcpy(p->detail, s->continuable ? "Verify the result" : "Session stopped; /new");
            rc = snprintf(p->status, sizeof(p->status), "%s   Run %zu",
                s->result.has_finish ? finish_name(s->result.finish) : "CANCELLED before execution", v->run);
        }
        if (!s->continuable || v->exhausted) {
            p->footer = v->saved ? "/resume review history    /new start over    PgUp/PgDn review    Ctrl-D exit" :
                "/new start over    PgUp/PgDn review    Ctrl-D exit";
            p->short_hint = v->saved ? "/resume history   /new start over" : "/new start over    Ctrl-D exit";
        } else if (armed) {
            p->footer = "Empty input sends next    Esc pause    /queue review";
            p->short_hint = "Empty input sends next    Esc pause";
        }
    } else if (v->active) {
        p->placeholder = "Draft a follow-up or /queue add TEXT";
        p->footer = "Esc cancel    /queue add TEXT    PgUp/PgDn scroll";
        p->short_hint = "Esc cancel    /queue add TEXT";
        if (p->model)
            rc = snprintf(p->detail, sizeof(p->detail), "Limits: %zu steps per Run / %zu requests per session", o->steps, o->requests);
        else rc = snprintf(p->detail, sizeof(p->detail), "Limits: %zu steps per Run", o->steps);
        if (rc < 0 || (size_t)rc >= sizeof(p->detail)) return 0;
        if (s->preview_size)
            rc = snprintf(p->status, sizeof(p->status), "PREVIEW   Run %zu:%zu", v->run, s->preview_id);
        else rc = snprintf(p->status, sizeof(p->status), "%s   Run %zu", s->cancelled ? "CANCELLING" : "RUNNING", v->run);
    } else {
        int setup = mu_tui_setup_ready(v->setup) != NULL;
        if (setup) {
            p->placeholder = o->allow_read ? "Type /model to choose a model" : "Type /permissions to review access";
            p->footer = "Tab complete command    Enter confirm    /help shortcuts    Ctrl-D exit";
            p->short_hint = "Tab complete    /help    Ctrl-D exit";
        }
        rc = snprintf(p->status, sizeof(p->status), "READY   %s", setup ? "Setup required" : v->setup->demo ? "Offline" : "Credentials checked on submit");
    }
    if (v->image && *v->image) {
        p->detail[0] = 0;
        rc = snprintf(p->status, sizeof(p->status), "%s%s%s%s", p->model ? o->provider : "", p->model ? "  " : "",
                      v->image, p->model && !v->loading_image ? "  |  Resent until /new" : "");
        p->footer = v->loading_image ? "Wait for the PNG before editing or sending" :
            "Enter sends question and PNG    Esc removes PNG    /new forgets session";
        p->short_hint = v->loading_image ? "Esc cancels" : "Enter sends PNG   Esc removes";
    }
    if (rc < 0 || (size_t)rc >= sizeof(p->status)) return 0;
    if (v->sessions && !v->draft && !s->waiting) {
        p->placeholder = "Type a local command or Esc to return";
        p->footer = p->short_hint = "PgUp/PgDn scroll    Esc return";
        if (v->picking_session) {
            p->footer = "Up/Down select    Left/Right page    Enter preview    Esc return";
            p->short_hint = "Up/Down   Enter preview   Esc return";
        } else if (v->previewing_session) {
            p->footer = "Enter fill /resume send    PgUp/PgDn inspect history    Esc return";
            p->short_hint = "Enter fill /resume send   Esc return";
        }
    }
    p->menu = p->state == MU_VIEW_REVIEW ? (mu_tui_menu_t){0} : v->menu;
    if (p->menu.kind == MU_MENU_MODELS || p->menu.kind == MU_MENU_LEVELS) {
        int models = p->menu.kind == MU_MENU_MODELS;
        strcpy(p->status, models ? "Local list, not verified" : "Default = provider choice");
        if (p->menu.current) strcpy(p->detail, "* Current");
        p->state = MU_VIEW_MUTED;
        if (p->menu.tabs) {
            p->footer = "Left/Right provider   Up/Down model   Enter select   Esc cancel";
            p->short_hint = "L/R provider   Up/Down   Enter   Esc";
        } else {
            p->footer = models ? "Up/Down model    Enter select    Esc cancel" : "Up/Down level    Enter apply    Esc cancel";
            p->short_hint = "Up/Down   Enter select   Esc cancel";
        }
    } else if (p->menu.kind == MU_MENU_LOGIN) {
        strcpy(p->status, "Success replaces mu's saved login.");
        strcpy(p->detail, "No model request is sent.");
        p->state = MU_VIEW_MUTED;
        p->footer = "Up/Down select    Enter sign in    Esc cancel";
        p->short_hint = "Up/Down   Enter sign in   Esc cancel";
    } else if (p->menu.count) {
        p->footer = "Up/Down select    Tab or Enter fill    Esc close    Ctrl-C cancel";
        p->short_hint = "Up/Down select   Tab fill   Esc close";
    }
    if (v->message) { p->footer = v->message; p->short_hint = NULL; }
    p->queued[0] = 0;
    if (!queued) return 1;
    rc = snprintf(p->queued, sizeof(p->queued), "Q%zu/%u %s", queued, MU_TUI_QUEUE_COUNT,
        !armed ? "paused" : v->draft ? "held-draft" : "armed");
    return rc >= 0 && (size_t)rc < sizeof(p->queued);
}
int mu_tui_page_build(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    p->used = p->count = 0; p->body[0] = 0;
    return chrome(p, v) && (mu_tui_modal(p->menu.kind) || transcript(p, v));
}
