#include "shell.h"
#include "jobs.h"
#include "decimal.h"
#include <string.h>

const char *mu_tui_shell_offer(mu_tui_shell_t *s, const mu_tui_setup_t *setup, const char *line, const char *blocked)
{
    const char *error;
    size_t prefix = line[0] == '!' && line[1] == '!' ? 2 : 1;
    if (s->reviewing || s->worker || s->tree.owner) return "Shell already active";
    if (line[0] != '!' || !line[prefix] || strlen(line) > MU_CONTEXT_TASK_CAP)
        return "Usage: !command shares its result, !!command stays local";
    if (!setup->options.scope.exec) return "Shell disabled; review /permissions exec on";
    if (!mu_tui_workspace_current(setup)) return "Shell workspace changed or inaccessible";
    if (prefix == 1) {
        if (blocked) return blocked;
        if (s->pending) return "Shell result pending; submit your task or /shell clear";
        error = mu_tui_setup_ready(setup);
        if (error) return error;
    }
    if (s->count == MU_TUI_SHELL_COUNT) return "Shell history full; /shell clear before executing";
    s->items[s->count].local = prefix == 2;
    s->background = 0;
    strcpy(s->items[s->count].line, line);
    s->reviewing = 1; s->visible = s->count + 1;
    return NULL;
}
static const char *release_tree(mu_tui_shell_t *s, const char *error)
{
    if (mu_trees_close(s->tree.owner)) return "Worktree cleanup incomplete";
    s->tree.owner = NULL;
    return error;
}
const char *mu_tui_shell_tree(mu_tui_shell_t *s, const mu_tui_setup_t *setup, const char *args)
{
    const mu_task_options_t *o = &setup->options;
    const char *error;
    if (s->reviewing || s->worker || s->tree.owner) return "Worktree review busy";
    if (!o->worktrees) return "Use --worktrees DIR for a private batch directory";
    if (o->plan || !o->allow_read || !o->scope.exec || (*args && !o->scope.write))
        return "Worktree permissions disabled";
    if (*args && o->receipt && o->receipt->local_request) return "Inspect /review before another effect";
    s->tree.owner = mu_trees_open(setup->workspace,&setup->identity,o->worktrees,o->command_timeout_ms,&error);
    if (!s->tree.owner) return error;
    s->tree.changes = o->scope.changes;
    s->worker = mu_tui_worker_start_tree(&s->tree,args,&error);
    if (!s->worker) return release_tree(s,error);
    s->visible = 1;
    return NULL;
}
const char *mu_tui_shell_answer(mu_tui_shell_t *s, const mu_tui_setup_t *setup, int allow)
{
    const char *error;
    const mu_tui_shell_item_t *item;
    int background = s->background, service = s->service;
    if (!s->reviewing) return "No shell command awaiting review";
    s->background = s->service = 0;
    s->reviewing = 0; s->visible = 0;
    if (s->tree.owner) {
        if (!allow) return release_tree(s,"Worktree operation declined");
        if (!setup->options.scope.exec || !setup->options.scope.write || !mu_tui_workspace_current(setup))
            return release_tree(s,"Worktree permissions or identity changed");
        s->worker = mu_tui_worker_start_tree(&s->tree,NULL,&error);
        if (!s->worker) return release_tree(s,error);
        s->visible = 1;
        return NULL;
    }
    if (!allow) return service ? "MCP launch declined" : "Shell declined; draft retained";
    if (!setup->options.scope.exec || !mu_tui_workspace_current(setup)) return "Shell workspace changed or inaccessible";
    if (service) {
        if (!setup->options.scope.mcp) return "Service disabled";
        s->worker = mu_tui_worker_start_mcp(&setup->options.scope, &error);
        if (s->worker) { s->service = 1; s->visible = 1; }
        return error;
    }
    item = &s->items[s->count];
    if (background) return mu_tui_job_start(setup, item->line + 2, background == 2);
    s->worker = mu_tui_worker_start_shell(setup, item->line + (item->local ? 2 : 1), &error);
    if (s->worker) s->visible = s->count + 1;
    return error;
}
int mu_tui_shell_poll(mu_tui_shell_t *s)
{
    mu_tui_snapshot_t view;
    mu_tui_shell_item_t *item = &s->items[s->count];
    mu_tui_worker_snapshot(s->worker, &view);
    if (!view.done) return 0;
    if (s->tree.owner) {
        if (mu_tui_worker_close(s->worker)) return -1;
        s->worker = NULL;
        s->local_error = view.error;
        if (s->tree.pending && !view.error && !view.cancelled) {
            s->reviewing = 1;
            return 3;
        }
        if (!s->tree.accepting && (view.error || view.cancelled)) {
            s->tree.text[0] = 0;
            if (!view.error) s->local_error = "Worktree inspection cancelled";
        }
        s->visible = 0;
        if (release_tree(s,NULL)) return -1;
        return s->tree.accepting ? 4 : 3;
    }
    if (s->service) {
        if (mu_tui_worker_close(s->worker)) return -1;
        s->worker = NULL;
        s->service = 0; s->visible = 0;
        s->local_error = view.error;
        return 2;
    }
    /* The process owns a byte span, not a C string. Only publish the local
     * copy after the worker, descriptors and child are all reclaimed. */
    s->latest = view.execution ? *view.execution : (mu_execution_t){.code=-1};
    if (view.shell.size && view.shell.size < sizeof(item->report)) {
        memcpy(item->report, view.shell.data, view.shell.size);
        item->report[view.shell.size] = 0;
    } else item->error = view.error ? view.error : "No shell report available";
    if (mu_tui_worker_close(s->worker)) return -1;
    s->worker = NULL; ++s->count;
    item->cancelled = view.cancelled;
    if (!item->local && !item->error && !item->cancelled) s->pending = s->count;
    return 1;
}
const char *mu_tui_shell_history(mu_tui_shell_t *s, const char *args)
{
    size_t index = s->count;
    if (s->reviewing || s->worker || s->tree.owner) return "Shell already active";
    if (!strcmp(args, "clear")) {
        memset(s, 0, sizeof(*s));
        return "Local shell history cleared; submitted history unchanged";
    }
    if (!s->count) return "No local shell history";
    if (*args && (!mu_decimal(args, &index) || !index || index > s->count))
        return "Usage: /shell [NUMBER] or /shell clear";
    s->visible = index;
    return NULL;
}
const char *mu_tui_shell_report(const mu_tui_shell_t *s)
{
    return s->pending ? s->items[s->pending - 1].report : NULL;
}
void mu_tui_shell_accepted(mu_tui_shell_t *s) { s->pending = 0; }
