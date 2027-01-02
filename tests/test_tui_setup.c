#define _POSIX_C_SOURCE 200809L
#include "tui/setup.h"
#include "catalog.h"
#include "tui/demo.h"
#include "conversation.h"
#include "check.h"
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <stdio.h>
#include <errno.h>
#include <sys/inotify.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void replace_root(void)
{
    CHECK(!rename("chosen", "original") && !rename("other", "chosen"));
}
static int change_after_rules(void *context, const mu_context_t *delta)
{
    (void)context;
    if (delta->records[0].kind == MU_RECORD_USER) replace_root();
    return 0;
}
static int allow_read(void *context, const mu_action_t *action)
{
    (void)context;
    return action->name.size == 9 && !memcmp(action->name.data, "read_file", 9);
}
static void workspace_binding(void)
{
    char *args[] = {"--demo", "-C", "chosen"};
    mu_tui_setup_t setup;
    mu_model_adapter_t demo = mu_tui_demo_model();
    int after, watch;
    char events[512];
    FILE *f;
    CHECK(!mkdir("chosen", 0700) && !mkdir("other", 0700));
    f = fopen("other/AGENTS.md", "w");
    CHECK(f && fputs("wrong workspace", f) >= 0 && !fclose(f));
    watch = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    CHECK(watch >= 0 && inotify_add_watch(watch, "other/AGENTS.md", IN_OPEN) >= 0);
    CHECK(!mu_tui_setup_init(&setup, 3, args));
    /* Swap after UI validation but before each independent open. Neither
     * the task's rule snapshot nor the tool should touch the other file. */
    for (after = 0; after < 2; ++after) {
        const char *error;
        mu_host_result_t result;
        mu_host_config_t config = mu_task_host_config(8);
        mu_conversation_t *session = mu_conversation_open(&setup.options, &demo, &error);
        mu_conversation_result_t outcome;
        CHECK(session && mu_tui_workspace_current(&setup));
        config.authorize = allow_read;
        if (after) config.observe = change_after_rules;
        else replace_root();
        outcome = mu_conversation_run(session, (mu_turn_input_t){.text = "read AGENTS.md"}, &config, &result, &error);
        CHECK(read(watch, events, sizeof(events)) < 0 && errno == EAGAIN);
        CHECK(!mu_tui_workspace_current(&setup) && !mu_conversation_ready(session));
        CHECK(mu_conversation_context(session).count == (size_t)after);
        if (after) {
            CHECK(outcome == MU_CONVERSATION_RESULT && result.error == MU_HOST_INITIALIZATION);
            CHECK(result.stage == MU_HOST_STAGE_TOOL);
        } else CHECK(outcome == MU_CONVERSATION_ERROR && error);
        CHECK(!mu_conversation_close(session));
        CHECK(!rename("chosen", "other") && !rename("original", "chosen"));
    }
    CHECK(!close(watch) && !unlink("other/AGENTS.md") && !rmdir("other") && !rmdir("chosen"));
}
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
    CHECK(mu_catalog_images("deepseek", "deepseek-flash") && mu_catalog_images("kimi", "kimi-k3.1-pro"));
    CHECK(!mu_catalog_images("deepseek", "deepseek-v4-pro") && !mu_catalog_images("kimi", "kimi-k2.7-code"));
    CHECK(!mu_catalog_images("other", "deepseek-flash") && !mu_catalog_images("codex", "custom"));
    CHECK(getcwd(old, sizeof(old)) != NULL && mkdtemp(root) != NULL && chdir(root) == 0);
    CHECK(setenv("HOME", root, 1) == 0 && unsetenv("MU_CONFIG_DIR") == 0);
    workspace_binding();
    {
        CHECK(!mu_tui_setup_init(&s, 1, demo));
        CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled));
        CHECK(!s.options.allow_read && !s.options.scope.exec && !s.options.scope.write);
    }
    CHECK(snprintf(directory, sizeof(directory), "%s/.mu", root) > 0);
    CHECK(snprintf(path, sizeof(path), "%s/settings.json", directory) > 0);
    CHECK(mu_tui_setup_init(&s, 0, NULL) == NULL);
    CHECK(strcmp(s.workspace, root) == 0 && s.options.model == NULL);
    CHECK(s.options.allow_read && s.options.scope.write && s.options.scope.exec);
    options = mu_task_options_defaults();
    CHECK(!options.allow_read && !options.scope.write && !options.scope.exec && !options.requests);
    {
        char *search[] = {"--allow-search", "--allow-read"};
        CHECK(!mu_task_options_overlay(1, search, &options) && !options.scope.search);
        CHECK(mu_task_options_overlay(2, search, &options) && options.scope.search && options.allow_read);
        CHECK(!options.scope.write && !options.scope.exec);
    }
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
    {
        char *orders[][4] = {{"--requests", "3", "--steps", "7"},
                             {"--steps", "7", "--requests", "3"}};
        size_t i;
        for (i = 0; i < 2; ++i) {
            CHECK(mu_tui_setup_init(&s, 4, orders[i]) == NULL && s.loaded);
            CHECK(s.options.requests == 3 && s.options.steps == 7);
            CHECK(mu_tui_setup_describe(&s, text, sizeof(text)));
            CHECK(strstr(text, "3 requests per session") && strstr(text, "7 steps per Run"));
        }
    }
    CHECK(mu_settings_load(directory, &stored, &present) == NULL && present &&
          stored.requests == 10 && stored.steps == 32 && strcmp(stored.model, "fixture") == 0);
    CHECK(mu_tui_setup_init(&s, 2, other) == NULL && s.options.model == NULL);
    CHECK(strcmp(s.options.provider, "other-service") == 0);
    CHECK(mu_tui_setup_init(&s, 5, relative) == NULL && strcmp(s.options.workspace, root) == 0);
    CHECK(!mu_task_options_parse(9, relative, &run));
    CHECK(mu_task_options_parse(13, one_shot, &run));
    CHECK(run.task.requests == 129 && run.task.steps == 129 && !run.task.scope.write && !run.task.scope.exec);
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
    CHECK(s.options.scope.write && s.options.scope.exec);
    CHECK(mu_tui_setup_command(&s, "/permissions write off", 1, &handled) != NULL && !s.options.scope.write);
    CHECK(mu_tui_setup_command(&s, "/permissions exec off", 1, &handled) != NULL && !s.options.scope.exec);
    CHECK(mu_tui_setup_command(&s, "/permissions write on", 0, &handled) != NULL && !s.options.scope.write);
    CHECK(mu_tui_setup_command(&s, "/permissions write on", 1, &handled) != NULL && s.options.scope.write);
    CHECK(mu_tui_setup_command(&s, "/permissions exec on", 1, &handled) != NULL && s.options.scope.exec);
    CHECK(!s.options.scope.search);
    CHECK(mu_tui_setup_command(&s, "/permissions search on", 0, &handled) && !s.options.scope.search);
    CHECK(mu_tui_setup_command(&s, "/permissions search on", 1, &handled) && s.options.scope.search);
    CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled) != NULL);
    CHECK(!s.options.scope.search);
    CHECK(mu_tui_setup_command(&s, "/permissions search on", 1, &handled) && !s.options.scope.search);
    CHECK(!s.options.allow_read && !s.options.scope.write && !s.options.scope.exec);
    CHECK(mu_tui_setup_ready(&s) != NULL);
    CHECK(mu_tui_setup_command(&s, "/permissions read", 1, &handled) != NULL && handled && s.options.allow_read);
    CHECK(mu_tui_setup_ready(&s) == NULL && !s.options.scope.write && !s.options.scope.exec);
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
        CHECK(mu_tui_setup_command(&s, "/permissions search on", 1, &handled) && s.options.scope.search);
        CHECK(mu_tui_setup_command(&s, "/settings save", 1, &handled));
        CHECK(!mu_tui_setup_init(&s, 0, NULL) && !s.options.scope.search);
        CHECK(mu_tui_setup_command(&s, "/permissions none", 1, &handled) && !s.options.scope.write && !s.options.scope.exec);
        CHECK(mu_tui_setup_command(&s, "/settings save", 1, &handled) != NULL);
        CHECK(mu_tui_setup_init(&s, 0, NULL) == NULL && s.options.allow_read && s.options.scope.write && s.options.scope.exec);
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
        CHECK(!s.options.allow_read && !s.options.scope.write && !s.options.scope.exec);
    }
#endif
    CHECK(unlink(path) == 0 && rmdir(directory) == 0 && chdir(old) == 0 && rmdir(root) == 0);
    puts("tui_setup: defaults, overlays, model ownership and per-process permissions passed");
    return 0;
}
