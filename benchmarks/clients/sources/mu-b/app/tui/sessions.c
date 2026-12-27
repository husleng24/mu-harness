#define _XOPEN_SOURCE 700
#include "sessions.h"
#include "decimal.h"
#include "queue.h"
#include "shared/json.h"
#include "workspace/changes.h"
#include <errno.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

static int append(mu_tui_sessions_t *v, const char *format, ...)
{
    va_list args;
    size_t left = sizeof(v->panel) - v->used;
    int n;
    va_start(args, format);
    n = vsnprintf(v->panel + v->used, left, format, args);
    va_end(args);
    if (n < 0 || (size_t)n >= left) return 0;
    v->used += (size_t)n;
    return 1;
}

void mu_tui_sessions_hide(mu_tui_sessions_t *v)
{
    mu_changes_close(v->changes);
    v->changes = NULL;
    v->receipt = (mu_receipt_t){0};
    v->extra = 0;
    v->used = v->count = 0;
    v->expires = 0;
    v->enabling = v->preview = 0;
    v->reviewing = (mu_history_pending_t){0};
    v->deleting = (mu_history_ref_t){0};
    v->panel[0] = 0;
}

int mu_tui_sessions_expire(mu_tui_sessions_t *v)
{
    time_t now;
    if (!v->expires) return 0;
    now = time(NULL);
    if (now >= 0 && (uintmax_t)now < v->expires) return 0;
    mu_tui_sessions_hide(v);
    return 1;
}

static const char *discover(mu_tui_sessions_t *v)
{
    struct stat st;
    if (v->store || !v->scope.directory) return NULL;
    if (lstat(v->directory, &st) != 0)
        return errno == ENOENT ? NULL : "Cannot inspect sessions directory";
    return mu_history_open(&v->scope, NULL, &v->store);
}

static const char *refresh_warning(mu_tui_sessions_t *v)
{
    mu_history_pending_t p = {0};
    const char *error = v->store ? mu_history_pending(v->store, &p) : NULL;
    int n;
    v->warning[0] = 0;
    if (error) return error;
    if (!p.ref.session) return NULL;
    n = snprintf(v->warning, sizeof(v->warning),
        "Unresolved effect    session #%zu    turn %zu    request %zu    %s\n"
        "Check the workspace before /sessions review %zu %zu %zu\n",
        p.ref.session, p.turn, p.request, !p.request ? "unconfirmed resources" : p.published ? "reported error" :
        p.observed ? "unpublished observation" : "outcome unknown", p.ref.session, p.turn, p.request);
    return n < 0 || (size_t)n >= sizeof(v->warning) ? "Cannot display unresolved effect" : NULL;
}

const char *mu_tui_sessions_status(mu_tui_sessions_t *v, int current)
{
    mu_history_info_t p = {0};
    const char *error = discover(v);
    int enabled, n;
    /* The pending-effect read also refreshes the policy under the same lock.
     * Publish the switch and its text together, never on a failed read. */
    if (!error) error = refresh_warning(v);
    if (current) p = mu_history_position(v->store);
    v->saved = p.ref.session != 0;
    if (error) {
        strcpy(v->status, "Session storage unavailable. Inspect /sessions before submitting.");
        return error;
    }
    enabled = mu_history_enabled(v->store);
    if (!v->saved || !enabled) n = snprintf(v->status, sizeof(v->status), "%s%s",
        v->warning, !enabled ? "Saving is off    /sessions" :
        current ? "No confirmed saved USER for this instance. Check /sessions" :
        "Saving new sessions locally    /sessions    /resume");
    else n = snprintf(v->status, sizeof(v->status),
        "Saved session #%zu    %zu turn%s    %zu record%s    revision %zu\n"
        "Saved tokens    In %zu    Out %zu    %zu decisions without counts\n%s"
        "/resume %zu    review history and remaining allowance",
        p.ref.session, p.turns, p.turns == 1 ? "" : "s", p.records, p.records == 1 ? "" : "s",
        p.ref.revision, p.input, p.output, p.unknown, v->warning, p.ref.session);
    if (n < 0 || (size_t)n >= sizeof(v->status)) {
        strcpy(v->status, "Cannot display saved position");
        return "Cannot display saved position";
    }
    v->enabled = enabled;
    return NULL;
}

const char *mu_tui_sessions_admit(mu_tui_sessions_t *v, const mu_conversation_t *current)
{
    const char *error;
    int enabled = v->enabled, recording = mu_conversation_recording(current);
    if (!v->scope.directory) return NULL;
    /* A successful revision check also verifies opt-in. The USER transaction
     * still rejects a later race before dispatching a model request. */
    if (recording && enabled && mu_conversation_ready(current))
        return mu_history_check(v->store, mu_history_position(v->store).ref);
    error = mu_tui_sessions_status(v, recording);
    if (error) return error;
    if (enabled != v->enabled || (current && v->enabled != recording)) {
        return current ? "Saving changed. Use /new to start with the current policy. Draft retained" :
            "Saving changed. Review /sessions before submitting again. Draft retained";
    }
    return NULL;
}

/* A legacy model task needs an explicit grant even without saved counters.
 * Plain offline tasks remain unmetered. */
static int metered(const mu_tui_sessions_t *v)
{
    return !v->setup->demo || v->receipt.budget.granted;
}

static const char *preview(mu_tui_sessions_t *v, size_t session, size_t revision,
                           size_t first, size_t last, int goal);

const char *mu_tui_sessions_init(mu_tui_sessions_t *v, const mu_tui_setup_t *setup)
{
    const char *error;
    int n;
    v->setup = setup;
    /* Demo history has a distinct namespace. It never imports production
     * settings or discloses a production session to an offline fixture. */
    if (mu_settings_directory(v->base)) return "Session history requires HOME or MU_CONFIG_DIR";
    n = snprintf(v->parent, sizeof(v->parent), "%s/%ssessions", v->base, setup->demo ? "demo-" : "");
    if (n < 0 || (size_t)n >= sizeof(v->parent)) return "Session path too long";
    n = snprintf(v->directory, sizeof(v->directory), "%s/%ju-%ju", v->parent,
                 setup->identity.device, setup->identity.inode);
    if (n < 0 || (size_t)n >= sizeof(v->directory)) return "Session path too long";
    v->scope = (mu_history_scope_t){v->directory, setup->workspace, setup->identity};
    error = mu_tui_sessions_status(v, 0);
    if (error) return error;
    if (setup->start.picker) return mu_tui_sessions_command(v, "", 1);
    if (setup->start.preview) return preview(v, setup->start.session, 0, 0, 0, 0);
    return NULL;
}

static const char *consent(mu_tui_sessions_t *v, char *args)
{
    mu_history_limits_t limits = v->store ? mu_history_limits(v->store) :
        (mu_history_limits_t){50, 20000, 64, 30};
    if (args && *args) {
        size_t *fields[] = {&limits.sessions, &limits.records, &limits.mib, &limits.days};
        size_t i;
        if (v->store) return "Existing workspace has fixed quotas";
        for (i = 0; i < sizeof(fields)/sizeof(*fields); ++i) {
            char *next = args ? strchr(args, ' ') : NULL;
            if (next) *next++ = 0;
            if (!mu_decimal(args, fields[i]) || (!*fields[i] && i != 3))
                return "Usage: /sessions enable SESSIONS RECORDS MIB DAYS (0 days = no expiry)";
            args = next;
        }
        if (args || !mu_history_limits_valid(&limits))
            return "Invalid session quota. Check counts, 1..256 MiB and expiration";
    }
    if (!append(v, "Save new conversations in this workspace?\n\n"
        "Private local directory    %s\n"
        "Stored as plaintext    submitted tasks, root rules, tool parameters and results,\n"
        "                       shared attachments and public replies. May contain secrets.\n"
        "Never saved    credentials from configuration, approvals and unsent drafts.\n"
        "File snapshots    %s\n\n"
        "Limit    %zu sessions    %zu records including attempts    %zu MiB database\n"
        "Retention    ", v->directory, v->setup->options.snapshots ?
        "selected files and preimages saved as plaintext" : "off (enable at startup with --save-snapshots)",
        limits.sessions, limits.records, limits.mib) ||
        !(limits.days ? append(v, "%zu days from the first turn", limits.days) : append(v, "no expiry")) ||
        !append(v, "\nNo automatic eviction. Expiry blocks access, not physical erasure.\n\n"
            "/sessions on    accept these settings     Esc    cancel\n"
            "/sessions enable SESSIONS RECORDS MIB DAYS    customize before first use\n"))
        return "Cannot display history settings";
    v->consent = limits;
    v->enabling = 1;
    return NULL;
}

static const char *enable(mu_tui_sessions_t *v)
{
    const char *error;
    size_t length = strlen(v->scope.workspace);
    if (v->store) return mu_history_set_enabled(v->store, 1);
    if (!strcmp(v->scope.workspace, "/") || (!strncmp(v->directory, v->scope.workspace, length) &&
        (v->directory[length] == '/' || !v->directory[length])))
        return "Choose a private MU_CONFIG_DIR outside the workspace";
    if (!mu_tui_workspace_current(v->setup)) return "Workspace changed before enabling history";
    error = mu_settings_ensure_history_directory(v->base);
    if (!error) error = mu_settings_ensure_history_directory(v->parent);
    if (!error) error = mu_settings_ensure_history_directory(v->directory);
    if (!error) error = mu_history_open(&v->scope, &v->consent, &v->store);
    return error;
}

/* Display excerpts on a single line so multiline input cannot turn into a
 * second apparent list entry. Keep the complete original in the attachment. */
static void excerpt(char out[257], const char *s)
{
    size_t used = 0, characters = 0;
    while (*s && used < 256) {
        unsigned char c = (unsigned char)*s++;
        if ((c & 0xc0) != 0x80 && characters++ == 64) break;
        out[used++] = c < 32 || c == 127 ? ' ' : (char)c;
    }
    out[used] = 0;
}

static int list_page(mu_tui_sessions_t *v)
{
    size_t i;
    v->used = v->expires = 0;
    if (!append(v, "Saved sessions    %s", v->enabled ? "Saving is on" : "Saving is off")) return 0;
    /* A wrapped title may push the selected row below the fold. Keep the
     * selection visible even when navigation resets the scroll position. */
    if (v->count) {
        mu_history_item_t *current = &v->items[v->selected];
        char title[257];
        excerpt(title, current->expired ? "Expired" : current->title);
        if (!append(v, "    Selected #%zu    %s", current->info.ref.session, title)) return 0;
    }
    if (!append(v, "\n%s", v->warning)) return 0;
    if (v->store) {
        mu_history_limits_t limits = mu_history_limits(v->store);
        if (!append(v, "Limits    %zu sessions    %zu records incl. attempts    %zu MiB    ",
            limits.sessions, limits.records, limits.mib) ||
            !(limits.days ? append(v, "%zu days from first turn\n", limits.days) : append(v, "no expiry\n"))) return 0;
    }
    if (!v->count && !append(v, "No saved sessions in this workspace.\n")) return 0;
    for (i = 0; i < v->count; ++i) {
        mu_history_item_t *item = &v->items[i];
        const mu_history_info_t *info = &item->info;
        char date[32], title[257];
        time_t seconds = (time_t)info->updated;
        struct tm local;
        if (!append(v, "%s #%zu   ", i == v->selected ? ">" : " ", info->ref.session)) return 0;
        if (item->expired) {
            if (!append(v, "Expired    revision %zu\n", info->ref.revision)) return 0;
            continue;
        }
        if (info->expires && (!v->expires || info->expires < v->expires)) v->expires = info->expires;
        if (!localtime_r(&seconds, &local) || !strftime(date, sizeof(date), "%Y-%m-%d %H:%M", &local)) return 0;
        excerpt(title, item->title);
        if (!append(v, "%s\n     %s    %s    %zu turn%s    %s    rev %zu\n", title,
            date, info->model, info->turns, info->turns == 1 ? "" : "s", mu_resume_outcome(info),
            info->ref.revision)) return 0;
    }
    return append(v, "\n/sessions enable    set up saving    /sessions off    stop saving\n"
        "Up/Down    select    Left/Right    page    Enter    preview    Esc    return\n"
        "/sessions show ID [RECORD]    local record    /sessions delete ID    preview deletion\n"
        "/resume ID [FIRST LAST]    preview saved turns    /sessions list OFFSET    browse more\n");
}

static const char *browse(mu_tui_sessions_t *v, size_t offset)
{
    const char *error = NULL;
    if (v->store) {
        error = mu_history_list(v->store, offset, v->items, MU_SESSION_PAGE, &v->count, &v->more);
        if (!error) error = mu_tui_sessions_status(v, v->saved);
        if (error) { mu_tui_sessions_hide(v); return error; }
    }
    v->offset = offset;
    v->selected = 0;
    return list_page(v) ? NULL : "Cannot display saved sessions";
}

static char *next(char *arg)
{
    char *p = arg ? strchr(arg, ' ') : NULL;
    if (p) *p++ = 0;
    return p;
}

typedef struct {
    mu_tui_sessions_t *view;
    size_t part;
} record_page_t;

static int record_page(void *context, const char *line)
{
    record_page_t *page = context;
    size_t left = strlen(line), part = 1;
    for (;;) {
        size_t n = left > MU_CONTEXT_ATTACHMENT_CAP ? MU_CONTEXT_ATTACHMENT_CAP : left;
        /* An escaped SQLite row may exceed the screen buffer. Display
         * complete UTF-8 slices with an explicit next part, never a silent
         * prefix of a command, observation or task. */
        while (n && ((unsigned char)line[n] & 0xc0) == 0x80) --n;
        if (!n) return 1;
        if (part == page->part)
            return !append(page->view, "Part %zu%s\n\n%.*s\n", part, n == left ? " (last)" :
                " (more, increment PART)", (int)n, line);
        line += n; left -= n; ++part;
    }
}

static const char *show(mu_tui_sessions_t *v, char *args)
{
    char *record = next(args), *part = next(record);
    size_t id, number = 1;
    record_page_t page = {v, 1};
    mu_history_info_t info;
    const char *error;
    if (!mu_decimal(args, &id) || !id || (record && (!mu_decimal(record, &number) || !number)) ||
        (part && (!mu_decimal(part, &page.part) || !page.part)))
        return "Usage: /sessions show ID [RECORD [PART]]";
    error = mu_history_get(v->store, id, &info);
    if (error) return error;
    if (number > info.records) return "No matching saved record";
    if (!append(v, "Session #%zu    Record %zu of %zu    revision %zu\n"
        "/sessions show ID RECORD [PART]    numbers start at 1    JSON indices start at 0\n",
        id, number, info.records, info.ref.revision)) return "Cannot display record";
    error = mu_history_read(v->store, info.ref, number - 1, 1, MU_HISTORY_FULL, record_page, &page);
    v->expires = info.expires;
    if (error) mu_tui_sessions_hide(v);
    return error;
}

static const char *review(mu_tui_sessions_t *v, char *args, mu_history_pending_t previous)
{
    char *turn = next(args), *request = next(turn), *confirm = next(request);
    mu_history_pending_t p;
    size_t id, t, r;
    const char *error;
    if (!mu_decimal(args, &id) || !id || !mu_decimal(turn, &t) || !t || !mu_decimal(request, &r) ||
        (confirm && strcmp(confirm, "confirm"))) return "Usage: /sessions review ID TURN REQUEST [confirm]";
    if (confirm) {
        if (previous.ref.session != id || previous.turn != t || previous.request != r)
            return "Preview the matching request before confirming";
        error = mu_history_review(v->store, previous);
        mu_tui_sessions_status(v, 0);
        return error ? error : "Reconciliation recorded. Each new action still needs approval";
    }
    error = mu_history_pending(v->store, &p);
    if (error) return error;
    if (p.ref.session != id || p.turn != t || p.request != r) return "Check session, turn and request in /sessions";
    if (!r) {
        if (!append(v, "Unconfirmed resources in session #%zu. Inspect the system and any other terminal.\n"
            "Verify cleanup manually. This will not signal a PID or certify a successful exit.\n"
            "/sessions review %zu %zu 0 confirm\n", id, id, t)) return "Cannot display resource review";
        v->reviewing = p;
        return NULL;
    }
    if (!append(v, "Reconcile session #%zu    revision %zu    turn %zu    request %zu\n"
        "Evidence    %s    original proposal at /sessions show %zu %zu if unexpired\n"
        "After checking the workspace, confirm only if you have accounted for possible effects.\n"
        "No rollback, replay or new approval. Esc cancels.\n/sessions review %zu %zu %zu confirm\n",
        id, p.ref.revision, t, r, p.published ? "reported error" :
        p.observed ? "unpublished result" : "unknown result", id, p.proposal + 1, id, t, r))
        return "Cannot display reconciliation";
    v->reviewing = p;
    return NULL;
}

static const char *remove_session(mu_tui_sessions_t *v, char *args, mu_history_ref_t previous)
{
    char *confirm = next(args);
    size_t id;
    mu_history_pending_t p;
    const char *error;
    if (!mu_decimal(args, &id) || !id || (confirm && strcmp(confirm, "confirm")))
        return "Usage: /sessions delete ID [confirm]";
    if (confirm) {
        if (previous.session != id) return "Preview the matching session before confirming";
        error = mu_history_delete(v->store, previous);
        return error ? error : "Session deleted. Existing external copies are unchanged";
    }
    error = mu_history_pending(v->store, &p);
    if (error) return error;
    if (p.ref.session == id) return "Reconcile pending effects in /sessions before deletion";
    error = mu_history_deletion_ref(v->store, id, &v->deleting);
    if (error) return error;
    if (!append(v, "Delete session #%zu    revision %zu\n"
        "Removes local records and diagnostics. No rollback, physical erasure or remote recall.\n"
        "/sessions delete %zu confirm    delete this revision    Esc    cancel\n", id, v->deleting.revision, id))
        return "Cannot display session deletion";
    return NULL;
}

const char *mu_tui_sessions_command(mu_tui_sessions_t *v, char *args, int empty)
{
    const char *error;
    size_t offset;
    int enabling = v->enabling;
    mu_history_pending_t reviewing = v->reviewing;
    mu_history_ref_t deleting = v->deleting;
    mu_tui_sessions_hide(v);
    if (!v->scope.directory) return "Sessions require HOME or an absolute MU_CONFIG_DIR";
    if (!v->store) {
        error = discover(v);
        if (error) return error;
        if (v->store) enabling = 0;
    }
    if (!*args) return browse(v, 0);
    if (!strncmp(args, "list ", 5) && mu_decimal(args + 5, &offset)) return browse(v, offset);
    if (!strncmp(args, "show ", 5)) return show(v, args + 5);
    if (!empty) return "Use /new before changing session storage";
    if (!strncmp(args, "review ", 7)) return review(v, args + 7, reviewing);
    if (!strncmp(args, "delete ", 7)) return remove_session(v, args + 7, deleting);
    if (!strcmp(args, "enable") || !strncmp(args, "enable ", 7)) {
        error = mu_tui_sessions_status(v, 0);
        if (error) return error;
        if (v->enabled) return "Session saving is already enabled";
        return consent(v, args + (args[6] ? 7 : 6));
    }
    if (!strcmp(args, "on") || !strcmp(args, "off")) {
        int on = !strcmp(args, "on");
        if (on && !enabling) return "Review /sessions enable first";
        if (!on && !v->store) return "Session saving is already off";
        error = on ? enable(v) : mu_history_set_enabled(v->store, 0);
        if (!error) error = mu_tui_sessions_status(v, 0);
        if (error) return error;
        if (v->enabled != on) return "Saving changed. Review /sessions";
        return on ? "Session saving enabled for this workspace" : "Saving is off. Saved sessions remain local";
    }
    return "Usage: /sessions [enable|on|off|list OFFSET|show ID|review ID TURN REQUEST|delete ID]";
}

/* Summarize the exact bytes below, never reconstruct effects from the current
 * filesystem. Keep the most recent proposals in chronological order. */
static int highlights(mu_tui_sessions_t *v)
{
    mu_json_t json = {0};
    yyjson_val *rows, *row, *recent[4];
    const char *task;
    char title[257];
    size_t i, count, actions = 0;
    int ok = 0;
    if (!mu_json_read(&json, v->resume.json, v->resume.size, MU_CONTEXT_ATTACHMENT_CAP)) goto done;
    rows = yyjson_obj_get(yyjson_doc_get_root(json.doc), "records");
    task = mu_json_string(yyjson_obj_get(yyjson_arr_get_first(rows), "body"));
    if (!task) goto done;
    excerpt(title, task);
    if (!append(v, "Goal    %s    (excerpt)\n", title)) goto done;
    yyjson_arr_foreach(rows, i, count, row) {
        if (yyjson_equals_str(yyjson_obj_get(row, "kind"), "proposal"))
            recent[actions++ % 4] = row;
    }
    if (actions > 4 && !append(v, "Showing last 4 of %zu proposals. Full selection below.\n", actions)) goto done;
    for (i = actions > 4 ? actions - 4 : 0; i < actions; ++i) {
        const char *name, *state;
        row = recent[i % 4];
        name = mu_json_string(yyjson_obj_get(row, "name"));
        state = mu_json_string(yyjson_obj_get(row, "state"));
        if (!name || !state) goto done;
        excerpt(title, name);
        if (!append(v, "Turn %zu    %s    %s%s\n", (size_t)yyjson_get_uint(yyjson_obj_get(row, "turn")),
            title, state, yyjson_get_uint(yyjson_obj_get(row, "reviewed")) ? "    reviewed" : "")) goto done;
    }
    ok = 1;
done:
    mu_json_close(&json);
    return ok;
}

static const char *preview(mu_tui_sessions_t *v, size_t session, size_t revision,
                           size_t first, size_t last, int goal)
{
    const mu_task_options_t *o = &v->setup->options;
    const mu_history_info_t *p = &v->resume.source;
    const char *error;
    mu_budget_t *budget = &v->receipt.budget;
    mu_tui_sessions_hide(v);
    error = discover(v);
    if (error) return error;
    if (!v->store) return "No saved sessions in this workspace. Use /sessions to review saving";
    error = mu_resume_select(v->store, session, first, last, goal, &v->resume);
    if (!error) error = mu_tui_sessions_status(v, v->saved);
    if (error) return error;
    if (revision && p->ref.revision != revision) return "Session changed. Refresh /sessions";
    if (o->allow_read) {
        v->changes = mu_changes_open(v->setup->workspace, &v->setup->identity);
        if (!v->changes) return "Cannot allocate resume report";
        mu_changes_bind(v->changes, &v->receipt, o->snapshots);
    }
    error = mu_history_receipt(v->store, p->ref, &v->receipt);
    if (error) { mu_tui_sessions_hide(v); return error; }
    mu_changes_resume(v->changes, &v->receipt);
    if (!append(v, "Resume session #%zu    revision %zu    %s    %zu saved turn%s\n%s",
                p->ref.session, p->ref.revision, mu_resume_outcome(p), p->turns,
                p->turns == 1 ? "" : "s", v->warning) ||
        !(v->setup->demo ? append(v, "Offline demo    no HTTP requests    %zu steps per Run\n", o->steps) :
            append(v, "New model instance    %s / %s    thinking %s    %zu steps per Run\n",
                o->provider, o->model ? o->model : "choose /model",
                o->effort ? o->effort : "default", o->steps)) ||
        (metered(v) && !append(v,
                "Task requests    %zu granted    %zu charged    %zu known HTTP    %zu remaining%s\n"
                "/resume add N    preview an additional 1..128 requests\n",
                budget->granted, budget->charged, budget->http,
                mu_budget_left(*budget), v->receipt.known ? "" : " (prior allowance unknown)")) ||
        (v->receipt.planning && !append(v, "Read-only plan revision %zu. Resume to revise, then accept again.\n", v->receipt.planning)) ||
        (v->receipt.live && !append(v, "Unconfirmed resources    %zu    inspect before continuing\n", v->receipt.live)) ||
        (*v->receipt.resources && !append(v, "Last resource observations\n%s", v->receipt.resources)) ||
        (v->receipt.uncertain && !append(v, "Earlier effects need verification\n")) ||
        !(goal ? append(v, "Original task only    all other records omitted") :
            append(v, "Selected turns %zu-%zu    %zu turns omitted%s", v->resume.first, v->resume.last,
                p->turns - (v->resume.last - v->resume.first + 1),
                v->resume.first > 1 ? " except original task" : "")) ||
        !append(v, "    %zu / %u bytes\n", v->resume.size, MU_CONTEXT_ATTACHMENT_CAP) ||
        (v->resume.corrections && !append(v, "Also retained    %zu earlier steering records\n", v->resume.corrections)) ||
        !highlights(v) ||
        !append(v, "Old user messages carry task text only. Tool results may include old rules or skills.\n"
            "Read current AGENTS.md on submit. Historical data grants no approval. Verify effects.\n"
            "/resume %zu FIRST LAST    adjust turns    /resume %zu goal    original task only\n",
            p->ref.session, p->ref.session) ||
        !append(v, "%s\n\n",
            v->enabled ? "/resume send TASK    confirm history, model and allowance    Esc    cancel" :
            "Saving is off. Use /sessions enable and preview again before continuing")) {
        mu_tui_sessions_hide(v);
        return "Cannot display resume preview";
    }
    /* The local check state must be visible before a long payload. Keep the
     * exact attachment last so the local-only facts are outside its scope. */
    if (v->changes && o->snapshots && !v->receipt.gap) {
        error = mu_changes_report(v->changes, NULL, 0, v->panel + v->used, sizeof(v->panel) - v->used, NULL);
        if (error) { mu_tui_sessions_hide(v); return error; }
        v->used += strlen(v->panel + v->used);
    } else if (!append(v, "Earlier file snapshots unavailable or disabled. Recheck the workspace.\n")) {
        mu_tui_sessions_hide(v); return "Cannot display resume coverage";
    }
    if (!append(v, "\nExact historical attachment (untrusted)\n%s\n", v->resume.json)) {
        mu_tui_sessions_hide(v); return "Cannot display resume preview";
    }
    v->preview = 1;
    v->expires = p->expires;
    return NULL;
}

const char *mu_tui_sessions_resume(mu_tui_sessions_t *v, char *args)
{
    char *from, *through;
    size_t id, first = 0, last = 0;
    int goal;
    if (!*args) return mu_tui_sessions_command(v, args, 0);
    if (!strncmp(args, "add ", 4)) {
        size_t amount;
        mu_budget_t b = v->receipt.budget;
        if (!v->preview || !v->enabled || !metered(v)) return "Open a saved metered task with /resume ID";
        if (v->extra) return "Reopen the preview to change the proposed amount";
        if (!mu_decimal(args + 4, &amount) || amount > 128 || !mu_budget_add(&b, amount) ||
            b.granted > INT64_MAX) return "Use /resume add N with 1..128 requests";
        if (!append(v, "\nProposed addition    %zu    %zu remaining after /resume send TASK\n",
            amount, mu_budget_left(b))) return "Cannot display new allowance";
        v->extra = amount;
        return "Additional requests proposed. /resume send TASK confirms";
    }
    mu_tui_sessions_hide(v);
    from = next(args);
    through = next(from);
    goal = from && !strcmp(from, "goal") && !through;
    if (!mu_decimal(args, &id) || !id ||
        (from && !goal && (!mu_decimal(from, &first) || !first)) ||
        (through && (!mu_decimal(through, &last) || !last)))
        return "Usage: /resume ID [FIRST [LAST] | goal]";
    return preview(v, id, 0, first, last, goal);
}

const char *mu_tui_sessions_key(mu_tui_sessions_t *v, mu_tui_key_t key)
{
    if (key == MU_KEY_ENTER) {
        mu_history_ref_t ref = v->items[v->selected].info.ref;
        if (v->items[v->selected].expired) return "Session expired. Only deletion and reconciliation remain";
        return preview(v, ref.session, ref.revision, 0, 0, 0);
    }
    if (key == MU_KEY_LEFT || key == MU_KEY_RIGHT) {
        if (key == MU_KEY_RIGHT) {
            if (!v->more || v->offset > SIZE_MAX - MU_SESSION_PAGE) return "Last page";
            return browse(v, v->offset + MU_SESSION_PAGE);
        }
        if (!v->offset) return "First page";
        return browse(v, v->offset < MU_SESSION_PAGE ? 0 : v->offset - MU_SESSION_PAGE);
    }
    v->selected = (v->selected + (key == MU_KEY_UP ? v->count - 1 : 1)) % v->count;
    return list_page(v) ? NULL : "Cannot display sessions";
}

const char *mu_tui_sessions_confirm(mu_tui_sessions_t *v, const char *task, mu_turn_input_t *input)
{
    const char *error;
    if (!v->preview || !v->enabled) return "Enable saving and open /resume ID before sending";
    if (!mu_tui_plain_task(task)) return "Use /resume send TASK with a plain instruction";
    if (v->receipt.live) return "Inspect /jobs or reconcile unconfirmed resources in /sessions before resuming";
    if (metered(v) && !mu_budget_left(v->receipt.budget) && !v->extra)
        return "Request limit reached. Use /resume add N and confirm the preview";
    error = mu_tui_setup_ready(v->setup);
    if (!error) error = mu_history_check(v->store, v->resume.source.ref);
    if (error) { mu_tui_sessions_hide(v); return error; }
    *input = (mu_turn_input_t){.source = MU_INPUT_HANDOFF, .text = task, .attachment = v->resume.json};
    return NULL;
}

const char *mu_tui_sessions_shell(mu_tui_sessions_t *v, int hold)
{
    const char *error;
    error = discover(v);
    if (error) return error;
    if (!v->store) return NULL;
    error = mu_history_shell_begin(v->store);
    if (error || hold) return error;
    return mu_tui_sessions_shell_done(v);
}

const char *mu_tui_sessions_shell_done(mu_tui_sessions_t *v)
{
    return v->store ? mu_history_shell_end(v->store) : NULL;
}
