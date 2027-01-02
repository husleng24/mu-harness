#include "options.h"
#include "decimal.h"
#include "context/skills.h"
#include <limits.h>
#include <string.h>

static int bounded(const char *value, size_t minimum, size_t limit, size_t *out)
{
    size_t n;
    if (!mu_decimal(value, &n) || n < minimum || n > limit) return 0;
    *out = n; return 1;
}
static const char *const memory_names[] = {
    [MU_MEMORY_KEEP] = "keep", [MU_MEMORY_WINDOW] = "window", [MU_MEMORY_SUMMARY] = "summary",
    [MU_MEMORY_ADAPTIVE] = "adaptive", [MU_MEMORY_DECISION] = "decision",
    [MU_MEMORY_CHECKPOINT] = "checkpoint", [MU_MEMORY_CAPACITY] = "capacity",
    [MU_MEMORY_NATIVE] = "native"
};

const char *mu_task_memory_name(mu_memory_mode_t mode)
{
    size_t i = (size_t)mode;
    return i < sizeof(memory_names) / sizeof(*memory_names) && memory_names[i] ? memory_names[i] : "unknown";
}

static int select_memory(mu_memory_options_t *m, const char *name, int keep_set)
{
    mu_memory_options_t defaults = mu_run_options_defaults().memory;
    m->mode = defaults.mode;
    if (name) {
        size_t i;
        for (i = 0; i < sizeof(memory_names) / sizeof(*memory_names); ++i)
            if (memory_names[i] && !strcmp(name, memory_names[i])) break;
        if (i == sizeof(memory_names) / sizeof(*memory_names)) return 0;
        m->mode = (mu_memory_mode_t)i;
    }
    if (m->mode == MU_MEMORY_KEEP || m->mode == MU_MEMORY_NATIVE) return !keep_set && !m->trigger_groups;
    if (m->mode == MU_MEMORY_DECISION || m->mode == MU_MEMORY_CAPACITY) {
        /* Preserve two recent steps of a tool chain before the first rebuild.
         * An explicit zero remains invalid, even when --memory is omitted. */
        if (!keep_set) m->keep_groups = defaults.keep_groups;
    } else if (!keep_set) return 0;
    return mu_memory_options_valid(m);
}
/* Only a one-shot command has a Memory policy and explicit dispatch budget.
 * The workbench overlays its own bounded, possibly saved, session limits. */
static int parse(int argc, char **argv, mu_task_options_t *out, mu_run_options_t *run, mu_task_start_t *start)
{
    mu_task_options_t o = *out;
    mu_task_start_t local = {0};
    const char *memory = NULL;
    size_t timeout = 0, limit = run ? (size_t)-1 : 128u;
    int keep_set = 0;
    int i, model = 0, provider = 0, workspace = 0;
    int write = 0, exec = 0, search = 0, agents = 0;
    for (i = 0; i < argc; ++i) {
        if (strcmp(argv[i], "--allow-read") == 0) o.allow_read = 1;
        else if (strcmp(argv[i], "--allow-search") == 0 && !search) { o.scope.search = 1; search = 1; }
        else if (strcmp(argv[i], "--allow-write") == 0 && !write) { o.scope.write = 1; write = 1; }
        else if (strcmp(argv[i], "--allow-exec") == 0 && !exec) { o.scope.exec = 1; exec = 1; }
        else if (strcmp(argv[i], "--command-timeout-ms") == 0 && i + 1 < argc && timeout == 0) { if (!bounded(argv[++i], 1, 3600000, &timeout)) return 0; }
        else if (strcmp(argv[i], "--model") == 0 && i + 1 < argc && !model) { o.model = argv[++i]; model = 1; }
        else if ((strcmp(argv[i], "--workspace") == 0 || (!run && strcmp(argv[i], "-C") == 0)) && i + 1 < argc && !workspace) { o.workspace = argv[++i]; workspace = 1; }
        else if (strcmp(argv[i], "--provider") == 0 && i + 1 < argc && !provider) { o.provider = argv[++i]; provider = 1; }
        else if (strcmp(argv[i], "--reasoning-effort") == 0 && i + 1 < argc && o.effort == NULL) o.effort = argv[++i];
        else if (strcmp(argv[i], "--requests") == 0 && i + 1 < argc && (!run || !o.requests)) {
            if (!bounded(argv[++i], 1, limit, &o.requests)) return 0;
        } else if (strcmp(argv[i], "--steps") == 0 && i + 1 < argc) {
            if (!bounded(argv[++i], 1, limit, &o.steps)) return 0;
        } else if (strcmp(argv[i], "--max-tokens") == 0 && i + 1 < argc && !o.max_tokens) {
            if (!bounded(argv[++i], 1, 65536, &o.max_tokens)) return 0;
        } else if (run && strcmp(argv[i], "--memory") == 0 && i + 1 < argc && !memory) {
            memory = argv[++i];
        } else if (run && strcmp(argv[i], "--memory-trigger-groups") == 0 && i + 1 < argc && !run->memory.trigger_groups) {
            if (!bounded(argv[++i], 1, limit, &run->memory.trigger_groups)) return 0;
        } else if (run && strcmp(argv[i], "--memory-keep-groups") == 0 && i + 1 < argc && !keep_set) {
            if (!bounded(argv[++i], 0, limit, &run->memory.keep_groups)) return 0;
            keep_set = 1;
        }
#ifdef MU_WITH_STORE
#ifdef __linux__
        else if (run && !o.check_fd && !strcmp(argv[i], "--check-fd") && i + 1 < argc) {
            size_t fd;
            if (!bounded(argv[++i], 3, INT_MAX, &fd)) return 0;
            o.check_fd = (int)fd;
        }
#endif
        else if (!o.snapshots && !strcmp(argv[i], "--save-snapshots")) o.snapshots = o.capture = 1;
        else if (start && !local.preview && !local.picker && !strcmp(argv[i], "--resume")) {
            if (i + 1 < argc && argv[i + 1][0] != '-') {
                if (!bounded(argv[++i], 1, SIZE_MAX, &local.session)) return 0;
                local.preview = 1;
            } else local.picker = 1;
        } else if (start && !local.preview && !local.picker &&
                   (!strcmp(argv[i], "-c") || !strcmp(argv[i], "--continue"))) local.preview = 1;
        else if (run && strcmp(argv[i], "--recall") == 0 && argc - i > 3 && !run->recall) {
            run->recall = argv[++i]; run->key = argv[++i]; run->version = argv[++i];
            if (run->recall[0] != '/' || !*run->key || !*run->version) return 0;
        } else if (run && strcmp(argv[i], "--store") == 0 && i + 1 < argc && !run->directory) {
            run->directory = argv[++i];
            if (run->directory[0] != '/') return 0;
        } else if (run && strcmp(argv[i], "--handoff") == 0 && i + 1 < argc && !run->parent) {
            if (!bounded(argv[++i], 1, limit, &run->parent)) return 0;
        }
#endif
        else if (run && !o.candidate.output && !strcmp(argv[i], "--isolated-output") && i+1 < argc)
            o.candidate.output = argv[++i];
        else if (run && !o.candidate.destination && !strcmp(argv[i], "--deliver-new") && i+2 < argc) {
            o.candidate.destination = argv[++i]; o.candidate.reference = argv[++i];
        }
        else if (run && !o.plan && !strcmp(argv[i], "--plan")) o.plan = 1;
        else if (!o.scope.project_skills && !strcmp(argv[i], "--skills")) o.scope.project_skills = 1;
        else if (!o.scope.skills_dir && !strcmp(argv[i], "--skills-dir") && i + 1 < argc) {
            o.scope.skills_dir = argv[++i];
            if (o.scope.skills_dir[0] != '/' || !o.scope.skills_dir[1]) return 0;
        } else if (run && !o.skill && !strcmp(argv[i], "--skill") && i + 1 < argc) {
            o.skill = argv[++i];
            if (!*o.skill || strlen(o.skill) >= MU_SKILL_ID) return 0;
        }
        else if (!agents && !strcmp(argv[i], "--agents")) agents = 1;
        else if (!o.worktrees && !strcmp(argv[i], "--worktrees") && i+1 < argc) o.worktrees = argv[++i];
        else if (!o.include_path && !strcmp(argv[i], "--include") && i+1 < argc) o.include_path = argv[++i];
        else if (!strcmp(argv[i], "--parallel") && o.parallel < 2 && i+1 < argc) {
            if (strcmp(argv[++i], "2")) return 0;
            o.parallel = 2;
        }
        else if (!o.mcp_config && !strcmp(argv[i], "--mcp") && i+1 < argc) o.mcp_config = argv[++i];
        else if (!o.jobs && !strcmp(argv[i], "--jobs")) o.jobs = 1;
        else if (run && !run->activity && strcmp(argv[i], "--activity") == 0) run->activity = 1;
        else if (run && !run->check_feedback && !strcmp(argv[i], "--check-feedback")) run->check_feedback = 1;
        else if (run && !run->diff && strcmp(argv[i], "--diff") == 0) run->diff = o.capture = 1;
        else if (run && !run->track && strcmp(argv[i], "--track") == 0 && i + 1 < argc) {
            run->track = argv[++i]; o.capture = 1;
        } else if (run && !run->actual && strcmp(argv[i], "--check") == 0 && i + 2 < argc) {
            run->actual = argv[++i]; run->reference = argv[++i]; o.capture = 1;
            if (!strcmp(run->actual, run->reference)) return 0;
        }
        else if (strcmp(argv[i], "--") == 0 && argc - i == 2) { o.text = argv[++i]; break; }
        else return 0;
    }
    if (o.include_path && (!o.worktrees || !*o.include_path || *o.include_path == '/')) return 0;
    if (o.worktrees && (*o.worktrees != '/' || !o.worktrees[1] || !o.allow_read || !o.scope.write || !o.scope.exec)) return 0;
    if (!o.parallel && (agents || o.worktrees)) o.parallel = 1;
    if (provider && !model && strcmp(o.provider, out->provider) != 0) o.model = NULL;
    if (o.skill && !o.scope.skills_dir && !o.scope.project_skills) return 0;
    if ((o.scope.search && !o.allow_read) || ((o.jobs || o.mcp_config) && !o.scope.exec)) return 0;
    if ((o.workspace != NULL && *o.workspace == 0) || *o.provider == 0 ||
        (o.model != NULL && *o.model == 0) ||
        (o.text != NULL && (*o.text == 0 || strlen(o.text) > MU_CONTEXT_TASK_CAP))) return 0;
    if ((o.max_tokens != 0 && strcmp(o.provider, "codex") == 0) || (timeout != 0 && !o.scope.exec)) return 0;
    if (timeout != 0) o.command_timeout_ms = (uint64_t)timeout;
    if (run && !select_memory(&run->memory, memory, keep_set)) return 0;
    if (start) *start = local;
    *out = o; return 1;
}
int mu_task_options_start(int argc, char **argv, mu_task_options_t *out, mu_task_start_t *start)
{
    return parse(argc, argv, out, NULL, start);
}
int mu_task_options_overlay(int argc, char **argv, mu_task_options_t *out)
{
    return parse(argc, argv, out, NULL, NULL);
}
static int parse_run(int argc, char **argv, mu_run_options_t *out, int restricted, int draft)
{
    mu_run_options_t run = {0};
    run.task = mu_task_options_defaults();
    if (restricted) run.task.command_timeout_ms = 0;
    if (!parse(argc, argv, &run.task, &run, NULL) || !run.task.workspace || run.task.workspace[0] != '/' ||
        !run.task.allow_read || !run.task.model || (!draft && !run.task.text) || !run.task.requests ||
        (restricted && run.task.scope.exec && !run.task.command_timeout_ms)) return 0;
    if (run.memory.mode == MU_MEMORY_NATIVE &&
        (restricted || strcmp(run.task.provider, "deepseek") ||
         strcmp(run.task.model, "deepseek-flash"))) return 0;
    if ((restricted && (run.task.check_fd || run.memory.mode == MU_MEMORY_CAPACITY)) ||
        !mu_run_scope_compatible(&run)) return 0;
    if (run.task.plan) mu_task_restrict_plan(&run.task);
    if (restricted && !run.task.max_tokens) run.task.max_tokens = 4096;
    if (run.check_feedback && (!run.actual || !run.task.scope.write)) return 0;
    *out = run; return 1;
}

int mu_task_options_parse(int argc, char **argv, mu_run_options_t *out)
{
    return parse_run(argc, argv, out, 0, 0);
}

int mu_task_options_restricted(int argc, char **argv, mu_run_options_t *out, int draft)
{
    return parse_run(argc, argv, out, 1, draft);
}
