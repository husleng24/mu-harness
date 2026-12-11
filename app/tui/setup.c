#define _XOPEN_SOURCE 700
#include "setup.h"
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
}
const char *mu_tui_setup_init(mu_tui_setup_t *s, int argc, char **argv)
{
    const char *error;
    char resolved[PATH_MAX];
    struct stat workspace;
    *s = (mu_tui_setup_t){0};
    s->options = mu_task_options_defaults();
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
        s->options.requests = s->selection.requests; s->options.steps = s->selection.steps;
    }
    if (!mu_task_options_overlay(argc, argv, &s->options)) return "Invalid TUI options; use mu --help";
    if (!mu_settings_word(s->options.provider, sizeof(s->selection.provider)) ||
        (s->options.model != NULL && !mu_settings_word(s->options.model, sizeof(s->selection.model))))
        return "Provider/model IDs must be printable ASCII words (31/127 bytes maximum)";
    if (s->demo && (s->options.model != NULL || s->options.effort != NULL || s->options.max_tokens != 0 ||
                   strcmp(s->options.provider, "codex") != 0)) return "Demo cannot select production model parameters";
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
    return NULL;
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
const char *mu_tui_setup_command(mu_tui_setup_t *s, const char *command, int can_change, int *handled)
{
    const char *error;
    *handled = 1;
    if (strcmp(command, "/model") == 0) { s->panel = 1; return "Choose /model PROVIDER MODEL; /settings save remembers the choice"; }
    if (strcmp(command, "/permissions") == 0) { s->panel = 2; return "Review workspace and provider before granting read/send access"; }
    if (strcmp(command, "/status") == 0) { s->panel = 3; return "Effective configuration; credentials are checked only on submission"; }
    if (strcmp(command, "/login") == 0) { s->panel = 4; return "Authentication instructions only; no login, refresh or inference was started"; }
    if (strcmp(command, "/limits") == 0) { s->panel = 3; return "Usage: /limits REQUESTS STEPS (session requests, per-Run steps; each 1..128)"; }
    if (strcmp(command, "/settings") == 0) { s->panel = 3; return "Use /settings save to persist model and request/step limits, never permissions"; }
    if (strncmp(command, "/model ", 7) != 0 && strncmp(command, "/permissions ", 13) != 0 &&
        strncmp(command, "/limits ", 8) != 0 && strcmp(command, "/settings save") != 0) { *handled = 0; return NULL; }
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
        s->panel = 3;
        return "Limits changed for this process; /settings save persists them. No automatic retry";
    }
    if (strncmp(command, "/model ", 7) == 0) {
        char name[32], model[128];
        const char *value = command + 7, *space = strchr(value, ' ');
        size_t n;
        s->panel = 1;
        if (s->demo) return "Demo is explicitly offline; restart without --demo for production";
        if (space == NULL || (n = (size_t)(space - value)) == 0 || n >= sizeof(name) ||
            !mu_settings_word(space + 1, sizeof(model))) return "Usage: /model PROVIDER MODEL (one ID, no spaces)";
        memcpy(name, value, n); name[n] = 0;
        if (login_help(name) == NULL) return "Provider unavailable in this build; no fallback";
        strcpy(model, space + 1);
        if (strcmp(name, s->selection.provider) != 0) s->options.allow_read = 0;
        strcpy(s->selection.provider, name); strcpy(s->selection.model, model);
        s->options.effort = NULL; s->options.max_tokens = 0;
        bind_selection(s);
        return "Model selected for this process; /settings save remembers it. Credentials/model access not checked";
    }
    if (strncmp(command, "/permissions ", 13) == 0) {
        const char *value = command + 13;
        s->panel = 2;
        if (strcmp(value, "none") == 0) s->options.allow_read = s->options.allow_write = s->options.allow_exec = 0;
        else if (strcmp(value, "read") == 0) {
            if (!s->demo && (s->options.model == NULL || login_help(s->options.provider) == NULL))
                return "Select an available provider/model before granting read/send permission";
            s->options.allow_read = 1;
        } else if (strcmp(value, "write on") == 0) s->options.allow_write = 1;
        else if (strcmp(value, "write off") == 0) s->options.allow_write = 0;
        else if (strcmp(value, "exec on") == 0) s->options.allow_exec = 1;
        else if (strcmp(value, "exec off") == 0) s->options.allow_exec = 0;
        else return "Usage: /permissions read|none|write on|write off|exec on|exec off";
        return "Permissions updated for this process only; writes/exec still need fresh per-request approval";
    }
    if (s->demo) return "Demo does not load or save production settings";
    if (s->options.model == NULL || login_help(s->options.provider) == NULL) return "Select an available provider/model before saving";
    s->selection.requests = s->options.requests; s->selection.steps = s->options.steps;
    error = mu_settings_save(s->directory, &s->selection);
    if (error != NULL) return error;
    s->loaded = 1;
    return "Settings saved: model and request/step limits only; permissions and credentials are not stored";
}
int mu_tui_setup_describe(const mu_tui_setup_t *s, char *text, size_t capacity)
{
    const char *auth = login_help(s->options.provider);
    int n;
    size_t used;
    n = snprintf(text, capacity,
        "Workspace: %s\nModel: %s / %s%s\nRead/send: %s | write: %s | exec: %s\n"
        "Limits: requests=%zu per session; steps=%zu per Run (finite, no automatic retry)\n",
        s->workspace, s->demo ? "offline" : s->options.provider,
        s->demo ? "demo" : s->options.model == NULL ? "not selected" : s->options.model,
        !s->demo && auth == NULL ? " [unavailable in this build]" : "",
        s->options.allow_read ? "allowed this process" : "not allowed",
        s->options.allow_write ? "ask each time" : "disabled", s->options.allow_exec ? "ask each time" : "disabled",
        s->options.requests, s->options.steps);
    if (n < 0 || (size_t)n >= capacity) return 0;
    used = (size_t)n;
    if (s->panel == 1) {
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
    }
    n = snprintf(text + used, capacity - used,
        "\n/model PROVIDER MODEL | /limits REQUESTS STEPS | /settings save | /login\n"
        "/permissions read allows reading this workspace and sending task-related files, including root AGENTS.md,\n"
        "to %s. /permissions none revokes access; write on|off and exec on|off only enable per-action review.\n"
        "Working directory and approvals are NOT a sandbox. No rules/credentials/model request loaded on startup.\n",
        s->demo ? "the offline demo (no network)" : s->options.provider);
    if (n < 0 || (size_t)n >= capacity - used) return 0;
    used += (size_t)n;
    if (s->panel == 3) {
        n = snprintf(text + used, capacity - used,
            "Settings: %s%s\nPrecedence: defaults < saved settings < explicit CLI; /model changes this process.\n"
            "Credentials: checked on submit, not verified here. Tokens=%zu (0=provider default); effort=%s; command timeout=%llu ms.\n",
            s->demo ? "disabled for demo" : s->directory,
            s->loaded ? " (loaded/saved; explicit CLI may override)" : " (no saved defaults loaded)",
            s->options.max_tokens, s->options.effort == NULL ? "default" : s->options.effort,
            (unsigned long long)s->options.command_timeout_ms);
        if (n < 0 || (size_t)n >= capacity - used) return 0;
    } else if (s->panel == 4) {
        n = snprintf(text + used, capacity - used, "%s\n",
            s->demo ? "Offline demo needs no credentials." : auth == NULL ? "Provider not compiled; /model lists choices." : auth);
        if (n < 0 || (size_t)n >= capacity - used) return 0;
    }
    return 1;
}
