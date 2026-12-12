#define _POSIX_C_SOURCE 200809L
#include "tui/setup.h"
#include "check.h"
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void)
{
    char root[] = "/tmp/mu-setup-XXXXXX", directory[256], path[300], old[MU_SETTINGS_PATH], text[16384];
    mu_tui_setup_t s;
    mu_settings_t stored = {"not-built", "fixture", 10, 32, ""};
    mu_task_options_t options = {0};
    mu_tui_setup_action_t handled;
    int present;
    char *demo[] = {"--demo"};
    char *override[] = {"--model", "override", "--requests", "12", "--allow-read"};
    char *other[] = {"--provider", "other-service"};
    mu_run_options_t run;
    char *relative[] = {"--workspace", ".", "--allow-read", "--model", "fixture", "--requests", "2", "--", "task"};
    char *one_shot[] = {"--model", "fixture", "--workspace", root, "--allow-read", "--memory", "keep",
                        "--requests", "129", "--steps", "129", "--", "task"};
    CHECK(getcwd(old, sizeof(old)) != NULL && mkdtemp(root) != NULL && chdir(root) == 0);
    CHECK(setenv("HOME", root, 1) == 0 && unsetenv("MU_CONFIG_DIR") == 0);
    CHECK(snprintf(directory, sizeof(directory), "%s/.mu", root) > 0);
    CHECK(snprintf(path, sizeof(path), "%s/settings.json", directory) > 0);
    CHECK(mu_tui_setup_init(&s, 0, NULL) == NULL);
    CHECK(strcmp(s.workspace, root) == 0 && s.options.model == NULL);
    CHECK(s.options.allow_read && s.options.allow_write && s.options.allow_exec);
    options = mu_task_options_defaults();
    CHECK(!options.allow_read && !options.allow_write && !options.allow_exec && !options.requests);
    CHECK(s.options.requests == 4 && s.options.steps == 8 && mu_tui_setup_ready(&s) != NULL);
    CHECK(mu_tui_setup_describe(&s, text, sizeof(text)) && strstr(text, "Read/send: this process") != NULL);
    CHECK(!mu_tui_setup_describe(&s, text, 2));
    CHECK(access(directory, F_OK) != 0);
    CHECK(setenv("MU_CONFIG_DIR", "relative", 1) == 0);
    CHECK(mu_tui_setup_init(&s, 0, NULL) != NULL);
    CHECK(unsetenv("MU_CONFIG_DIR") == 0);
    CHECK(mu_settings_save(directory, &stored) == NULL);
    CHECK(mu_tui_setup_init(&s, 0, NULL) == NULL && s.loaded);
    CHECK(strcmp(s.options.provider, "not-built") == 0 && strcmp(s.options.model, "fixture") == 0);
    CHECK(s.options.requests == 10 && s.options.steps == 32 && mu_tui_setup_ready(&s) != NULL);
    CHECK(mu_tui_setup_init(&s, 5, override) == NULL && strcmp(s.options.model, "override") == 0);
    CHECK(s.options.requests == 12 && s.options.steps == 32 && s.options.allow_read);
    CHECK(mu_settings_load(directory, &stored, &present) == NULL && stored.requests == 10 && strcmp(stored.model, "fixture") == 0);
    CHECK(mu_tui_setup_init(&s, 2, other) == NULL && s.options.model == NULL);
    CHECK(strcmp(s.options.provider, "other-service") == 0);
    CHECK(mu_tui_setup_init(&s, 5, relative) == NULL && strcmp(s.options.workspace, root) == 0);
    CHECK(!mu_task_options_parse(9, relative, &run));
    CHECK(mu_task_options_parse(13, one_shot, &run));
    CHECK(run.task.requests == 129 && run.task.steps == 129 && !run.task.allow_write && !run.task.allow_exec);
    CHECK(!mu_task_options_overlay(13, one_shot, &options));
    CHECK(!mu_task_options_overlay(4, one_shot + 7, &options));
    CHECK(!mu_task_options_overlay(2, one_shot + 5, &options));
    CHECK(mu_tui_setup_init(&s, 1, demo) == NULL && s.demo && !s.loaded && s.options.requests == 4 && s.options.model == NULL);
    CHECK(mu_tui_setup_ready(&s) == NULL && s.options.allow_read);
    CHECK(mu_tui_setup_command(&s, "/limits", 0, &handled) != NULL && handled);
    CHECK(mu_tui_setup_command(&s, "/limits 17 29", 0, &handled) != NULL && s.options.requests == 4);
    CHECK(mu_tui_setup_command(&s, "/limits 17 29", 1, &handled) != NULL && handled);
    CHECK(s.options.requests == 17 && s.options.steps == 29);
    {
        const char *bad[] = {"/limits ", "/limits 1", "/limits 0 8", "/limits 129 8", "/limits 17 0", "/limits 17 8 extra", "/limits -1 8"};
        size_t i;
        for (i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
            CHECK(mu_tui_setup_command(&s, bad[i], 1, &handled) != NULL && handled);
            CHECK(s.options.requests == 17 && s.options.steps == 29);
        }
    }
    CHECK(s.options.allow_write && s.options.allow_exec);
    CHECK(mu_tui_setup_command(&s, "/permissions write off", 1, &handled) != NULL && !s.options.allow_write);
    CHECK(mu_tui_setup_command(&s, "/permissions exec off", 1, &handled) != NULL && !s.options.allow_exec);
    CHECK(mu_tui_setup_command(&s, "/permissions write on", 0, &handled) != NULL && !s.options.allow_write);
    CHECK(mu_tui_setup_command(&s, "/permissions write on", 1, &handled) != NULL && s.options.allow_write);
    CHECK(mu_tui_setup_command(&s, "/permissions exec on", 1, &handled) != NULL && s.options.allow_exec);
    CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled) != NULL);
    CHECK(!s.options.allow_read && !s.options.allow_write && !s.options.allow_exec);
    CHECK(mu_tui_setup_ready(&s) != NULL);
    CHECK(mu_tui_setup_command(&s, "/permissions read", 1, &handled) != NULL && handled && s.options.allow_read);
    CHECK(mu_tui_setup_ready(&s) == NULL && !s.options.allow_write && !s.options.allow_exec);
    CHECK(mu_tui_setup_command(&s, "/not-a-command", 1, &handled) == NULL && !handled);
    CHECK(mu_tui_setup_command(&s, "/model codex fixture", 1, &handled) != NULL && s.options.model == NULL);
    CHECK(mu_tui_setup_command(&s, "/settings save", 1, &handled) != NULL);
    CHECK(mu_settings_load(directory, &stored, &present) == NULL && strcmp(stored.provider, "not-built") == 0);
#ifdef MU_WITH_RUN
    {
        size_t count;
        const mu_provider_choice_t *choices = mu_provider_choices(&count);
        char command[256];
        CHECK(count > 0 && mu_tui_setup_init(&s, 0, NULL) == NULL);
        CHECK(mu_tui_setup_command(&s, "/model", 1, &handled) != NULL && handled == MU_SETUP_MODELS);
        CHECK(mu_tui_setup_describe(&s, text, sizeof(text)) && strstr(text, "Compiled providers:"));
        for (size_t i = 0; i < count; ++i) CHECK(strstr(text, choices[i].name));
        CHECK(s.options.allow_read);
        s.options.max_tokens = 123; s.options.effort = "max";
        CHECK(snprintf(command, sizeof(command), "/model %s fixture", choices[0].name) > 0);
        CHECK(mu_tui_setup_command(&s, command, 0, &handled) != NULL && strcmp(s.options.provider, "not-built") == 0);
        CHECK(mu_tui_setup_command(&s, command, 1, &handled) != NULL && strcmp(s.options.provider, choices[0].name) == 0);
        CHECK(!s.options.allow_read && s.options.max_tokens == 0 && s.options.effort == NULL);
        CHECK(mu_tui_setup_command(&s, "/permissions read", 1, &handled) != NULL && mu_tui_setup_ready(&s) == NULL);
        CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled) && !s.options.allow_write && !s.options.allow_exec);
        CHECK(mu_tui_setup_command(&s, "/settings save", 1, &handled) != NULL);
        CHECK(mu_tui_setup_init(&s, 0, NULL) == NULL && s.options.allow_read && s.options.allow_write && s.options.allow_exec);
        CHECK(mu_tui_setup_ready(&s) == NULL);
        CHECK(strcmp(s.options.model, "fixture") == 0 && strcmp(s.options.provider, choices[0].name) == 0);
        CHECK(mu_tui_setup_command(&s, "/login", 0, &handled) != NULL);
        CHECK(mu_tui_setup_describe(&s, text, sizeof(text)) && strstr(text, choices[0].login_help) != NULL);
        /* A provider without a model is only the starting tab, not a prior recipient. */
        CHECK(mu_tui_setup_init(&s, 2, other) == NULL && s.options.model == NULL);
        CHECK(mu_tui_setup_command(&s, command, 1, &handled) && mu_tui_setup_ready(&s) == NULL);
        CHECK(mu_tui_setup_init(&s, 2, other) == NULL);
        CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled));
        CHECK(mu_tui_setup_command(&s, command, 1, &handled) && mu_tui_setup_ready(&s) != NULL);
        CHECK(s.options.model && strcmp(s.options.model, "fixture") == 0);
        CHECK(!s.options.allow_read && !s.options.allow_write && !s.options.allow_exec);
    }
#endif
    CHECK(unlink(path) == 0 && rmdir(directory) == 0 && chdir(old) == 0 && rmdir(root) == 0);
    puts("tui_setup: defaults, overlays, model ownership and per-process permissions passed");
    return 0;
}
