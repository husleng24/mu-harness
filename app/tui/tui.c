#define _POSIX_C_SOURCE 200809L
#include "tui.h"
#include "decimal.h"
#include "terminal.h"
#include "image.h"
#include "catalog.h"
#include "worker.h"
#include "demo.h"
#include "setup.h"
#include "picker.h"
#include "recall.h"
#include "presentation.h"
#include "queue.h"
#include "handoff.h"
#include "continue.h"
#include "jobs.h"
#include "tools/mcp.h"
#include "tools/changes.h"
#include "tools/skills.h"
#include "paths.h"
#include "shared/posix_output.h"
#include "view.h"
#ifdef MU_WITH_STORE
#include "sessions.h"
#endif
#ifdef MU_WITH_RUN
#include "provider.h"
#endif
#include <langinfo.h>
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/random.h>
#include <unistd.h>

/* A trailing space lets Tab continue directly into arguments. Enter on a
 * partial name fills just the command, keeping its inspection form usable. */
static const mu_tui_choice_t commands[] = {
    {"/help", "Commands and keyboard shortcuts"},
    {"/model", "Choose a provider, model and thinking level"},
    {"/thinking", "Adjust reasoning for the current model"},
    {"/permissions ", "Review workspace access"},
    {"/status", "Show current settings and limits"},
    {"/tools ", "Change tool output detail"},
    {"/activity", "Inspect changes and command exits"},
    {"/shell ", "Review local user commands by number"},
    {"/image ", "Attach a PNG from clipboard or workspace path"},
    {"/handoff ", "Preview one observation by TURN REQUEST"},
    {"/queue ", "List or manage pending follow-ups"},
    {"/steer ", "Offer one instruction to the current Run"},
    {"/login", "Sign in or view provider instructions"},
    {"/limits ", "Set session requests and steps per Run"},
    {"/settings ", "Save model, thinking and limits"},
#ifdef MU_WITH_STORE
    {"/sessions ", "Browse local history or enable saving"},
    {"/resume ", "Preview saved turns before continuing"},
#endif
    {"/diff", "Review changes since first write or /track"},
    {"/plan", "Propose, revise or start a read-only plan"},
    {"/skills", "List authorized skills and preview a method"},
    {"/agents", "Inspect the last child batch and task allowance"},
    {"/trees", "Inspect worktrees, preview apply ID PATH or remove ID"},
    {"/mcp", "Inspect, start or stop a configured local MCP service"},
    {"/jobs", "Inspect task jobs and incremental process logs"},
    {"/continue", "Preview a new instance of this in-memory task"},
    {"/review", "Reconcile a local unconfirmed effect"},
    {"/git", "Review a local Git status command for /diff"},
    {"/track ", "Pin a path as a local baseline"},
    {"/check ", "Compare ACTUAL to a pinned REFERENCE"},
    {"/checks", "Review checks and changed paths"},
    {"/clear", "Hide the transcript, keep history"},
    {"/new", "Start an empty session"},
    {"/quit", "Cancel work and exit"},
    {"/permissions read", "Allow reading and sending this workspace"},
    {"/permissions none", "Revoke access"},
    {"/permissions write on", "Ask before each file change"},
    {"/permissions write off", "Disable file changes"},
    {"/permissions exec on", "Ask before each command"},
    {"/permissions exec off", "Disable command execution"},
    {"/permissions search on", "List paths, scan files and send matches"},
    {"/permissions search off", "Disable discovery"},
    {"/tools compact", "Show summaries"},
    {"/tools full", "Expand stored output"},
    {"/tools raw", "Inspect original payloads"},
    {"/queue add ", "Queue TEXT after this Run"},
    {"/queue pause", "Stop automatic follow-ups"},
    {"/queue take", "Restore oldest to the editor"},
    {"/queue clear", "Discard pending follow-ups"},
    {"/steer add ", "Send TEXT after a complete action batch"},
    {"/steer take", "Restore an unused instruction to the editor"},
    {"/steer clear", "Discard an unused instruction"},
    {"/settings save", "Save model, thinking and limits"}
};

static const mu_tui_choice_t methods[] = {
    {"Device code", "SSH or remote session"},
    {"Browser", "Local browser link"}
};

typedef struct {
    mu_tui_setup_t setup;
    mu_conversation_t *session;
    mu_tui_choice_t matches[sizeof(commands) / sizeof(*commands)];
    mu_tui_menu_t menu;
    mu_tui_picker_t picker;
    mu_tui_page_t page;
    mu_tui_editor_t input, approval, paste;
    mu_tui_recall_t recall;
    mu_tui_image_t image;
    size_t images;
    int image_barrier;
    mu_tui_queue_t queue;
    char instruction[MU_CONTEXT_TASK_CAP + 1u];
    size_t instruction_run;
    mu_tui_handoff_t handoff;
#ifdef MU_WITH_STORE
    mu_tui_sessions_t sessions;
    mu_history_ref_t accepted_ref;
#endif
    mu_tui_paths_t paths;
    mu_tui_shell_t shell;
    mu_tui_channel_t channel;
    mu_changes_t *changes;
    mu_jobs_t *jobs;
    mu_mcp_t *mcp;
    mu_receipt_t receipt;
    mu_plan_t plan;
    mu_tui_continue_t continuation;
    int review;
    size_t transfers;
    char inspection[MU_CONTEXT_ATTACHMENT_CAP + 2048u];
    int queue_panel, activity;
    mu_tui_tool_view_t tools;
    mu_tui_snapshot_t view;
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
} ui_t;

/* After the worker joins, the model may still borrow its provider until the
 * conversation closes. A failed close retains both owners until exit. */
static int close_session(ui_t *ui)
{
    if (mu_conversation_close(ui->session) != 0) return 1;
    ui->session = NULL;
    if (mu_agents_close(ui->setup.options.scope.delegate)) return 1;
    ui->setup.options.scope.delegate = NULL;
    ui->images = 0;
#ifdef MU_WITH_RUN
    mu_provider_close(ui->channel.provider);
    ui->channel = (mu_tui_channel_t){0};
#endif
    return 0;
}

/* Idle collection is separate from a model instance. Keep logs across a
 * volatile continuation, but retire all handles before replacing the task. */
static const char *sync_jobs(ui_t *ui, int force)
{
    size_t previous = ui->receipt.live;
    if (mu_mcp_record(ui->mcp, &ui->receipt) || mu_jobs_record(ui->jobs, &ui->receipt))
        return "Cannot collect process status";
#ifdef MU_WITH_STORE
    if ((force || ui->receipt.live != previous) && mu_conversation_recording(ui->session) && ui->sessions.saved) {
        const char *error = mu_history_save(ui->sessions.store);
        return error ? error : mu_tui_sessions_status(&ui->sessions, 1);
    }
#else
    (void)previous; (void)force;
#endif
    return NULL;
}
static int close_task(ui_t *ui)
{
    if (mu_trees_close(ui->shell.tree.owner)) return 1;
    ui->shell.tree.owner = NULL;
    if (mu_mcp_stop(ui->mcp) || mu_jobs_stop_all(ui->jobs)) return 1;
    if ((ui->jobs || ui->mcp) && sync_jobs(ui, 0)) return 1;
    if (close_session(ui) || mu_mcp_close(ui->mcp)) return 1;
    ui->mcp = ui->setup.options.scope.mcp = NULL;
    if (mu_jobs_close(ui->jobs)) return 1;
    ui->jobs = ui->setup.options.scope.jobs = NULL;
    return 0;
}

static void reset_report(ui_t *ui)
{
    mu_changes_close(ui->changes);
    mu_plan_clear(&ui->plan);
#ifdef MU_WITH_STORE
    ui->accepted_ref = (mu_history_ref_t){0};
#endif
    mu_tui_continue_clear(&ui->continuation);
    ui->review = 0;
    ui->receipt = (mu_receipt_t){0};
    ui->changes = ui->setup.options.scope.changes = NULL;
    ui->inspection[0] = 0;
}
static const char *bind_report(ui_t *ui)
{
    if (!ui->setup.options.allow_read) return "Workspace read consent required";
    if (ui->setup.options.mcp_config && ui->setup.options.scope.exec && !ui->mcp) {
        const char *error;
        ui->mcp = mu_mcp_open(ui->setup.workspace, &ui->setup.identity, ui->setup.options.mcp_config,
                              ui->setup.options.command_timeout_ms, &error);
        if (!ui->mcp) return error;
    }
    ui->setup.options.scope.mcp = ui->setup.options.scope.exec ? ui->mcp : NULL;
    if (ui->setup.options.jobs && ui->setup.options.scope.exec && !ui->jobs) {
        ui->jobs = mu_jobs_open(ui->setup.workspace, &ui->setup.identity, ui->setup.options.command_timeout_ms);
        if (!ui->jobs) return "Cannot initialize job service";
    }
    ui->setup.options.scope.jobs = ui->setup.options.scope.exec ? ui->jobs : NULL;
    if (!ui->changes) ui->changes = mu_changes_open(ui->setup.workspace, &ui->setup.identity);
    ui->setup.options.scope.changes = ui->changes;
    ui->setup.options.receipt = &ui->receipt;
    mu_changes_bind(ui->changes, &ui->receipt, ui->setup.options.snapshots);
    return ui->changes ? NULL : "Cannot allocate task report";
}
#ifdef MU_WITH_RUN
static size_t attempts_used(void *meter)
{
    const mu_tui_channel_t *channel = meter;
    return channel->report(channel->provider).attempts;
}
#endif
static const char *inspect_task(ui_t *ui, mu_report_status_t *status)
{
    const char *error = bind_report(ui), *path = NULL;
    char *cmd = ui->encoded;
    int detail = !strncmp(cmd, "/diff", 5);
    if (error) return error;
    if (!strncmp(cmd, "/track ", 7)) {
        status->updated = 1;
        error = mu_changes_track(ui->changes, cmd + 7);
        if (error) return error;
    } else if (!strncmp(cmd, "/check ", 7)) {
        char *space = strchr(cmd + 7, ' ');
        if (ui->receipt.live) return "Stop active jobs before checking exact snapshots";
        status->updated = 1;
        if (!space || space == cmd + 7 || !space[1]) return "Use /check ACTUAL REFERENCE";
        *space = 0;
        if (mu_changes_check(ui->changes, cmd + 7, space + 1) == MU_CHECK_UNKNOWN)
            error = "Cannot verify these snapshots. Check paths, size and pinned reference";
    } else if (detail && cmd[5]) path = cmd + 6;
    {
        const char *problem = mu_changes_report(ui->changes, path, detail, ui->inspection, sizeof(ui->inspection), status);
        if (problem) { ui->inspection[0] = 0; return problem; }
    }
    return error;
}

static const char *review_local(ui_t *ui)
{
    char command[96];
    mu_receipt_t *r = &ui->receipt;
    int preview = ui->review;
    ui->review = 0;
    if (!r->local_request) return "No local pending effect. Check saved history separately";
    (void)snprintf(command, sizeof(command), "/review confirm %zu %zu", r->local_run, r->local_request);
    if (!strcmp(ui->encoded, "/review")) {
        (void)snprintf(ui->inspection, sizeof(ui->inspection),
            "Unconfirmed effect   Run %zu   request %zu\nCheck /activity and the workspace first.\n"
            "Confirm only after accounting for effects. This does not replay or mark the request successful.\n%s\n",
            r->local_run, r->local_request, command);
        ui->review = 1;
        return NULL;
    }
    if (!preview || strcmp(ui->encoded, command)) return "Inspect /review before confirming this request";
    if (!r->local_run) {
        size_t request = r->local_request;
        const char *error;
        r->local_request = 0;
        error = sync_jobs(ui,1);
        if (error) { r->local_request = request; return error; }
    } else {
        r->local_run = r->local_request = 0;
        r->uncertain = 0;
    }
    return "Reconciliation recorded. Future actions still need approval";
}
static const char *show_plan(ui_t *ui)
{
    return mu_plan_show(&ui->plan, ui->setup.options.scope, ui->receipt.budget,
                        ui->inspection, sizeof(ui->inspection));
}
static const char *plan_command(ui_t *ui, const char *args, mu_turn_input_t *input, int *starting)
{
    mu_plan_t *p = &ui->plan;
    if (!*args) return show_plan(ui);
    if (p->executing) return "Plan already started. Use /new for another plan";
    if (ui->shell.pending || ui->receipt.live) return "Clear the shell report and stop jobs before planning";
    if (!strcmp(args, "accept")) {
        const char *error;
#ifdef MU_WITH_STORE
        if (mu_conversation_recording(ui->session)) {
            mu_history_ref_t current = mu_history_position(ui->sessions.store).ref;
            error = mu_history_check(ui->sessions.store, current);
            if (error) return error;
            ui->accepted_ref = current;
        }
#endif
        error = mu_plan_accept(p);
        return error ? error : show_plan(ui);
    }
    if (!strncmp(args, "add ", 4)) {
        size_t extra;
        mu_budget_t budget = ui->receipt.budget;
        if (!p->accepted || !budget.granted || !mu_decimal(args+4, &extra) || extra > 128 || !mu_budget_add(&budget, extra))
            return "Use /plan add N (1..128) after accepting a metered plan";
        p->extra = extra;
        return show_plan(ui);
    }
    if (!strcmp(args, "start")) {
        if (!p->accepted) return "Inspect /plan and use /plan accept first";
        if (ui->receipt.budget.granted && !mu_budget_left(ui->receipt.budget) && !p->extra)
            return "No requests left. Stage an explicit allowance with /plan add N";
#ifdef MU_WITH_STORE
        if (ui->accepted_ref.session) {
            const char *error = mu_history_check(ui->sessions.store, ui->accepted_ref);
            if (error) return error;
        }
#endif
        *starting = 1;
        input->text = p->goal;
        return NULL;
    }
    if (!strncmp(args, "revise ", 7) || !strcmp(args, "revise")) {
        if (!p->revision || !args[6] || !mu_tui_plain_task(args + 7)) return "Use /plan revise TEXT after a proposal";
        input->text = args + 7;
        return NULL;
    }
    if (p->revision) return "Use /plan revise TEXT or /plan discard";
    if (ui->session || ui->handoff.json) return "Use /new to open an empty task before planning";
    if (!mu_tui_plain_task(args)) return "Use /plan GOAL with a plain task";
    input->text = args;
    return NULL;
}
static const char *skill_command(ui_t *ui, char *args, mu_turn_input_t *input)
{
    mu_local_scope_t *scope = &ui->setup.options.scope;
    mu_cancel_t cancel = {0};
    mu_skills_t *skills;
    const char *error;
    char *task = NULL;
    if (!ui->setup.options.allow_read) return "Workspace read/send consent required";
    int enable = !strcmp(args, "enable") && !scope->project_skills;
    mu_local_scope_t preview = *scope;
    if (!strcmp(args, "off")) {
        if (ui->session) return "Use /new before changing skill directories";
        scope->project_skills = 0; scope->skills_dir = NULL;
        return "Skills disabled for this process";
    }
    if (!strcmp(args, "enable")) {
        if (ui->session) return "Enable project skills before starting the task";
        preview.project_skills = 1;
        args += 6;
    } else if (!strncmp(args, "use ", 4)) {
        if (ui->shell.pending) return "Clear the pending shell report before selecting a skill";
        args += 4;
        task = strchr(args, ' ');
        if (!task || task == args || !task[1]) return "Use /skills use ID TASK";
        *task++ = 0;
    }
    if (!preview.project_skills && !preview.skills_dir)
        return "Use /skills enable for .agents/skills or --skills-dir /absolute/path for personal skills";
    error = mu_skills_open(ui->setup.workspace, &ui->setup.identity, preview, &cancel, &skills);
    if (error) return error;
    error = mu_skills_show(skills, args, &cancel, ui->inspection, sizeof(ui->inspection));
    mu_skills_close(skills);
    if (!error && enable) scope->project_skills = 1;
    if (!error && task) {
        input->text = task;
        input->skill = args;
    }
    if (error || task) ui->inspection[0] = 0;
    return error;
}
static const char *demo_agent(const mu_task_options_t *options, mu_agent_model_t *model)
{
    (void)options;
    model->adapter = mu_tui_demo_model();
    return NULL;
}
static const char *agent_command(ui_t *ui, const char *args)
{
    mu_task_options_t *options = &ui->setup.options;
    const char *report = mu_agents_report(options->scope.delegate);
    mu_budget_t budget = ui->receipt.budget;
    int n;
    if (*args) {
        if (ui->session) return "Configure delegation before starting a task";
        if (!strcmp(args,"enable")) options->parallel = 1;
        else if (!strcmp(args,"parallel 2")) options->parallel = 2;
        else if (!strcmp(args,"off")) options->parallel = 0;
        else return "Use /agents [enable|parallel 2|off]";
    }
    n = snprintf(ui->inspection,sizeof(ui->inspection),
        "Child tasks   slots=%d   task granted=%zu   charged=%zu   reserved=%zu   remaining=%zu   HTTP=%zu\n"
        "Grants include child requests. Child completion never verifies the parent workspace.\n%s\n",
        options->parallel,budget.granted,budget.charged,budget.held,mu_budget_left(budget),budget.http,
        report ? report : "No child report. Configure /agents enable or /agents parallel 2 before a task.");
    return n < 0 || (size_t)n >= sizeof(ui->inspection) ? "Child report exceeds capacity" : NULL;
}

static const char *service_command(ui_t *ui, const char *args)
{
    const char *error;
    if (!ui->setup.options.mcp_config) return "Use --mcp JSON to configure a local service";
    if (!ui->mcp && (error = bind_report(ui)) != NULL) return error;
    if (!ui->mcp) return "Use /permissions exec on first";
    if (!strcmp(args, "start")) {
        if (!ui->setup.options.scope.exec || !mu_tui_workspace_current(&ui->setup))
            return "MCP launch disabled or workspace changed";
        if (ui->receipt.local_request) return "Inspect /review before starting MCP";
        if (ui->receipt.service_live) return "Use /mcp stop before starting another service";
        if (ui->session && !mu_conversation_ready(ui->session)) return "Session stopped. Check task status first";
#ifdef MU_WITH_STORE
        if (ui->sessions.enabled && !mu_conversation_recording(ui->session))
            return "Start a saved task before launching MCP";
#endif
        ui->shell.reviewing = ui->shell.service = 1; ui->shell.visible = 1;
        return NULL;
    }
    if (!strcmp(args, "stop")) {
        if (mu_mcp_stop(ui->mcp)) return "Cannot confirm MCP cleanup";
        if ((error = sync_jobs(ui, 1)) != NULL) return error;
    } else if (*args) return "Use /mcp [start|stop]";
    return mu_mcp_show(ui->mcp, 1, ui->inspection, sizeof(ui->inspection));
}

static const char *job_command(ui_t *ui, char *args)
{
    const char *error;
    int typing = !strncmp(args, "input ", 6) || !strncmp(args, "eof ", 4);
    int launch = !strncmp(args, "start ", 6) || !strncmp(args, "pty ", 4);
    if (!strcmp(args, "enable")) {
        if (ui->session) return "Enable jobs before starting a task";
        if (!ui->setup.options.scope.exec) return "Use /permissions exec on first";
        ui->setup.options.jobs = 1;
        args += 6;
    }
    if (typing || launch) {
        if (!ui->setup.options.scope.exec || !mu_tui_workspace_current(&ui->setup))
            return "Job execution disabled or workspace changed";
        if (ui->receipt.local_request) return "Inspect /review before another job effect";
        if (ui->session && !mu_conversation_ready(ui->session)) return "Session stopped. Check task status first";
    }
    if (!ui->jobs || typing || launch) {
        error = bind_report(ui);
        if (error) return error;
    }
#ifdef MU_WITH_STORE
    if (launch && ui->sessions.enabled && !mu_conversation_recording(ui->session))
        return "Start a saved task before launching a job";
    if (typing && (error = mu_tui_sessions_shell(&ui->sessions, 1)) != NULL) return error;
#endif
    error = mu_tui_jobs(&ui->shell, &ui->setup, args, ui->inspection, sizeof(ui->inspection));
#ifdef MU_WITH_STORE
    if (typing) {
        const char *closed = mu_tui_sessions_shell_done(&ui->sessions);
        if (closed) return closed;
    }
#endif
    if (typing && !error) mu_changes_untracked(ui->changes);
    if (!error && !ui->shell.reviewing) error = sync_jobs(ui, typing || !strcmp(args, "stop") || !strcmp(args, "forget"));
    return error;
}

static void notice(const char *text)
{
    /* stderr may share a stopped TTY with stdout. A failed frame and mode
     * restoration already cost up to 750 ms. Keep total blocked output
     * within a second, leaving time for process cleanup on exit. */
    uint64_t now = mu_posix_now_ms(), budget = 250;
    if (now <= UINT64_MAX - budget) (void)mu_posix_notice(stderr, text, now + budget, NULL);
}
static void suggest(ui_t *ui, int tab)
{
    const mu_tui_editor_t *e = &ui->input;
    size_t i;
    int subcommand;
    ui->menu = (mu_tui_menu_t){.items = ui->matches};
    if (e->cursor != e->length || e->text[0] != L'/' || !mu_tui_editor_utf8(e, ui->encoded)) return;
    subcommand = strchr(ui->encoded, ' ') != NULL;
    for (i = 0; i < sizeof(commands) / sizeof(*commands); ++i) {
        const char *name = commands[i].text, *space = strchr(name, ' ');
        size_t length = strlen(name);
        if (subcommand != (space != NULL && space[1] != 0) || strncmp(name, ui->encoded, e->bytes) != 0) continue;
        /* Once a complete name is typed, Enter belongs to the ordinary
         * command handler, including its missing-argument diagnostics. */
        if (name[length - 1] == ' ') --length;
        if (!tab && e->bytes >= length) continue;
        ui->matches[ui->menu.count++] = commands[i];
    }
}
static const char *complete(ui_t *ui, int tab, const volatile sig_atomic_t *cancel)
{
    const char *text;
    if (ui->input.cursor != ui->input.length) return "Tab completion requires the cursor at the end";
    if (ui->input.text[0] != L'/') return mu_tui_complete_path(&ui->paths, &ui->menu, &ui->input, &ui->setup, cancel);
    if (!ui->menu.count) suggest(ui, tab);
    if (!ui->menu.count) return "No matching command; nothing submitted";
    text = ui->menu.items[ui->menu.selected].text;
    if (!mu_tui_editor_set(&ui->input, text)) return "Cannot insert command completion";
    if (!tab && text[strlen(text) - 1] == ' ') mu_tui_editor_delete(&ui->input, 1);
    suggest(ui, 0);
    return ui->menu.count ? NULL : "Command completed; Enter submits separately";
}
/* A provider can finish normally after reporting a denial. Only a *new*
 * denial stops existing follow-ups; retained history must not block future
 * explicit input. This cursor is independent of the /clear display offset. */
static int new_denial(mu_context_t committed, size_t previous_count)
{
    size_t i;
    for (i = previous_count; i < committed.count; ++i) {
        const mu_record_t *r = &committed.records[i];
        if (r->kind == MU_RECORD_OBSERVATION && r->data.observation.status == MU_ACTION_DENIED) return 1;
    }
    return 0;
}
static int draft_active(const ui_t *ui)
{
    return ui->image.data || ui->input.length != 0 || mu_tui_recall_browsing(&ui->recall);
}
static const char queue_paused[] = "Follow-ups paused; /queue lists pending tasks. No automatic retry";
static const char queue_reset[] = "Use /new before /queue take; queued input retained";
/* A rejection must leave the command itself in the editor. In particular, an
 * invalid add must not turn an occupied editor into an idle dispatch boundary. */
static const char *queue_command(ui_t *ui, const char *blocked, int reset_required)
{
    const char *command = ui->encoded;
    const char *message;
    if (strncmp(command, "/queue add ", 11) == 0) {
        if (blocked) return blocked;
        message = mu_tui_queue_add(&ui->queue, command + 11);
        if (message != NULL) return message;
        message = "Follow-up queued, not submitted; /queue lists pending tasks";
    } else if (strcmp(command, "/queue take") == 0) {
        if (reset_required && mu_tui_queue_count(&ui->queue)) return queue_reset;
        if (!mu_tui_queue_take(&ui->queue, &ui->input)) return "Follow-up queue empty; input retained";
        mu_tui_queue_pause(&ui->queue);
        mu_tui_recall_end(&ui->recall);
        return "Queued input restored; remaining tasks paused. Enter submits separately";
    } else if (strcmp(command, "/queue pause") == 0) {
        mu_tui_queue_pause(&ui->queue);
        message = queue_paused;
    } else if (strcmp(command, "/queue clear") == 0) {
        mu_tui_queue_clear(&ui->queue);
        message = "Pending follow-ups cleared; current Run unchanged";
    } else if (strcmp(command, "/queue") == 0) {
        message = "/queue add TEXT | pause | take | clear; queued text is not model history";
    } else return "Usage: /queue add TEXT | pause | take | clear; input retained";
    ui->input = (mu_tui_editor_t){0};
    mu_tui_recall_end(&ui->recall);
    return message;
}
static int pending_instruction(const ui_t *ui)
{
    return ui->instruction_run && ui->instruction_run == ui->view.run_id && !ui->view.done;
}
static const char *steer_command(ui_t *ui, mu_tui_worker_t *worker, int reset_required)
{
    const char *command = ui->encoded, *message = NULL;
    if (!strncmp(command, "/steer add ", 11)) {
        const char *text = command + 11;
        size_t size;
        if (!worker || ui->view.done) return "Requires a running task; input retained";
        if (ui->instruction_run && !pending_instruction(ui)) return "Recover the last instruction with /steer take or clear";
        if (!(size = mu_tui_plain_task(text))) return "Plain text required; input retained";
        if (!mu_tui_workspace_current(&ui->setup)) return "Workspace changed or inaccessible; input retained";
        message = mu_tui_worker_steer(worker, ui->view.run_id, text);
        if (message) return message;
        /* A worker owns only its offer. Keep the exact draft here through
         * cancellation, /new and later Runs until publication or recovery. */
        ui->instruction_run = ui->view.run_id;
        memcpy(ui->instruction, text, size + 1);
    } else if (!strcmp(command, "/steer take") || !strcmp(command, "/steer clear")) {
        int take = !strcmp(command, "/steer take");
        if (!ui->instruction_run) return "No unsent instruction; input retained";
        if (pending_instruction(ui) || (take && worker && !ui->view.done)) return "Wait for this Run to finish; input retained";
        if (take) {
            if (reset_required) return "Use /new before /steer take; instruction retained";
            if (!mu_tui_editor_set(&ui->input, ui->instruction)) return "Cannot restore instruction; input retained";
            mu_tui_recall_end(&ui->recall);
        }
        ui->instruction_run = 0;
        if (take) return "Instruction restored to draft; review before submitting";
        message = "Unsent instruction cleared";
    } else if (!strcmp(command, "/steer")) message = "/steer add TEXT | take | clear";
    else return "Usage: /steer add TEXT | take | clear; input retained";
    ui->input = (mu_tui_editor_t){0};
    mu_tui_recall_end(&ui->recall);
    return message;
}
static const char *attach_image(ui_t *ui, mu_terminal_t *terminal, const char *path,
    const volatile sig_atomic_t *cancel)
{
    const mu_task_options_t *o = &ui->setup.options;
    const char *error = mu_tui_setup_ready(&ui->setup);
    /* Guard failed attempts too. An Enter already in the input stream
     * cannot consent to sending the original draft without its picture. */
    ui->image_barrier = 1;
    if (error) return error;
    if (ui->image.data) return "One PNG per task. Esc removes it";
    if (ui->images >= MU_IMAGE_COUNT) return "Four PNGs in this session. Use /new before attaching another";
    if (ui->shell.pending || ui->shell.worker || ui->handoff.json || mu_tui_recall_browsing(&ui->recall) ||
        mu_tui_queue_armed(&ui->queue)) return "PNG needs a manual draft without recall, queue, shell report or handoff";
    if (!ui->setup.demo && !mu_catalog_images(o->provider, o->model))
        return "PNG input not confirmed for this model. Nothing attached";
    if (path && strpbrk(path, "\r\n\t")) return "Use /image with a single workspace path";
    ui->menu.count = 0;
    return mu_tui_image_load(&ui->image, &ui->setup, path, terminal, cancel);
}

int mu_tui_command(int argc, char **argv, const volatile sig_atomic_t *cancel, mu_tui_login_fn login,
                   mu_tui_updates_t *updates)
{
    int checking = 0;
    const mu_task_options_t *options;
    mu_tui_worker_t *worker = NULL;
    mu_terminal_t *terminal = NULL;
    mu_terminal_result_t drawn = MU_TERMINAL_OK;
    ui_t *ui = NULL;
    static const char accepted[] = "Approval accepted for this request only";
    static const char no_requests[] = "Request limit reached. Use /continue or /resume. Draft and queue retained";
    const char *error = NULL, *message = NULL;
    char challenge[80], nonce[17] = {0};
    size_t run_id = 0, approval_id = 0, from = 0, pending_from = 0, scroll = 0, page = 1;
    size_t previous_count = 0, previous_pending = 0, attempts = 0;
    size_t previous_preview = 0, previous_interrupted = 0;
    int previous_done = 0, previous_waiting = 0, previous_cancel = 0;
    int retained = 0;
    uint64_t sample_at = 0;
    int result = 0, follow = 0, help = 0, dirty = 1, small = 0, pasting = 0, bad_paste = 0, exit_requested = 0;
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO)) {
        notice("TUI requires stdin/stdout on the same foreground TTY; use mu run explicitly for noninteractive work. No input was sent.\n");
        return 1;
    }
    if (setlocale(LC_ALL, "") == NULL || (strcasecmp(nl_langinfo(CODESET), "UTF-8") != 0 && strcasecmp(nl_langinfo(CODESET), "UTF8") != 0)) {
        notice("TUI requires a UTF-8 locale.\n"); return 2;
    }
    if (*cancel) return 130;
    ui = calloc(1, sizeof(*ui));
    if (ui == NULL) { error = "Cannot allocate bounded UI storage"; goto failed; }
    error = mu_tui_setup_init(&ui->setup, argc, argv);
    if (error != NULL) goto failed;
#ifdef MU_WITH_STORE
    message = mu_tui_sessions_init(&ui->sessions, &ui->setup);
#endif
    options = &ui->setup.options;
    if (options->text != NULL && !mu_tui_editor_set(&ui->input, options->text)) { error = "Initial draft is not supported UTF-8 text"; goto failed; }
    suggest(ui, 0);
    terminal = mu_terminal_open(cancel, &error);
    if (terminal == NULL) {
        if (error == NULL) { result = 130; goto done; }
        goto failed;
    }
    checking = !ui->setup.demo && updates->poll != NULL;
    while (!exit_requested) {
        mu_turn_input_t input = {0};
#ifdef MU_WITH_STORE
        const mu_history_ref_t *selected = NULL;
#endif
        mu_tui_input_t key;
        mu_tui_editor_t *editor;
        int fresh = 0, queued = 0, exhausted = 0, reviewing, reset_required, opening;
        int continuing = 0, drafting = 0, starting = 0;
        size_t review_id;
        const char *queue_blocked = NULL;
        if (*cancel) { result = 130; break; }
        /* A finished mirror stays valid until close. Each new worker
         * publishes its first snapshot at submission, even if already done. */
        if (worker != NULL && !ui->view.done) mu_tui_worker_snapshot(worker, &ui->view);
#ifdef MU_WITH_STORE
        if (!previous_done && ui->view.done)
            mu_tui_sessions_status(&ui->sessions, mu_conversation_recording(ui->session));
        if (mu_tui_sessions_expire(&ui->sessions)) {
            dirty = 1; message = "Session expired. Refresh /sessions";
        }
#endif
        if (!previous_done && ui->view.done && ui->receipt.planning) {
            const mu_host_result_t *r = &ui->view.result;
            if (!ui->view.fault && !ui->view.cancelled && r->has_finish && r->finish == MU_COMPLETED) {
                message = mu_plan_capture(&ui->plan, &ui->view.committed);
                if (!message) message = show_plan(ui);
                follow = 0; scroll = 0;
            } else message = "Plan did not complete. Review the outcome before continuing";
        }
        if (ui->view.steered_request && ui->instruction_run == ui->view.run_id) ui->instruction_run = 0;
        if (ui->shell.worker) {
            int ready = mu_tui_shell_poll(&ui->shell);
            if (ready < 0) { error = "Shell cleanup incomplete; effects may remain"; goto failed; }
            if (ready == 1) {
                const mu_tui_shell_item_t *item = &ui->shell.items[ui->shell.count - 1];
                mu_changes_untracked(ui->changes);
                dirty = 1; follow = 0; scroll = 0; message = NULL;
                if (ui->changes && !strcmp(item->line, MU_CHANGES_GIT)) {
                    message = mu_changes_git(ui->changes, item->cancelled || item->error ? NULL : item->report);
                    if (!message) message = "Git observation recorded locally. See /diff";
                }
            }
#ifdef MU_WITH_STORE
            if (ready && ready != 3 && (error = mu_tui_sessions_shell_done(&ui->sessions)) != NULL) goto failed;
#endif
            if (ready == 2) {
                const char *problem = sync_jobs(ui, 1);
                if (!problem) problem = mu_mcp_show(ui->mcp, 0, ui->inspection, sizeof(ui->inspection));
                message = problem ? problem : ui->shell.local_error;
                dirty = 1; follow = 0; scroll = 0;
            }
            if (ready == 3 || ready == 4) {
                if (ready == 4) {
                    if (!ui->shell.tree.uncertain) ui->receipt.local_request = 0;
                    else ui->receipt.uncertain = 1;
                    if ((error = sync_jobs(ui,1)) != NULL) goto failed;
                }
                if (!ui->shell.reviewing) strcpy(ui->inspection,ui->shell.tree.text);
                message = ui->shell.local_error;
                dirty = 1; follow = 0; scroll = 0; approval_id = 0;
            }
        }
        /* A process can finish between turns. The receipt is exclusively
         * the worker's until its final snapshot has been published. */
        if ((ui->jobs || ui->mcp) && (!worker || ui->view.done) && !ui->shell.worker && ui->receipt.live) {
            uint64_t now = mu_posix_now_ms();
            if (now >= sample_at) {
                const char *problem = sync_jobs(ui, 0);
                if (problem) { message = problem; dirty = 1; }
                sample_at = now < UINT64_MAX - 200 ? now + 200 : UINT64_MAX;
            }
        }
        reviewing = ui->view.waiting || ui->shell.reviewing;
        review_id = ui->shell.reviewing ? ui->shell.visible : ui->view.ticket;
#ifdef MU_WITH_RUN
        /* The worker publishes done under its mutex after all synchronous
         * transport and cleanup calls. Keep its mirror alive for diagnostics.
         * Sample again only after a new Run, never during a request. */
        if (ui->channel.provider != NULL && ui->view.done && !previous_done)
            attempts = ui->channel.report(ui->channel.provider).attempts;
#endif
        if (ui->view.done)
            exhausted = ui->receipt.budget.granted && !mu_budget_left(ui->receipt.budget);
        /* /new clears the editor. Never consume the only saved copy of
         * either kind of draft when a reset is required before submission. */
        reset_required = ui->view.done && (!ui->view.continuable || exhausted);
        /* A failed follow-up launch can leave a completed view without a worker. */
        if (ui->view.cancelled || ui->view.fault || (ui->view.done ? !ui->view.continuable : worker == NULL))
            queue_blocked = "Queue requires an active/continuable session; input retained";
        else if (exhausted) queue_blocked = no_requests;
        if (ui->receipt.planning) queue_blocked = "Queue paused in read-only plan mode";
        if (ui->shell.pending || ui->shell.worker || ui->shell.reviewing)
            queue_blocked = "Shell active or report pending; queued tasks never attach shell output";
        if (ui->view.done && message == accepted) message = NULL;
        if (mu_tui_queue_armed(&ui->queue) && (queue_blocked || new_denial(ui->view.committed, previous_count))) {
            mu_tui_queue_pause(&ui->queue); dirty = 1;
            message = queue_paused;
        }
        /* A denial can pause the queue one frame before the final decision. */
        if (message == queue_paused && reset_required && mu_tui_queue_count(&ui->queue))
            message = exhausted ? no_requests : queue_reset;
        if (reviewing && approval_id != review_id) {
            ui->approval = (mu_tui_editor_t){0}; follow = 1; dirty = 1; message = NULL;
            if (pasting) bad_paste = 1;
            else {
                static const char hex[] = "0123456789abcdef";
                unsigned char random[8];
                size_t n;
                /* Flushing a partially arriving paste may lose its start marker.
                 * A fresh nonce prevents its remaining text from approving the
                 * predictable next run/request ID after that input boundary. */
#ifdef __APPLE__
                if (getentropy(random, sizeof(random)) != 0) {
#else
                if (getrandom(random, sizeof(random), GRND_NONBLOCK) != (ssize_t)sizeof(random)) {
#endif
                    error = "Cannot create fresh authorization challenge"; goto failed;
                }
                for (n = 0; n < sizeof(random); ++n) { nonce[n * 2] = hex[random[n] >> 4]; nonce[n * 2 + 1] = hex[random[n] & 15]; }
                approval_id = review_id; fresh = 1;
            }
        }
        if (ui->view.committed.count != previous_count || ui->view.pending.count != previous_pending ||
            ui->view.preview_size != previous_preview || ui->view.interrupted != previous_interrupted ||
            ui->view.done != previous_done || ui->view.waiting != previous_waiting || ui->view.cancelled != previous_cancel) dirty = 1;
        previous_count = ui->view.committed.count; previous_pending = ui->view.pending.count;
        previous_preview = ui->view.preview_size; previous_interrupted = ui->view.interrupted;
        previous_done = ui->view.done; previous_waiting = ui->view.waiting; previous_cancel = ui->view.cancelled;
        editor = reviewing ? &ui->approval : &ui->input;
        if (dirty) {
            mu_tui_view_t view = {
                .setup = &ui->setup, .snapshot = &ui->view, .queue = &ui->queue, .shell = &ui->shell,
                .instruction = ui->instruction_run ? ui->instruction : NULL, .pending_instruction = pending_instruction(ui),
                .tools = ui->tools, .from = from, .pending_from = pending_from, .run = run_id,
                .attempts = attempts, .exhausted = exhausted,
                .limit = ui->session ? mu_conversation_options(ui->session)->requests : options->requests,
                .active = worker != NULL, .help = help, .queue_panel = ui->queue_panel, .activity = ui->activity,
                .inspection = ui->inspection[0] ? ui->inspection : NULL,
                .handoff = ui->handoff.preview ? ui->handoff.json : NULL,
#ifdef MU_WITH_STORE
                .sessions = ui->sessions.used ? ui->sessions.panel : NULL,
                .picking_session = ui->sessions.count != 0,
                .previewing_session = ui->sessions.preview && ui->sessions.enabled,
                .saving = ui->sessions.status,
                .saved = ui->sessions.saved,
#endif
                .draft = draft_active(ui), .message = message, .image = ui->image.status, .loading_image = ui->image.deadline != 0,
                .menu = pasting && !mu_tui_modal(ui->menu.kind) ? (mu_tui_menu_t){0} : ui->menu
            };
            if (!reviewing && !ui->setup.demo && !pasting && !ui->menu.count) {
                if (ui->setup.panel == MU_TUI_STATUS_PANEL) view.update = updates->status;
                else if (!ui->setup.panel && !view.draft && !help && !ui->queue_panel &&
                         !ui->view.error && (!worker || ui->view.done) && !mu_tui_queue_count(&ui->queue))
                    view.update = updates->notice;
            }
            if (fresh) {
                if (!mu_tui_page_build(&ui->page, &view)) { error = "Authorization display capacity exhausted"; goto failed; }
                drawn = mu_terminal_draw(terminal, &ui->page, editor, follow, &scroll, &page, &small);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot render authorization parameters"; goto render_failed; }
                if (!mu_terminal_fresh_input(terminal)) { error = "Cannot establish fresh authorization input"; goto failed; }
            }
            /* Reveal the nonce only after flushing old input; fresh responses
             * cannot be discarded by a flush performed after this frame. The
             * challenge belongs only in the wrapped review, never the status. */
            if (reviewing && approval_id == review_id) {
                if (ui->shell.reviewing) (void)snprintf(challenge, sizeof(challenge),
                    ui->shell.tree.owner ? "confirm tree %s" :
                    ui->shell.service ? "start mcp %s" : "run shell %s", nonce);
                else (void)snprintf(challenge, sizeof(challenge), "yes %zu:%zu %s", run_id, approval_id, nonce);
                view.challenge = challenge;
            }
            if (!mu_tui_page_build(&ui->page, &view)) { error = "Transcript display capacity exhausted"; goto failed; }
            drawn = mu_terminal_draw(terminal, &ui->page, editor, follow, &scroll, &page, &small);
            if (drawn != MU_TERMINAL_OK) { error = "Terminal rendering failed"; goto render_failed; }
            dirty = 0;
        }
        /* Discovery cannot synthesize keys or cause queued input to run. */
        if (checking && !*cancel && updates->poll(updates, cancel)) {
            checking = 0;
            dirty = 1;
        }
        key = mu_terminal_read(terminal);
        if (key.kind == MU_KEY_ERROR) { error = "Terminal input disconnected or failed"; goto failed; }
        if (ui->image.deadline) {
            const char *failure = mu_tui_image_poll(&ui->image,
                !pasting && key.kind == MU_KEY_OSC ? mu_terminal_osc(terminal) : NULL);
            if (!ui->image.deadline) {
                message = failure; dirty = 1;
                if (key.kind == MU_KEY_IDLE) continue;
            }
        }
        if (key.kind == MU_KEY_OSC) {
            if (pasting) bad_paste = 1;
            continue;
        }
        if (key.kind == MU_KEY_NONE) continue;
        if (key.kind == MU_KEY_IDLE) {
            /* A queued Enter from before the user could see the result
             * must never submit either an image or an unintended text task. */
            if (ui->image_barrier) {
                if (!ui->image.deadline) ui->image_barrier = 0;
                continue;
            }
            /* Never synthesize Enter: only pending USER text is eligible here,
             * not an editor command, a partial paste or an approval response. */
            if (queue_blocked || !ui->view.done || !mu_tui_queue_armed(&ui->queue) ||
                pasting || small || draft_active(ui)) continue;
            queued = 1; dirty = 1; goto submit;
        }
        /* Buffered text stays invisible until insertion. Keep any redraw
         * requested by clipboard or update polling on this same event. */
        if (!pasting || key.kind == MU_KEY_PASTE_END || key.kind == MU_KEY_RESIZE) dirty = 1;
        if (key.kind == MU_KEY_RESIZE) continue;
        /* Paste is a separate atomic insertion, never a command/approval stream.
         * Even control bytes inside it cannot invoke quit, submit or cancel. */
        if (key.kind == MU_KEY_PASTE_BEGIN) {
            if (pasting) bad_paste = 1;
            else { pasting = 1; bad_paste = ui->image.deadline || reviewing || mu_tui_modal(ui->menu.kind) || small; ui->paste = (mu_tui_editor_t){0}; }
            continue;
        }
        if (pasting) {
            if (key.kind == MU_KEY_PASTE_END) {
                if (mu_tui_modal(ui->menu.kind)) message = "Paste rejected; select an option or press Esc";
                else if (bad_paste || !mu_tui_editor_insert(editor, ui->paste.text, ui->paste.length)) message = "Paste rejected (approval, unsupported data or capacity); nothing inserted";
                else {
                    message = "Pasted text only; press Enter separately to submit";
                    suggest(ui, 0);
                }
                pasting = 0;
            } else if (!bad_paste) {
                wchar_t ch = key.kind == MU_KEY_ENTER ? L'\n' : key.text;
                if ((key.kind != MU_KEY_ENTER && key.kind != MU_KEY_TEXT) || !mu_tui_editor_insert(&ui->paste, &ch, 1)) bad_paste = 1;
            }
            continue;
        }
        if (key.kind == MU_KEY_PASTE_END) { message = "Unexpected paste terminator ignored"; continue; }
        if (ui->image.data && (key.kind == MU_KEY_ESCAPE || (key.kind == MU_KEY_TEXT && key.text == 3))) {
            if (!mu_tui_image_clear(&ui->image)) { error = "Cannot release clipboard reader"; goto failed; }
            ui->menu.count = 0;
            message = "PNG removed. Text retained"; continue;
        }
        if (ui->image.deadline && !(key.kind == MU_KEY_TEXT && key.text == 4)) {
            message = "Reading clipboard. Input ignored until ready. Esc cancels"; continue;
        }
        if (!reviewing && ui->image_barrier && key.kind == MU_KEY_ENTER) {
            if (!message) message = "Early Enter ignored. Review the draft, then press Enter again";
            continue;
        }
        if (!small && !reviewing && ui->menu.count && (key.kind == MU_KEY_UP || key.kind == MU_KEY_DOWN)) {
            size_t step = key.kind == MU_KEY_UP ? ui->menu.count - 1 : 1;
            ui->menu.selected = (ui->menu.selected + step) % ui->menu.count;
            message = NULL; continue;
        }
        /* Modal choices require no session owner, so a worker cannot ask for
         * approval while setup holds the keyboard. */
        if (mu_tui_modal(ui->menu.kind)) {
            if (key.kind == MU_KEY_ESCAPE || (key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4))) {
                exit_requested = key.kind == MU_KEY_TEXT && key.text == 4;
                message = ui->menu.kind == MU_MENU_LOGIN ? "Sign-in cancelled" : "Selection cancelled";
                ui->menu = (mu_tui_menu_t){0}; ui->setup.panel = 0;
                continue;
            }
            if (small) continue;
            if (ui->menu.kind != MU_MENU_LOGIN) {
                message = mu_tui_picker_key(&ui->picker, &ui->menu, &ui->setup, &ui->input, key);
            } else if (key.kind == MU_KEY_ENTER) {
                mu_auth_method_t method = ui->menu.selected == 0 ? MU_AUTH_DEVICE : MU_AUTH_BROWSER;
                ui->menu = (mu_tui_menu_t){0};
                if (checking) { (void)updates->poll(updates, NULL); checking = 0; }
                drawn = mu_terminal_begin_prompt(terminal);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot prepare sign-in terminal"; goto render_failed; }
                ui->setup.login_error = login(method);
                drawn = mu_terminal_end_prompt(terminal);
                if (drawn != MU_TERMINAL_OK) { error = "Cannot restore terminal after sign-in"; goto render_failed; }
                if (ui->setup.login_error) message = "Sign-in stopped; see details above";
                else { ui->setup.panel = 0; message = "Signed in to Codex. Model access and quota not checked"; }
            }
            continue;
        }
        /* Only a visible menu can consume navigation or Enter. The approval
         * editor, paste decoder and Ctrl-C cancellation path stay separate. */
        if (!small && !reviewing && ui->menu.count) {
            mu_tui_menu_t *menu = &ui->menu;
            if (key.kind == MU_KEY_ESCAPE) { menu->count = 0; message = NULL; continue; }
            if (key.kind == MU_KEY_ENTER) { message = complete(ui, 0, cancel); continue; }
            if (key.kind == MU_KEY_PAGE_UP || key.kind == MU_KEY_PAGE_DOWN) menu->count = 0;
        }
        if ((key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4)) || key.kind == MU_KEY_ESCAPE) {
            int armed = mu_tui_queue_armed(&ui->queue);
            ui->menu.count = 0;
            mu_tui_queue_pause(&ui->queue);
            if (worker != NULL && !ui->view.done) mu_tui_worker_cancel(worker, 0);
            if (key.kind == MU_KEY_TEXT && key.text == 4) exit_requested = 1;
            else if (ui->shell.reviewing) {
                message = mu_tui_shell_answer(&ui->shell, &ui->setup, 0);
                ui->approval = (mu_tui_editor_t){0}; approval_id = 0;
            } else if (ui->shell.worker) {
                mu_tui_worker_cancel(ui->shell.worker, 0);
                message = "Shell cancellation requested; effects may remain";
            } else if (armed) message = "Follow-ups paused; draft retained. /queue lists pending tasks";
            else if (worker == NULL || ui->view.done) {
                mu_tui_continue_clear(&ui->continuation);
                ui->inspection[0] = 0;
                ui->review = 0;
#ifdef MU_WITH_STORE
                mu_tui_sessions_hide(&ui->sessions);
#endif
                ui->input = (mu_tui_editor_t){0}; mu_tui_recall_end(&ui->recall);
            }
            continue;
        }
        if (small) { message = "Resize before editing or authorizing"; continue; }
#ifdef MU_WITH_STORE
        if (!reviewing && !draft_active(ui) && ui->sessions.count &&
            (key.kind == MU_KEY_UP || key.kind == MU_KEY_DOWN || key.kind == MU_KEY_LEFT ||
             key.kind == MU_KEY_RIGHT || key.kind == MU_KEY_ENTER)) {
            message = mu_tui_sessions_key(&ui->sessions, key.kind);
            follow = 0; scroll = 0; continue;
        }
        if (!reviewing && !draft_active(ui) && ui->sessions.preview && ui->sessions.enabled && key.kind == MU_KEY_ENTER) {
            message = mu_tui_editor_set(&ui->input, "/resume send ") ?
                "Enter a new instruction to confirm the preview" : "Cannot insert command";
            continue;
        }
#endif
        if (key.kind == MU_KEY_TEXT && key.text == 22) {
            if (reviewing || (worker && !ui->view.done) || reset_required || ui->input.text[0] == L'!' ||
                ui->input.text[0] == L'/') message = "PNG needs an idle manual task";
            else message = attach_image(ui, terminal, NULL, cancel);
            continue;
        }
        if (key.kind == MU_KEY_PAGE_UP) { follow = 0; scroll = scroll > page ? scroll - page : 0; continue; }
        if (key.kind == MU_KEY_PAGE_DOWN) { if (scroll <= (size_t)-1 - page) scroll += page; continue; }
        if (key.kind == MU_KEY_END && editor->length == 0) { follow = 1; continue; }
        if (key.kind == MU_KEY_TEXT && key.text == L'\t' && !reviewing) {
            message = complete(ui, 1, cancel); continue;
        }
        if (key.kind == MU_KEY_TEXT && (key.text == 16 || key.text == 14)) {
            if (ui->image.data) { message = "Esc removes PNG before input recall"; continue; }
            if (reviewing) message = "Input recall disabled during approval";
            else message = mu_tui_recall_move(&ui->recall, editor, key.text == 16) ?
                "Recalled input only; Ctrl-N returns to saved draft. Moving away discards edits to recalled copies" :
                "No further input recall; nothing submitted";
            if (!reviewing) suggest(ui, 0);
            continue;
        }
        if (key.kind != MU_KEY_ENTER) {
            if (key.kind == MU_KEY_TEXT && key.text == 21 && !reviewing) {
                mu_tui_recall_end(&ui->recall);
                ui->image_barrier = 0;
                if (!mu_tui_image_clear(&ui->image)) { error = "Cannot release PNG"; goto failed; }
            }
            message = NULL;
            if (!mu_tui_editor_key(editor, key)) message = "Input rejected: unsupported character/key or 16384-byte limit";
            else if (!reviewing) suggest(ui, 0);
            continue;
        }
        if (!mu_tui_editor_utf8(editor, ui->encoded)) { error = "Editor encoding failed"; goto failed; }
        if (*cancel) { result = 130; break; }
        if (ui->shell.reviewing) {
            int allow = approval_id == review_id && !strcmp(ui->encoded, challenge);
            int background = ui->shell.background, service = ui->shell.service;
            int tree = ui->shell.tree.owner != NULL;
            const char *blocked = NULL;
#ifdef MU_WITH_STORE
            int lease;
            if (allow) blocked = mu_tui_sessions_shell(&ui->sessions, 1);
            lease = allow && !blocked;
            if (lease && (background || service) && ui->sessions.enabled)
                blocked = mu_history_reserve_job(ui->sessions.store);
#endif
            if (allow && !blocked && tree) {
                if (ui->receipt.local_request || ui->transfers == SIZE_MAX)
                    blocked = "Cannot reserve another worktree operation";
                else {
                    ui->receipt.local_run = 0;
                    ui->receipt.local_request = ++ui->transfers;
#ifdef MU_WITH_STORE
                    if (ui->sessions.enabled) blocked = mu_history_reserve_local(ui->sessions.store);
#endif
                    if (blocked) ui->receipt.local_request = 0;
                }
            }
            message = mu_tui_shell_answer(&ui->shell, &ui->setup, allow && !blocked);
#ifdef MU_WITH_STORE
            if (lease && !ui->shell.worker &&
                (error = mu_tui_sessions_shell_done(&ui->sessions)) != NULL) goto failed;
#endif
            if (allow && !blocked && tree && !ui->shell.worker) {
                ui->receipt.local_request = 0;
                if ((error = sync_jobs(ui,1)) != NULL) goto failed;
            }
            if (allow && !blocked && service) {
                mu_changes_untracked(ui->changes);
                if (!ui->shell.worker && (error = sync_jobs(ui, 1)) != NULL) goto failed;
            }
            if (allow && !blocked && background) {
                const char *problem;
                mu_changes_untracked(ui->changes);
                problem = sync_jobs(ui, 1);
                if (!problem) problem = mu_jobs_show(ui->jobs, NULL, 0, 0, ui->inspection, sizeof(ui->inspection));
                if (problem) message = problem;
                ui->input = (mu_tui_editor_t){0};
            }
            if (blocked) message = blocked;
            if (!message) ui->input = (mu_tui_editor_t){0};
            ui->approval = (mu_tui_editor_t){0}; approval_id = 0; follow = 1;
            continue;
        }
        if (!reviewing && !strcmp(ui->encoded, "/quit")) break;
        if (ui->shell.worker) { message = "Shell running; wait or Esc to cancel. Draft retained"; continue; }
        if (ui->view.waiting) {
            int allow = approval_id == ui->view.ticket && strcmp(ui->encoded, challenge) == 0;
            message = mu_tui_worker_respond(worker, run_id, ui->view.ticket, allow) ?
                (allow ? accepted : "Request denied") : "Stale approval response rejected";
            ui->approval = (mu_tui_editor_t){0}; continue;
        }
        if (!strncmp(ui->encoded, "/image", 6) && (!ui->encoded[6] || ui->encoded[6] == ' ')) {
            const char *path = ui->encoded[6] ? ui->encoded + 7 : NULL;
            if ((worker && !ui->view.done) || reset_required) message = "PNG needs an idle manual task";
            else message = attach_image(ui, terminal, path && *path ? path : NULL, cancel);
            ui->input = (mu_tui_editor_t){0};
            continue;
        }
        if (ui->image.data && (ui->encoded[0] == '/' || ui->encoded[0] == '!') && strcmp(ui->encoded, "/new")) {
            message = "Esc removes PNG before commands"; continue;
        }
        ui->inspection[0] = 0;
        if (strncmp(ui->encoded, "/continue send ", 15)) mu_tui_continue_clear(&ui->continuation);
        if (strncmp(ui->encoded, "/review", 7)) ui->review = 0;
        if (strcmp(ui->encoded, "/activity")) ui->activity = 0;
        if (strncmp(ui->encoded, "/tools ", 7)) ui->shell.visible = 0;
#ifdef MU_WITH_STORE
        if (!strncmp(ui->encoded, "/resume", 7) && (!ui->encoded[7] || ui->encoded[7] == ' ')) {
            char *args = ui->encoded + (ui->encoded[7] ? 8 : 7);
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            ui->handoff.preview = 0;
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            if (!strncmp(args, "send ", 5) || !strcmp(args, "send")) {
                if (ui->shell.pending) { message = "Clear the pending shell report before resuming"; continue; }
                message = mu_tui_sessions_confirm(&ui->sessions, args + (args[4] ? 5 : 4), &input);
                if (message) continue;
                selected = &ui->sessions.resume.source.ref;
                goto submit;
            }
            message = mu_tui_sessions_resume(&ui->sessions, args);
            ui->input = (mu_tui_editor_t){0};
            continue;
        }
        if (!strncmp(ui->encoded, "/sessions", 9) && (!ui->encoded[9] || ui->encoded[9] == ' ')) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            message = mu_tui_sessions_command(&ui->sessions, ui->encoded + (ui->encoded[9] ? 10 : 9),
                !ui->session && !ui->shell.pending);
            ui->handoff.preview = 0; ui->input = (mu_tui_editor_t){0};
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0; continue;
        }
        mu_tui_sessions_hide(&ui->sessions);
#endif
        if (!strncmp(ui->encoded, "/shell", 6) && (!ui->encoded[6] || ui->encoded[6] == ' ')) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            message = mu_tui_shell_history(&ui->shell, ui->encoded + (ui->encoded[6] ? 7 : 6));
            ui->handoff.preview = 0; ui->input = (mu_tui_editor_t){0}; mu_tui_recall_end(&ui->recall);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0; continue;
        }
        if (!strncmp(ui->encoded, "/handoff", 8) && (!ui->encoded[8] || ui->encoded[8] == ' ')) {
            char *args = ui->encoded + (ui->encoded[8] ? 9 : 8);
            mu_tui_recall_end(&ui->recall);
            mu_tui_queue_pause(&ui->queue);
            message = mu_tui_handoff_command(&ui->handoff, args, &ui->setup, &ui->view, ui->session == NULL, &input);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            /* Keep the normal decoder across preview. Flushing here can drop
             * just the start of a paste and turn its contents into commands. */
            if (input.source == MU_INPUT_HANDOFF) {
                if (ui->shell.pending) { message = "Clear the pending shell report before handoff"; continue; }
                goto submit;
            }
            if (!input.text) ui->input = (mu_tui_editor_t){0};
            continue;
        }
        ui->handoff.preview = 0;
        if (ui->plan.revision && !ui->plan.executing &&
            (ui->encoded[0] == '!' || !strcmp(ui->encoded, "/git") || !strncmp(ui->encoded, "/jobs", 5) ||
             !strcmp(ui->encoded, "/mcp start") || !strncmp(ui->encoded, "/trees", 6) ||
             !strncmp(ui->encoded, "/agents ", 8))) {
            message = "Plan mode is read-only. No command or job dispatched";
            ui->input = (mu_tui_editor_t){0};
            continue;
        }
        if (!strncmp(ui->encoded, "/plan", 5) && (!ui->encoded[5] || ui->encoded[5] == ' ')) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            if (!strcmp(ui->encoded, "/plan discard") && ui->receipt.planning) strcpy(ui->encoded, "/new");
            else {
                message = plan_command(ui, ui->encoded + (ui->encoded[5] ? 6 : 5), &input, &starting);
                if (input.text) { drafting = !starting; goto submit; }
                if (message) ui->inspection[0] = 0;
                ui->input = (mu_tui_editor_t){0};
                continue;
            }
        }
        if (!strncmp(ui->encoded, "/skills", 7) && (!ui->encoded[7] || ui->encoded[7] == ' ')) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            message = skill_command(ui, ui->encoded + (ui->encoded[7] ? 8 : 7), &input);
            if (input.text) goto submit;
            ui->input = (mu_tui_editor_t){0};
            continue;
        }
        if ((!strncmp(ui->encoded, "/agents", 7) && (!ui->encoded[7] || ui->encoded[7] == ' ')) ||
            (!strncmp(ui->encoded, "/trees", 6) && (!ui->encoded[6] || ui->encoded[6] == ' '))) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            if (ui->encoded[1] == 't') {
                message = bind_report(ui);
                if (!message) message = mu_tui_shell_tree(&ui->shell,&ui->setup,ui->encoded+(ui->encoded[6] ? 7 : 6));
            } else message = agent_command(ui, ui->encoded + (ui->encoded[7] ? 8 : 7));
            ui->input = (mu_tui_editor_t){0};
            if (message) ui->inspection[0] = 0;
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            continue;
        }
        if ((!strncmp(ui->encoded, "/jobs", 5) && (!ui->encoded[5] || ui->encoded[5] == ' ')) ||
            (!strncmp(ui->encoded, "/mcp", 4) && (!ui->encoded[4] || ui->encoded[4] == ' '))) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            message = ui->encoded[1] == 'm' ? service_command(ui, ui->encoded + (ui->encoded[4] ? 5 : 4)) :
                job_command(ui, ui->encoded + (ui->encoded[5] ? 6 : 5));
            if (!ui->shell.reviewing) ui->input = (mu_tui_editor_t){0};
            if (message) ui->inspection[0] = 0;
            approval_id = 0; help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            continue;
        }
        if ((!strncmp(ui->encoded, "/continue", 9) && (!ui->encoded[9] || ui->encoded[9] == ' ')) ||
            (!strncmp(ui->encoded, "/review", 7) && (!ui->encoded[7] || ui->encoded[7] == ' '))) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0;
            if (ui->encoded[1] == 'r') message = review_local(ui);
#ifdef MU_WITH_STORE
            else if (mu_conversation_recording(ui->session))
                message = "Use /resume ID to continue this saved task with its current revision";
#endif
            else if (ui->shell.pending) message = "Clear the pending shell report before continuing";
            else if (!strncmp(ui->encoded, "/continue send ", 15)) {
                mu_tui_continue_t *s = &ui->continuation;
                if (!s->json || s->run != ui->view.run_id || !mu_tui_plain_task(ui->encoded + 15))
                    message = "Preview /continue before /continue send TASK";
                else if (ui->receipt.budget.granted && !s->extra && !mu_budget_left(ui->receipt.budget))
                    message = "Request limit reached. Preview /continue N for additional requests";
                else {
                    continuing = 1;
                    input = (mu_turn_input_t){.source = MU_INPUT_HANDOFF, .text = ui->encoded + 15, .attachment = s->json};
                    goto submit;
                }
            } else {
                message = mu_tui_continue_preview(&ui->continuation, &ui->view, &ui->receipt,
                    ui->encoded + (ui->encoded[9] ? 10 : 9), ui->inspection, sizeof(ui->inspection));
                if (message) ui->inspection[0] = 0;
            }
            ui->input = (mu_tui_editor_t){0}; continue;
        }
        if (!strcmp(ui->encoded, "/git")) {
            if (worker && !ui->view.done) { message = "Wait for the current Run"; continue; }
            message = bind_report(ui);
            if (message) continue;
            strcpy(ui->encoded, MU_CHANGES_GIT);
        }
        if (!strcmp(ui->encoded, "/diff") || !strncmp(ui->encoded, "/diff ", 6) ||
            !strcmp(ui->encoded, "/checks") || !strncmp(ui->encoded, "/track ", 7) ||
            !strncmp(ui->encoded, "/check ", 7)) {
            if ((worker && !ui->view.done) || ui->shell.worker) { message = "Wait for the current Run"; continue; }
            mu_tui_queue_pause(&ui->queue);
            mu_tui_recall_end(&ui->recall);
            mu_report_status_t report = {0};
            message = inspect_task(ui, &report);
#ifdef MU_WITH_STORE
            if (report.updated && options->snapshots && mu_conversation_recording(ui->session) && ui->sessions.saved) {
                const char *problem = mu_history_save(ui->sessions.store);
                if (!problem) problem = mu_tui_sessions_status(&ui->sessions, 1);
                if (problem) message = problem;
                else if (ui->receipt.gap) message = "Snapshots exceed 1 MiB. Saved coverage incomplete";
            }
#endif
            ui->input = (mu_tui_editor_t){0};
            help = ui->setup.panel = ui->queue_panel = 0; follow = 0; scroll = 0; continue;
        }
        if (!strncmp(ui->encoded, "/steer", 6) && (!ui->encoded[6] || ui->encoded[6] == ' ')) {
            message = steer_command(ui, worker, reset_required);
            help = ui->setup.panel = ui->queue_panel = 0; follow = 1;
            continue;
        }
        if (strncmp(ui->encoded, "/queue", 6) == 0 && (ui->encoded[6] == 0 || ui->encoded[6] == ' ')) {
            message = queue_command(ui, queue_blocked, reset_required);
            ui->queue_panel = 1; help = 0; ui->setup.panel = 0; follow = 1;
            continue;
        }
        if (ui->encoded[0] == '/') {
            mu_tui_setup_action_t action;
            const char *setup_message = mu_tui_setup_command(&ui->setup, ui->encoded,
                ui->session == NULL && !ui->shell.pending && !ui->receipt.live, &action);
            mu_tui_recall_end(&ui->recall);
            if (action != MU_SETUP_UNKNOWN) {
                message = setup_message;
#ifdef MU_WITH_STORE
                if (ui->setup.panel == MU_TUI_STATUS_PANEL && (!worker || ui->view.done))
                    mu_tui_sessions_status(&ui->sessions, mu_conversation_recording(ui->session));
#endif
                help = 0; follow = 0; scroll = 0;
                if (action == MU_SETUP_LOGIN && login) {
                    /* Typeahead that submitted /login cannot confirm it. */
                    if (!mu_terminal_fresh_input(terminal)) { error = "Cannot prepare sign-in selection"; goto failed; }
                    ui->menu = (mu_tui_menu_t){.items = methods, .count = sizeof(methods) / sizeof(*methods), .kind = MU_MENU_LOGIN};
                    message = NULL;
                } else if (action == MU_SETUP_MODELS || action == MU_SETUP_THINKING) {
                    message = mu_tui_picker_open(&ui->picker, &ui->menu, &ui->setup, action);
                }
                ui->input = (mu_tui_editor_t){0}; continue;
            }
            if (strcmp(ui->encoded, "/activity") == 0) {
                if (!ui->view.done) message = "Activity is available after a Run";
                else {
                    ui->activity = !ui->activity; help = ui->setup.panel = ui->queue_panel = 0;
                    scroll = 0; follow = 0; message = NULL;
                }
            }
            else if (strcmp(ui->encoded, "/help") == 0) { help = 1; follow = 0; scroll = 0; message = NULL; }
            else if (strcmp(ui->encoded, "/tools") == 0) message = "Usage: /tools compact|full|raw (display only; approval is always complete)";
            else if (strcmp(ui->encoded, "/tools compact") == 0 || strcmp(ui->encoded, "/tools full") == 0 || strcmp(ui->encoded, "/tools raw") == 0) {
                ui->tools = strcmp(ui->encoded, "/tools full") == 0 ? MU_TUI_TOOLS_FULL :
                    strcmp(ui->encoded, "/tools raw") == 0 ? MU_TUI_TOOLS_RAW : MU_TUI_TOOLS_COMPACT;
                message = "Tool display changed; stored history and approval unchanged";
                help = 0; ui->setup.panel = 0; follow = 0; scroll = 0;
            }
            else if (strcmp(ui->encoded, "/clear") == 0) {
                from = ui->view.committed.count; pending_from = ui->view.pending.count;
                help = 0; ui->setup.panel = 0; ui->queue_panel = 0; scroll = 0; message = "Display cleared; task history unchanged";
            }
            else if (strcmp(ui->encoded, "/new") == 0) {
                mu_tui_queue_pause(&ui->queue);
                if (worker != NULL && !ui->view.done) message = "Cancel and wait for cleanup before /new";
                else {
                    if (!ui->session) mu_tui_handoff_clear(&ui->handoff);
                    if (mu_tui_worker_close(worker) != 0) { error = "Worker cleanup incomplete; owner retained until exit"; worker = NULL; retained = 1;
                        goto failed;
                    }
                    worker = NULL;
                    if (!mu_tui_image_clear(&ui->image) || close_task(ui)) goto session_failed;
#ifdef MU_WITH_STORE
                    mu_tui_sessions_status(&ui->sessions, 0);
#endif
                    reset_report(ui);
                    attempts = 0;
                    ui->view = (mu_tui_snapshot_t){0}; approval_id = from = pending_from = scroll = 0; ui->setup.panel = 0;
                    memset(&ui->shell, 0, sizeof(ui->shell));
                    memset(&ui->recall, 0, sizeof(ui->recall)); ui->queue_panel = 0;
                    help = 0; follow = 0; message = "New empty session; no prior context is sent";
                    if (ui->handoff.json) {
                        ui->setup.options.allow_read = 0;
                        ui->setup.options.scope = (mu_local_scope_t){0};
                        message = "Handoff retained locally. Review model, /permissions read and /handoff before sending";
                    }
                }
            } else message = "Unknown slash command; not sent to the model";
            ui->input = (mu_tui_editor_t){0}; continue;
        }
        if (ui->encoded[0] == 0) {
            if (ui->image.data) message = "Add a question before sending PNG";
            continue;
        }
        if (worker != NULL && !ui->view.done) { message = "Run in progress; use /queue add TEXT explicitly, or wait. Input retained"; continue; }
        if (ui->encoded[0] == '!') {
            if (ui->receipt.local_request) { message = "Inspect /review before another command"; continue; }
            if (ui->session && !mu_conversation_ready(ui->session)) { message = "Session stopped; use /new before shell"; continue; }
#ifdef MU_WITH_STORE
            message = mu_tui_sessions_shell(&ui->sessions, 0);
            if (message) continue;
#endif
            message = mu_tui_shell_offer(&ui->shell, &ui->setup, ui->encoded, exhausted ? no_requests : NULL);
            if (!message) {
                approval_id = 0; follow = 1; help = ui->setup.panel = ui->queue_panel = 0;
                mu_tui_recall_end(&ui->recall); mu_tui_queue_pause(&ui->queue);
            }
            continue;
        }
        if (mu_tui_queue_armed(&ui->queue)) {
            message = "Pending follow-ups have priority; /queue pause or /queue clear before manual submit"; continue;
        }
        if (ui->image.data) input.png = (mu_bytes_t){ui->image.data, ui->image.size};
        if (ui->shell.pending) {
            input.source = MU_INPUT_SHELL;
            input.attachment = mu_tui_shell_report(&ui->shell);
        }
submit:
        if (*cancel) { result = 130; break; }
#ifdef MU_WITH_STORE
        if (!selected) {
            message = mu_tui_sessions_admit(&ui->sessions, ui->session);
            if (message) { mu_tui_queue_pause(&ui->queue); continue; }
        }
#endif
        opening = ui->session == NULL;
        if (continuing || starting) { opening = 1; exhausted = 0; }
#ifdef MU_WITH_STORE
        if (selected) { opening = 1; exhausted = 0; }
#endif
        if (!opening && ((worker != NULL && !ui->view.continuable) || !mu_conversation_ready(ui->session))) {
            mu_tui_queue_pause(&ui->queue);
            message = "Session stopped; use /new. No task was replayed"; continue;
        }
        if (exhausted) { message = no_requests; continue; }
        message = mu_tui_setup_ready(&ui->setup);
        if (message != NULL) { mu_tui_queue_pause(&ui->queue); continue; }
        if (!mu_tui_workspace_current(&ui->setup)) {
            mu_tui_queue_pause(&ui->queue);
            message = "Workspace changed or inaccessible; task retained, nothing sent"; continue;
        }
        if (run_id == (size_t)-1) { error = "Run identity exhausted"; goto failed; }
        if (!input.text) input.text = queued ? mu_tui_queue_get(&ui->queue, 0) : ui->encoded;
        if (worker != NULL) {
            if (mu_tui_worker_close(worker) != 0) {
                error = "Worker cleanup incomplete; owner retained until exit"; retained = 1; worker = NULL; goto failed;
            }
            worker = NULL;
            /* Keep a quiescent borrowed view if thread creation fails. Once the
             * next worker starts, only its immutable mirror may be displayed. */
            ui->view.committed = mu_conversation_context(ui->session);
            ui->view.result.context = ui->view.committed;
            ui->view.pending = ui->view.result.pending = (mu_context_t){NULL, 0};
        }
        if (continuing || starting) {
            size_t extra = starting ? ui->plan.extra : ui->continuation.extra;
            if (close_session(ui)) goto session_failed;
            if (extra && !mu_budget_add(&ui->receipt.budget, extra)) {
                error = "Request allowance overflow"; goto failed;
            }
            if (starting) ui->plan.extra = 0;
            ui->view = (mu_tui_snapshot_t){0};
            attempts = approval_id = from = pending_from = previous_count = 0;
            mu_tui_handoff_clear(&ui->handoff);
        }
#ifdef MU_WITH_STORE
        /* No live worker may borrow the old Conversation when its provider
         * is retired. Only explicit confirmation switches owners and budget. */
        if (selected) {
            if (close_task(ui)) goto session_failed;
            reset_report(ui);
            ui->changes = ui->sessions.changes;
            ui->sessions.changes = NULL;
            ui->receipt = ui->sessions.receipt;
            if (ui->sessions.extra && !mu_budget_add(&ui->receipt.budget, ui->sessions.extra)) {
                error = "Request allowance overflow"; goto failed;
            }
            ui->view = (mu_tui_snapshot_t){0};
            attempts = approval_id = from = pending_from = previous_count = 0;
            memset(&ui->shell, 0, sizeof(ui->shell));
            memset(&ui->recall, 0, sizeof(ui->recall));
            mu_tui_handoff_clear(&ui->handoff);
            message = mu_tui_sessions_status(&ui->sessions, 0);
            if (message) continue;
        }
#endif
        if (!starting && (drafting || ui->receipt.planning)) {
            int ok;
#ifdef MU_WITH_STORE
            if (selected) ok = mu_plan_resume(&ui->plan, input.attachment, ui->receipt.planning);
            else
#endif
                ok = mu_plan_begin(&ui->plan, ui->plan.revision ? NULL : input.text, 0);
            if (!ok) { message = "Cannot establish plan revision. No request sent"; continue; }
            ui->receipt.planning = ui->plan.revision;
        }
        if (opening) {
            mu_model_adapter_t model = {0};
            mu_task_options_t runtime;
            message = bind_report(ui);
            if (message) { mu_tui_queue_pause(&ui->queue); continue; }
            runtime = *options;
            /* Funding belongs to the task. Removing delegation in a read-only
             * plan must not remove the demo's shared dispatch allowance. */
            if (!ui->setup.demo || runtime.parallel || ui->receipt.budget.granted) {
                if (!ui->receipt.budget.granted) ui->receipt.budget.granted = runtime.requests;
                runtime.requests = mu_budget_left(ui->receipt.budget);
                if (!runtime.requests) { message = no_requests; continue; }
            }
            if (ui->receipt.planning && !starting) mu_task_restrict_plan(&runtime);
            else if (starting || ui->plan.executing) runtime.approved = &ui->plan;
            if (ui->setup.demo) model = mu_tui_demo_model();
#ifdef MU_WITH_RUN
            else {
                const char *policy = runtime.plan ? mu_task_plan_policy() :
                    mu_task_turn_policy(input, runtime.approved != NULL);
                mu_provider_options_t selection = {options->provider, options->model, policy,
                    runtime.requests, (uint32_t)options->max_tokens, options->effort, mu_tui_stream_append, &ui->channel};
                ui->channel.provider = mu_provider_open(&selection, &model, &error);
                if (!ui->channel.provider) { message = error; error = NULL; continue; }
                ui->channel.report = mu_provider_report;
                runtime.meter = &ui->channel;
                runtime.attempts = attempts_used;
            }
#endif
            if (runtime.parallel) {
                mu_agent_factory_t factory = demo_agent;
#ifdef MU_WITH_RUN
                if (!ui->setup.demo) factory = mu_agent_provider_open;
#endif
                runtime.scope.delegate = mu_agents_open(&runtime, &ui->setup.identity, factory, mu_tui_confirm_agent, &error);
                if (!runtime.scope.delegate) {
                    if (close_session(ui)) goto session_failed;
                    message = error; error = NULL; continue;
                }
                ui->setup.options.scope.delegate = runtime.scope.delegate;
            }
#ifdef MU_WITH_STORE
            if (selected || ui->sessions.enabled)
                ui->session = mu_conversation_open_saved(&runtime, &model, ui->sessions.store,
                    starting && ui->accepted_ref.session ? &ui->accepted_ref : selected, &error);
            else
#endif
                ui->session = mu_conversation_open(&runtime, &model, &error);
        }
        if (*cancel) { result = 130; break; }
        if (starting) {
            ui->plan.executing = 1;
            ui->receipt.planning = 0;
        }
        if (ui->session) worker = mu_tui_worker_start_session(input, ui->session, run_id + 1, &ui->channel, &error);
        if (!worker) {
            /* Only an accepted first task binds the policy and locks setup.
             * An existing conversation still owns all its completed turns. */
            if (opening && close_session(ui)) goto session_failed;
            if (starting) {
                ui->plan.executing = 0;
                ui->receipt.planning = ui->plan.revision;
            }
            mu_tui_queue_pause(&ui->queue); message = error; error = NULL; continue;
        }
        ui->inspection[0] = 0;
        mu_tui_continue_clear(&ui->continuation);
        ++run_id; previous_done = 0;
#ifdef MU_WITH_STORE
        mu_tui_sessions_hide(&ui->sessions);
#endif
        if (input.png.size) {
            ++ui->images;
            if (!mu_tui_image_clear(&ui->image)) { error = "Cannot release PNG"; goto failed; }
        }
        if (input.source == MU_INPUT_SHELL) mu_tui_shell_accepted(&ui->shell);
        /* start_session copied the exact task. Only now consume the queue head
         * and record the accepted input, never the /queue command itself. */
        if (queued && !mu_tui_queue_take(&ui->queue, &ui->input)) { error = "Queued input acceptance mismatch"; goto failed; }
        if (input.source != MU_INPUT_HANDOFF && !mu_tui_recall_record(&ui->recall, &ui->input)) { error = "Cannot retain submitted input"; goto failed; }
        mu_tui_handoff_clear(&ui->handoff);
        mu_tui_worker_snapshot(worker, &ui->view); approval_id = pending_from = 0;
        ui->input = (mu_tui_editor_t){0}; ui->setup.panel = 0; ui->queue_panel = 0; ui->activity = 0; help = 0; follow = 1; message = NULL;
    }
    goto done;
session_failed:
    error = "Session cleanup incomplete; owner retained until exit"; retained = 1;
    goto failed;
render_failed:
    if (drawn == MU_TERMINAL_CANCELLED) { result = 130; error = NULL; goto done; }
failed:
    result = 1;
    if (worker != NULL) mu_tui_worker_cancel(worker, 1);
done:
    if (checking) (void)updates->poll(updates, NULL);
    if (ui && !mu_tui_image_clear(&ui->image)) { result = 1; error = "Cannot release clipboard reader"; }
    if (ui && mu_tui_worker_close(ui->shell.worker)) {
        result = 1; retained = 1; error = "Shell cleanup failed; owner retained until process exit";
    }
    if (!retained && mu_tui_worker_close(worker) != 0) {
        result = 1; retained = 1; error = "Worker cleanup incomplete; resources/configuration retained until process exit";
    }
    if (ui && !retained && close_task(ui)) {
        result = 1; retained = 1; error = "Session cleanup incomplete; resources/configuration retained until process exit";
    }
#ifdef MU_WITH_STORE
    if (ui && !retained) mu_tui_sessions_hide(&ui->sessions);
    if (ui && !retained && mu_history_close(ui->sessions.store)) {
        result = 1;
        if (!error) error = "Session history cleanup failed";
    }
#endif
    {
        int restored = mu_terminal_close(terminal);
        char diagnostic[384];
        if (!restored) result = 1;
        /* One bounded diagnostic preserves both the initial error and restoration
         * failure without multiplying the output timeout on a blocked TTY. */
        if (error != NULL || !restored) {
            (void)snprintf(diagnostic, sizeof(diagnostic), "%s%s\n", error != NULL ? error : "",
                restored ? "" : "; terminal restoration failed");
            notice(diagnostic);
        }
    }
    /* Retained workers/providers may still borrow setup-owned model/path strings. */
    if (ui && !retained) reset_report(ui);
    if (ui) mu_tui_handoff_clear(&ui->handoff);
    if (!retained) free(ui);
    return result;
}
