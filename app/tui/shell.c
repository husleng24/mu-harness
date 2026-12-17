#include "shell.h"
#include "jobs.h"
#include "decimal.h"
#include <string.h>

const char *mu_tui_shell_offer(mu_tui_shell_t *s, const mu_tui_setup_t *setup, const char *line, const char *blocked)
{
    const char *error;
    size_t prefix = line[0] == '!' && line[1] == '!' ? 2 : 1;
    if (s->reviewing || s->worker) return "Shell already active";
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
const char *mu_tui_shell_answer(mu_tui_shell_t *s, const mu_tui_setup_t *setup, int allow)
{
    const char *error;
    const mu_tui_shell_item_t *item;
    int background = s->background, service = s->service;
    if (!s->reviewing) return "No shell command awaiting review";
    s->background = s->service = 0;
    s->reviewing = 0; s->visible = 0;
    if (!allow) return service ? "MCP launch declined" : "Shell declined; draft retained";
    if (!setup->options.scope.exec || !mu_tui_workspace_current(setup)) return "Shell workspace changed or inaccessible";
    if (service) {
        if (!setup->options.scope.mcp) return "Service disabled";
        s->worker = mu_tui_worker_start_mcp(setup->options.scope.mcp, &error);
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
    if (s->service) {
        if (mu_tui_worker_close(s->worker)) return -1;
        s->worker = NULL;
        s->service = 0; s->visible = 0;
        s->service_error = view.error;
        return 2;
    }
    /* The process owns a byte span, not a C string. Only publish the local
     * copy after the worker, descriptors and child are all reclaimed. */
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
    if (s->reviewing || s->worker) return "Shell already active";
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
