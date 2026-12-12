#include "view.h"
#include "catalog.h"
#include "shared/json.h"
#include <stdio.h>
#include <string.h>

static size_t capacity(const mu_tui_page_t *p) { return sizeof(p->body) / sizeof(*p->body); }
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int add(mu_tui_page_t *p, mu_bytes_t text) { return mu_tui_text(p->body, capacity(p), &p->used, text); }
static int literal(mu_tui_page_t *p, const char *s) { return add(p, bytes(s)); }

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
        "/tools compact | full | raw    /clear  hide transcript only\n") &&
        heading(p, "Follow-ups") && literal(p,
        "/queue add TEXT   Send after completion and an empty draft (up to 4)\n"
        "/queue   List pending    /queue pause    /queue take    /queue clear\n"
        "Esc pauses and cancels active work. Denial, failure or /new pauses.\n") &&
        heading(p, "Editing") && literal(p,
        "/  commands    Up / Down  select    Tab  fill    Esc  close menu\n"
        "Enter  send or fill a partial command    Ctrl-J  newline\n"
        "Arrows  move    Home / End  line    Ctrl-Home / End  draft\n"
        "Ctrl-Left / Right  word    Ctrl-W  delete word    Ctrl-K  cut to end\n"
        "Ctrl-U  clear    Ctrl-P / N  recall or restore    Ctrl-D  exit\n"
        "PgUp / PgDn  scroll    End on empty input  follow latest\n") &&
        heading(p, "Review") && literal(p,
        "Paste inserts text only. Writes and commands need fresh approval.\n"
        "Cancellation does not undo changes. This is not a sandbox.\n");
}
static int welcome(mu_tui_page_t *p, const mu_tui_setup_t *s)
{
    char config[16384];
    if (!mu_tui_setup_describe(s, config, sizeof(config)) || !block(p, MU_VIEW_TITLE, 1) || !literal(p, config)) return 0;
    if (s->panel == MU_TUI_STATUS_PANEL && p->usage[0])
        return heading(p, "Tokens") && literal(p, p->usage) && literal(p,
            "\nCtx = last response input + output; ~left uses the local model window.\n"
            "In / Out = session totals. ? means unavailable.\n");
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
        "On submit, tasks, root AGENTS.md and tool results may go to the provider.\n");
}
static int user(mu_tui_page_t *p, mu_bytes_t data)
{
    mu_json_t envelope = {0};
    yyjson_val *task;
    int ok;
    if (!mu_json_read(&envelope, data.data, data.size, MU_TASK_BYTES)) {
        mu_json_close(&envelope); return 0;
    }
    task = yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "task");
    ok = yyjson_is_str(task) && block(p, MU_VIEW_USER, 1) &&
        add(p, (mu_bytes_t){(const unsigned char *)yyjson_get_str(task), yyjson_get_len(task)}) && literal(p, "\n");
    mu_json_close(&envelope); return ok;
}
static int records(mu_tui_page_t *p, const mu_tui_view_t *v, mu_context_t ctx, size_t from)
{
    size_t i;
    for (i = from; i < ctx.count; ++i) {
        const mu_record_t *r = &ctx.records[i];
        if (r->kind == MU_RECORD_USER) {
            if (!user(p, r->data.user)) return 0;
        } else if (r->kind == MU_RECORD_DECISION) {
            mu_bytes_t text = r->data.decision.text;
            if (!text.size) continue;
            if (!block(p, MU_VIEW_ASSISTANT, 1)) return 0;
            /* The offline demo literally echoes its observation. Collapse only
             * that exact duplicate, never an independent provider response. */
            if (v->setup->demo && v->tools == MU_TUI_TOOLS_COMPACT && i > from &&
                ctx.records[i - 1].kind == MU_RECORD_OBSERVATION) {
                mu_bytes_t last = ctx.records[i - 1].data.observation.output;
                if (last.size == text.size && !memcmp(last.data, text.data, text.size))
                    text = bytes("Demo echo folded   /tools raw");
            }
            if (!add(p, text) || !literal(p, "\n")) return 0;
        } else {
            mu_view_role_t role = r->kind == MU_RECORD_ACTION ? MU_VIEW_REQUEST :
                r->data.observation.status == MU_ACTION_OK ? MU_VIEW_OK : MU_VIEW_ERROR;
            /* Request IDs restart each turn. Only the current proposal has
             * its original arguments in the independent review below. */
            int reviewing = r->kind == MU_RECORD_ACTION && v->snapshot->waiting &&
                r->run_id == ctx.records[ctx.count - 1].run_id &&
                r->request_id == v->snapshot->approval.data.action.model_request_id &&
                r->data.action.id == v->snapshot->approval.data.action.action.id;
            if (!block(p, role, 0) || !mu_tui_tool_present(p->body, capacity(p), &p->used, r, v->tools, reviewing)) return 0;
        }
    }
    return 1;
}
static int transcript(mu_tui_page_t *p, const mu_tui_view_t *v)
{
    const mu_tui_snapshot_t *s = v->snapshot;
    size_t i;
    if (v->help) {
        if (!commands(p)) return 0;
    } else if (v->setup->panel || (!v->active && !s->done && !v->queue_panel)) {
        if (!welcome(p, v->setup)) return 0;
    }
    if (!records(p, v, s->committed, v->from)) return 0;
    if (s->pending.count > v->pending_from && (!block(p, MU_VIEW_ERROR, 1) ||
        !literal(p, "UNCOMMITTED DIAGNOSTICS   Not model history\n") ||
        !records(p, v, s->pending, v->pending_from))) return 0;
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
    if (s->waiting) {
        const mu_action_t *a = &s->approval.data.action.action;
        if (!block(p, MU_VIEW_REVIEW, 1) || !literal(p, "Review request   ") || !add(p, a->name) ||
            !literal(p, "\n") || !add(p, a->arguments) || !literal(p, "\n")) return 0;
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
    p->footer = "Enter send    Ctrl-J newline    PgUp/PgDn scroll    Ctrl-D exit";
    p->short_hint = "Enter send    Ctrl-J newline    /help";
    if (s->waiting) {
        p->state = MU_VIEW_REVIEW;
        p->placeholder = "Type the exact approval above";
        p->footer = "Enter denies unless exact    Esc cancel    PgUp/PgDn review parameters";
        p->short_hint = "Enter denies unless exact   PgUp/PgDn";
        strcpy(p->detail, v->challenge ? "Check the parameters" : "Preparing input");
        rc = snprintf(p->status, sizeof(p->status), "APPROVAL   Run %zu:%zu", v->run, s->approval.id);
    } else if (s->done) {
        p->state = s->continuable ? MU_VIEW_OK : MU_VIEW_ERROR;
        p->placeholder = s->continuable ? "Ask a follow-up" : "Use /new to start another session";
        if (s->fault) rc = snprintf(p->status, sizeof(p->status), "FRONTEND FAILURE   /new or /quit");
        else if (s->result.error != MU_HOST_NO_ERROR)
            rc = snprintf(p->status, sizeof(p->status), "HOST FAILURE   error=%d stage=%d   /new or /quit", (int)s->result.error, (int)s->result.stage);
        else {
            strcpy(p->detail, s->continuable ? "Verify the result" : "Session stopped; /new");
            rc = snprintf(p->status, sizeof(p->status), "%s   Run %zu",
                s->result.has_finish ? finish_name(s->result.finish) : "CANCELLED before execution", v->run);
        }
        if (!s->continuable) {
            p->footer = "/new start over    PgUp/PgDn review    Ctrl-D exit";
            p->short_hint = "/new start over    Ctrl-D exit";
        } else if (armed) {
            p->footer = "Empty input sends next    Esc pause    /queue review";
            p->short_hint = "Empty input sends next    Esc pause";
        }
    } else if (v->active) {
        p->placeholder = "Draft a follow-up or /queue add TEXT";
        p->footer = "Esc cancel    /queue add TEXT    PgUp/PgDn scroll";
        p->short_hint = "Esc cancel    /queue add TEXT";
        rc = snprintf(p->detail, sizeof(p->detail), "Limits: %zu steps per Run / %zu requests per session", o->steps, o->requests);
        if (rc < 0 || (size_t)rc >= sizeof(p->detail)) return 0;
        rc = snprintf(p->status, sizeof(p->status), "%s   Run %zu", s->cancelled ? "CANCELLING" : "RUNNING", v->run);
    } else {
        int setup = mu_tui_setup_ready(v->setup) != NULL;
        if (setup) {
            p->placeholder = o->allow_read ? "Type /model to choose a model" : "Type /permissions to review access";
            p->footer = "Tab complete command    Enter confirm    /help shortcuts    Ctrl-D exit";
            p->short_hint = "Tab complete    /help    Ctrl-D exit";
        }
        rc = snprintf(p->status, sizeof(p->status), "READY   %s", setup ? "Setup required" : v->setup->demo ? "Offline" : "Credentials checked on submit");
    }
    if (rc < 0 || (size_t)rc >= sizeof(p->status)) return 0;
    p->menu = s->waiting ? (mu_tui_menu_t){0} : v->menu;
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
    return chrome(p, v) && (p->menu.kind != MU_MENU_COMMANDS || transcript(p, v));
}
