#define _XOPEN_SOURCE 700
#include "setup.h"
#include "catalog.h"
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static const char *login_help(const char *name)
{
#ifdef MU_WITH_RUN
    size_t count, i;
    const mu_provider_choice_t *choices = mu_provider_choices(&count);
    for (i = 0; i < count; ++i) if (strcmp(name, choices[i].name) == 0) return choices[i].login_help;
#else
    (void)name;
#endif
    return NULL;
}
static void bind_selection(mu_tui_setup_t *s)
{
    s->options.provider = s->selection.provider;
    s->options.model = s->selection.model[0] ? s->selection.model : NULL;
    s->options.effort = s->selection.effort[0] ? s->selection.effort : NULL;
}
const char *mu_tui_setup_init(mu_tui_setup_t *s, int argc, char **argv)
{
    const char *error;
    char resolved[PATH_MAX];
    struct stat workspace;
    *s = (mu_tui_setup_t){0};
    s->options = mu_task_options_defaults();
    s->options.requests = 4; /* Workbench session default, never a mu run allowance. */
    /* Submission permits reads and sending; writes and commands still prompt. */
    s->options.allow_read = 1;
    s->options.scope.write = 1;
    s->options.scope.exec = 1;
    strcpy(s->selection.provider, s->options.provider);
    s->selection.requests = s->options.requests; s->selection.steps = s->options.steps;
    s->demo = argc > 0 && strcmp(argv[0], "--demo") == 0;
    if (s->demo) { --argc; ++argv; }
    else {
        error = mu_settings_directory(s->directory);
        if (error != NULL) return error;
        error = mu_settings_load(s->directory, &s->selection, &s->loaded);
        if (error != NULL) return error;
        bind_selection(s);
        /* Parse an explicit override independently of the persisted level. */
        s->options.effort = NULL;
        s->options.requests = s->selection.requests; s->options.steps = s->selection.steps;
    }
    if (!mu_task_options_start(argc, argv, &s->options, &s->start)) return "Invalid TUI options; use mu --help";
    if (!mu_settings_word(s->options.provider, sizeof(s->selection.provider)) ||
        (s->options.model != NULL && !mu_settings_word(s->options.model, sizeof(s->selection.model))))
        return "Provider/model IDs must be printable ASCII words (31/127 bytes maximum)";
    if (s->demo && (s->options.model != NULL || s->options.effort != NULL || s->options.max_tokens != 0 ||
                   strcmp(s->options.provider, "codex") != 0)) return "Demo cannot select production model parameters";
    if (s->options.effort) {
        if (!s->options.model || !mu_settings_word(s->options.effort, sizeof(s->selection.effort)) ||
            !mu_catalog_accepts(s->options.provider, s->options.model, s->options.effort))
            return "Unsupported --reasoning-effort for the selected provider/model";
        strcpy(s->selection.effort, s->options.effort);
    } else if (!s->options.model || strcmp(s->options.provider, s->selection.provider) ||
               strcmp(s->options.model, s->selection.model)) s->selection.effort[0] = 0;
    if (s->options.provider != s->selection.provider) strcpy(s->selection.provider, s->options.provider);
    if (s->options.model == NULL) s->selection.model[0] = 0;
    else if (s->options.model != s->selection.model) strcpy(s->selection.model, s->options.model);
    bind_selection(s);
    if (s->options.workspace == NULL) {
        if (getcwd(resolved, sizeof(resolved)) == NULL) return "Cannot resolve current working directory";
    } else if (realpath(s->options.workspace, resolved) == NULL) return "Cannot resolve selected workspace";
    if (stat(resolved, &workspace) != 0 || !S_ISDIR(workspace.st_mode)) return "Workspace must be an accessible directory";
    if (strlen(resolved) >= sizeof(s->workspace)) return "Workspace path exceeds 4095 bytes";
    strcpy(s->workspace, resolved); s->options.workspace = s->workspace;
    s->identity = (mu_workspace_id_t){(uintmax_t)workspace.st_dev, workspace.st_ino};
    s->options.workspace_id = &s->identity;
    return NULL;
}
int mu_tui_workspace_current(const mu_tui_setup_t *s)
{
    struct stat root;
    return stat(s->workspace, &root) == 0 && S_ISDIR(root.st_mode) &&
        (uintmax_t)root.st_dev == s->identity.device && root.st_ino == s->identity.inode;
}
const char *mu_tui_setup_ready(const mu_tui_setup_t *s)
{
    if (!s->demo) {
        if (login_help(s->options.provider) == NULL) return "Provider unavailable in this build; /model lists choices. No fallback";
        if (s->options.model == NULL) return "Choose /model PROVIDER MODEL before submitting; no request sent";
    }
    if (!s->options.allow_read) return "Read/send not allowed; review /permissions, then /permissions read";
    return NULL;
}
const char *mu_tui_setup_select(mu_tui_setup_t *s, const char *provider, const char *model, const char *effort)
{
    mu_settings_t next = s->selection;
    int changed = strcmp(provider, next.provider) != 0;
    if (s->demo) return "Demo is explicitly offline; restart without --demo for production";
    if (!login_help(provider)) return "Provider unavailable in this build; no fallback";
    if (!mu_settings_word(provider, sizeof(next.provider)) || !mu_settings_word(model, sizeof(next.model)))
        return "Usage: /model PROVIDER MODEL (one ID, no spaces)";
    if ((effort && !mu_settings_word(effort, sizeof(next.effort))) || !mu_catalog_accepts(provider, model, effort))
        return "Unsupported thinking level; /thinking lists choices";
    /* Before the first model is chosen, the initial provider is only a tab. */
    if (changed && s->options.model) s->options.allow_read = 0;
    if (changed || strcmp(model, next.model)) {
        if (s->options.model) s->options.scope.search = 0;
        s->options.max_tokens = 0;
    }
    strcpy(next.provider, provider); strcpy(next.model, model); strcpy(next.effort, effort ? effort : "");
    s->selection = next;
    bind_selection(s);
    s->panel = 0;
    return "Model selected for this process; /settings save remembers model and level";
}
const char *mu_tui_setup_command(mu_tui_setup_t *s, const char *command, int can_change, mu_tui_setup_action_t *action)
{
    const char *error;
    *action = MU_SETUP_FEEDBACK;
    if (strcmp(command, "/model") == 0 || strcmp(command, "/model ") == 0) {
        s->panel = MU_TUI_MODELS_PANEL;
        if (!can_change) return "Use /new before changing models";
        if (s->demo) return "Offline demo has no production model";
        *action = MU_SETUP_MODELS;
        return "Choose /model PROVIDER MODEL; /settings save remembers the choice";
    }
    if (!strcmp(command, "/thinking") || !strncmp(command, "/thinking ", 10)) {
        const char *level = strchr(command, ' ');
        if (!can_change) return "Use /new before changing the thinking level";
        if (s->demo) return "Offline demo has no thinking level";
        if (!s->options.model || !login_help(s->options.provider)) return "Choose a model with /model first";
        if (!level || !level[1]) {
            if (!mu_catalog_levels(s->options.provider, s->options.model)->id)
                return "Provider default only for this model; no thinking override";
            *action = MU_SETUP_THINKING;
            return "Choose a thinking level";
        }
        ++level;
        return mu_tui_setup_select(s, s->options.provider, s->options.model, strcmp(level, "default") ? level : NULL);
    }
    if (strcmp(command, "/permissions") == 0) { s->panel = MU_TUI_ACCESS_PANEL; return "Review workspace access and the selected provider"; }
    if (strcmp(command, "/status") == 0) { s->panel = MU_TUI_STATUS_PANEL; return "Effective configuration; credentials are checked only on submission"; }
    if (strcmp(command, "/login") == 0) {
        s->panel = MU_TUI_LOGIN_PANEL; s->login_error = NULL;
        if (!s->demo && !strcmp(s->options.provider, "codex")) {
            if (!can_change) return "Use /new after cleanup before signing in";
            *action = MU_SETUP_LOGIN;
        }
        return "Sign-in instructions; never paste credentials in the task editor";
    }
    if (strcmp(command, "/limits") == 0) { s->panel = MU_TUI_STATUS_PANEL; return "Usage: /limits REQUESTS STEPS (session requests, per-Run steps; each 1..128)"; }
    if (strcmp(command, "/settings") == 0) { s->panel = MU_TUI_STATUS_PANEL; return "Use /settings save to persist model, thinking and limits, never permissions"; }
    if (strncmp(command, "/model ", 7) != 0 && strncmp(command, "/permissions ", 13) != 0 &&
        strncmp(command, "/limits ", 8) != 0 && strcmp(command, "/settings save") != 0) { *action = MU_SETUP_UNKNOWN; return NULL; }
    if (!can_change) return "Use /new after cleanup before changing configuration";
    if (strncmp(command, "/limits ", 8) == 0) {
        char values[64], *space, *args[4];
        size_t length = strlen(command + 8);
        if (length >= sizeof(values)) return "Usage: /limits REQUESTS STEPS (each 1..128)";
        memcpy(values, command + 8, length + 1); space = strchr(values, ' ');
        if (space == NULL) return "Usage: /limits REQUESTS STEPS (each 1..128)";
        *space++ = 0;
        args[0] = "--requests"; args[1] = values; args[2] = "--steps"; args[3] = space;
        if (!mu_task_options_overlay(4, args, &s->options)) return "Usage: /limits REQUESTS STEPS (each 1..128)";
        s->panel = MU_TUI_STATUS_PANEL;
        return "Limits changed for this process; /settings save persists them. No automatic retry";
    }
    if (strncmp(command, "/model ", 7) == 0) {
        char name[32];
        const char *value = command + 7, *space = strchr(value, ' ');
        size_t n;
        s->panel = MU_TUI_MODELS_PANEL;
        if (!space || !(n = (size_t)(space - value)) || n >= sizeof(name)) return "Usage: /model PROVIDER MODEL (one ID, no spaces)";
        memcpy(name, value, n); name[n] = 0;
        return mu_tui_setup_select(s, name, space + 1, NULL);
    }
    if (strncmp(command, "/permissions ", 13) == 0) {
        const char *value = command + 13;
        s->panel = MU_TUI_ACCESS_PANEL;
        if (strcmp(value, "none") == 0) {
            s->options.allow_read = 0;
            s->options.scope = (mu_local_scope_t){0};
        }
        else if (strcmp(value, "read") == 0) {
            if (!s->demo && (s->options.model == NULL || login_help(s->options.provider) == NULL))
                return "Select an available provider/model before granting read/send permission";
            s->options.allow_read = 1;
        } else if (strcmp(value, "search on") == 0) {
            if (!s->options.allow_read) return "Use /permissions read before enabling discovery";
            s->options.scope.search = 1;
        } else if (strcmp(value, "search off") == 0) s->options.scope.search = 0;
        else if (strcmp(value, "write on") == 0) s->options.scope.write = 1;
        else if (strcmp(value, "write off") == 0) s->options.scope.write = 0;
        else if (strcmp(value, "exec on") == 0) s->options.scope.exec = 1;
        else if (strcmp(value, "exec off") == 0) s->options.scope.exec = 0;
        else return "Usage: /permissions read|none|write on|write off|exec on|exec off|search on|search off";
        return "Permissions updated for this process only; writes/exec still need fresh per-request approval";
    }
    if (s->demo) return "Demo does not load or save production settings";
    if (s->options.model == NULL || login_help(s->options.provider) == NULL) return "Select an available provider/model before saving";
    s->selection.requests = s->options.requests; s->selection.steps = s->options.steps;
    error = mu_settings_save(s->directory, &s->selection);
    if (error != NULL) return error;
    s->loaded = 1;
    return "Settings saved: model, thinking and limits only; no permissions or credentials";
}
int mu_tui_setup_describe(const mu_tui_setup_t *s, char *text, size_t capacity)
{
    const char *auth = login_help(s->options.provider);
    int n;
    size_t used;
    const char *title = s->panel == MU_TUI_MODELS_PANEL ? "Models" : s->panel == MU_TUI_ACCESS_PANEL ? "Permissions" :
        s->panel == MU_TUI_STATUS_PANEL ? "Session settings" : s->panel == MU_TUI_LOGIN_PANEL ? "Sign in" :
        s->demo ? "OFFLINE DEMO   Real local tools, no network" : "Workspace";
    if (s->panel == MU_TUI_LOGIN_PANEL && s->login_error) {
        n = snprintf(text, capacity, "Codex sign-in\n%s\n\n/login   Choose a sign-in method\n", s->login_error);
        return n >= 0 && (size_t)n < capacity;
    }
    n = snprintf(text, capacity,
        "%s\nDirectory   %s\nModel       %s / %s%s%s%s\nAccess      Read/send: %s   write: %s   exec: %s   search: %s\n"
        "Limits      %zu requests per session   %zu steps per Run%s\n",
        title, s->workspace, s->demo ? "offline" : s->options.provider,
        s->demo ? "demo" : s->options.model == NULL ? "not selected" : s->options.model,
        !s->demo && auth == NULL ? " [unavailable in this build]" : "",
        s->options.model ? "   Thinking: " : "", s->options.model ? (s->options.effort ? s->options.effort : "default") : "",
        s->options.allow_read ? "this process" : "not allowed",
        s->options.scope.write ? "ask" : "off", s->options.scope.exec ? "ask" : "off",
        s->options.scope.search ? "on" : "off",
        s->options.requests, s->options.steps, s->options.parallel ? "   shared with children" :
        s->demo || !auth ? "   request cap inactive" : "");
    if (n < 0 || (size_t)n >= capacity) return 0;
    used = (size_t)n;
    if (!s->panel) return 1;
    if (s->panel == MU_TUI_MODELS_PANEL) {
        n = snprintf(text + used, capacity - used, "Compiled providers:");
        if (n < 0 || (size_t)n >= capacity - used) return 0;
        used += (size_t)n;
#ifdef MU_WITH_RUN
        {
            size_t count, i;
            const mu_provider_choice_t *choices = mu_provider_choices(&count);
            for (i = 0; i < count; ++i) {
                n = snprintf(text + used, capacity - used, " %s", choices[i].name);
                if (n < 0 || (size_t)n >= capacity - used) return 0;
                used += (size_t)n;
            }
        }
#else
        n = snprintf(text + used, capacity - used, " none (build with a model service; --demo is separate)");
        if (n < 0 || (size_t)n >= capacity - used) return 0;
        used += (size_t)n;
#endif
        n = snprintf(text + used, capacity - used, "\n\n/model PROVIDER MODEL    Select for this process\n/login                  Sign in or view provider instructions\n/settings save          Save model, thinking and limits\n");
    } else if (s->panel == MU_TUI_ACCESS_PANEL) {
        n = snprintf(text + used, capacity - used,
            "\n/permissions read      Allow reading this workspace and sending tasks,\n"
            "                       root and nested AGENTS.md and tool results to %s.\n"
            "/permissions none      Revoke access\n"
            "/permissions search on|off   List paths, scan files and send matches\n"
            "/permissions write on|off    Enable or disable file changes\n"
            "/permissions exec on|off     Enable or disable commands\n"
            "/skills   Review enabled directories and their sending scope\n\n"
            "Every change or command requires approval. This is not a sandbox.\n",
            s->demo ? "the offline demo (no network)" : s->options.provider);
    } else if (s->panel == MU_TUI_STATUS_PANEL) {
        mu_task_capacity_t history = mu_task_capacity(s->options.steps, 0);
        n = snprintf(text + used, capacity - used,
            "Context     native append; no automatic compaction\n"
            "History     %zu records / %zu bytes (public, shared across turns)\n"
            "Batch       %u actions / %u name/argument bytes\n"
            "Settings    %s%s\nPriority    CLI overrides saved settings, then defaults\n"
            "Credentials checked only on submit, not verified here\n"
            "Output cap  %zu (0 = default)   timeout: %llu ms\n"
            "\n/limits REQUESTS STEPS    /settings save    /permissions\n",
            history.records, history.bytes, MU_TASK_ACTIONS, MU_TASK_ACTION_BYTES,
            s->demo ? "disabled for demo" : s->directory,
            s->loaded ? " (loaded/saved; explicit CLI may override)" : " (no saved defaults loaded)",
            s->options.max_tokens, (unsigned long long)s->options.command_timeout_ms);
    } else {
        n = snprintf(text + used, capacity - used, "\n%s\n",
            s->demo ? "Offline demo needs no credentials." : auth == NULL ? "Provider not compiled; /model lists choices." : auth);
    }
    return n >= 0 && (size_t)n < capacity - used;
}
