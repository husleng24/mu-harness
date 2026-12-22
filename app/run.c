#define _POSIX_C_SOURCE 200809L
#include "run.h"
#include "task.h"
#include "agents.h"
#include "provider.h"
#include "approval.h"
#include "activity.h"
#include "tools/changes.h"
#include "tools/jobs.h"
#include "tools/mcp.h"
#include "tools/worktrees.h"
#include "decision_local.h"
#include "shared/json.h"
#ifdef MU_WITH_STORE
#include "store_cli.h"
#include "store/receipt.h"
#include <sys/stat.h>
#endif
#include <string.h>
#include "shared/posix_output.h"
#include <stdio.h>
#include <stdlib.h>

/* Application resource profile, not model-attempt allowances. Summary output
 * must fit this bound without truncation; its input is capped below native wire
 * history capacity. JSON workspace is independently bounded, as in adapters.
 */
#define SUMMARY_CAP 8192u
#define SUMMARY_INPUT_CAP 131072u
#define SUMMARY_JSON_CAP (8u * 1024u * 1024u)

static int say(FILE *stream, const char *text)
{
    uint64_t now = mu_posix_now_ms();
    return now < UINT64_MAX - 1000 && mu_posix_notice(stream, text, now + 1000, NULL) == MU_POSIX_OK;
}
static int activity_line(void *stream, const char *text) { return say(stream, text); }
#ifdef MU_WITH_STORE
static int review_notice(mu_store_t *store)
{
    mu_store_pending_t pending;
    char line[512], blocked[64] = "";
    const char *state;
    int n;
    if (mu_store_pending(store, &pending)) return 0;
    if (!pending.run) return 1;
    state = pending.published ? "published_error" : pending.observed ? "unpublished" : "no_observation";
    if (pending.blocked_request)
        (void)snprintf(blocked, sizeof(blocked), " blocked_request=%zu", pending.blocked_request);
    n = snprintf(line, sizeof(line),
        "unresolved_effect run=%zu request=%zu state=%s%s\n"
        "Further changes are blocked in this journal. Check the workspace and run mu memory inspect DIR.\n"
        "Only after reconciling the effects, use mu memory review DIR %zu %zu --reconciled\n"
        "Use the original --store directory for DIR. A new task requires fresh approval.\n",
        pending.run, pending.request, state, blocked, pending.run, pending.request);
    return n > 0 && (size_t)n < sizeof(line) && say(stderr, line);
}

int mu_report_command(int argc, char **argv)
{
    struct stat st;
    mu_workspace_id_t id;
    mu_store_t *store = NULL;
    mu_receipt_t r = {0};
    mu_changes_t *s;
    char *text, line[256];
    int rc = 1;
    if ((argc != 4 && argc != 5) || strcmp(argv[1], "--workspace") || argv[2][0] != '/' ||
        strcmp(argv[3], "--allow-read")) return 2;
    if (stat(argv[2], &st) || !S_ISDIR(st.st_mode)) return 1;
    id = (mu_workspace_id_t){st.st_dev, st.st_ino};
    if (mu_store_open_checked(argv[0], argv[2], &id, 0, &store)) return 1;
    s = mu_changes_open(argv[2], &id);
    text = malloc(MU_CONTEXT_ATTACHMENT_CAP);
    mu_changes_bind(s, &r, 1);
    if (s && text && !mu_store_receipt(store, &r) && review_notice(store)) {
        const char *error;
        mu_changes_resume(s, &r);
        (void)snprintf(line, sizeof(line), "task_granted=%zu charged=%zu remaining=%zu known_http=%zu "
            "unconfirmed_resources=%zu receipt=%s\n", r.budget.granted, r.budget.charged, mu_budget_left(r.budget),
            r.budget.http, r.live, r.known ? "present" : "unknown");
        error = mu_changes_report(s, argc == 5 ? argv[4] : NULL, 1, text, MU_CONTEXT_ATTACHMENT_CAP, NULL);
        if (error) { (void)say(stderr, error); (void)say(stderr, "\n"); }
        else if (say(stdout, line) && say(stdout, r.resources) && say(stdout, text)) rc = 0;
    }
    mu_changes_close(s);
    free(text);
    return mu_store_close(store) ? 1 : rc;
}
#endif
static int cancelled(void *context)
{
    const mu_approval_t *approval = context;
    return approval->cancel != NULL && *approval->cancel != 0;
}
int mu_tree_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    mu_approval_t policy = {.input=stdin,.output=stderr,.cancel=cancel,.timeout_ms=300000};
    mu_cancel_t fetch = {cancelled,&policy};
    mu_trees_t *trees;
    const char *error;
    char args[MU_CONTEXT_TASK_CAP+1] = "", *text;
    int pending = 0, rc = 1;
    if ((argc != 5 && argc != 8 && argc != 9) || argv[0][0]!='/' ||
        strcmp(argv[1],"--workspace") || argv[2][0]!='/' ||
        strcmp(argv[3],"--allow-read") || strcmp(argv[4],"--allow-exec")) return 2;
    policy.scope.exec = 1;
    if (argc > 5) {
        int n;
        if (strcmp(argv[5],"--allow-write") || strcmp(argv[6],argc == 9 ? "apply" : "remove") ||
            strlen(argv[7]) != 18 || (argc==9 && !*argv[8])) return 2;
        n = snprintf(args,sizeof(args),"%s %s%s%s",argv[6],argv[7],argc==9 ? " " : "",argc==9 ? argv[8] : "");
        if (n<0 || (size_t)n>=sizeof(args)) return 2;
        policy.scope.write = 1;
    }
    text = malloc(MU_CONTEXT_ATTACHMENT_CAP);
    if (!text) return 1;
    trees = mu_trees_open(argv[2],NULL,argv[0],mu_task_options_defaults().command_timeout_ms,&error);
    if (!error) error = mu_trees_review(trees,args,&fetch,text,MU_CONTEXT_ATTACHMENT_CAP,&pending);
    if (!error && pending) {
        if (mu_cli_confirm_tree(&policy,text) != MU_HOST_AUTH_ALLOW) error = "Worktree operation denied";
        else {
            error = mu_trees_accept(trees,NULL,&fetch,text,MU_CONTEXT_ATTACHMENT_CAP);
            if (error && text[0]) (void)say(stderr,text);
        }
    }
    if (error) { (void)say(stderr,error); (void)say(stderr,"\n"); }
    else if (say(stdout,text)) rc = 0;
    free(text);
    if (mu_trees_close(trees)) { (void)say(stderr,"Worktree cleanup incomplete\n"); return 1; }
    return *cancel ? 130 : rc;
}
static const char *memory_error(mu_session_error_t error)
{
    switch (error) {
    case MU_SESSION_OK: return "none";
    case MU_SESSION_RESOURCE: return "resource";
    case MU_SESSION_POLICY: return "policy";
    case MU_SESSION_BUDGET: return "budget";
    case MU_SESSION_SUMMARY: return "summary";
    case MU_SESSION_ARCHIVE: return "archive";
    }
    return "invalid";
}
static int answer(mu_bytes_t span)
{
    static const char hex[] = "0123456789abcdef";
    char *safe;
    size_t i, used = 0;
    int rc;
    if (span.size > ((size_t)-1 - 2) / 4) return 0;
    safe = malloc(span.size * 4 + 2);
    if (safe == NULL) return 0;
    for (i = 0; i < span.size; ++i) {
        unsigned char ch = span.data[i];
        if ((ch < 32 && ch != '\n' && ch != '\t') || ch == 127) {
            safe[used++] = '\\'; safe[used++] = 'x'; safe[used++] = hex[ch >> 4]; safe[used++] = hex[ch & 15];
        } else safe[used++] = (char)ch;
    }
    safe[used++] = '\n'; safe[used] = 0;
    rc = say(stdout, safe);
    free(safe);
    return rc;
}
static mu_host_authorization_t authorize_run(void *context, const mu_request_t *request)
{
    const mu_approval_t *policy = context;
    if (mu_local_request(request->data.action.action.name, policy->scope) == MU_LOCAL_DELEGATE)
        return mu_agents_authorize(policy->scope.delegate, request);
    return mu_cli_authorize(context, request);
}

/* This is a parsed configuration, not a promise that a provider, journal or
 * dynamic tool can open. In particular, do not consult credentials or roots
 * just to print it. Keep task text and local paths out of this diagnostic. */
static int describe(const mu_run_options_t *cli)
{
    const mu_task_options_t *o = &cli->task;
    int evidence = cli->memory.mode == MU_MEMORY_DECISION || cli->memory.mode == MU_MEMORY_CHECKPOINT;
    mu_task_capacity_t capacity = mu_task_capacity(o->steps, evidence);
    mu_json_writer_t writer = {0};
    yyjson_mut_doc *d;
    yyjson_mut_val *root, *memory, *history, *tools;
    char *encoded;
    int ok = 0;
    if (!mu_json_writer_open(&writer, 65536u)) return 1;
    d = writer.doc;
    root = yyjson_mut_obj(d);
    if (!root || !(memory = yyjson_mut_obj_add_obj(d, root, "memory")) ||
        !(history = yyjson_mut_obj_add_obj(d, root, "public_history")) ||
        !(tools = yyjson_mut_obj_add_obj(d, root, "tool_selection")) ||
        !yyjson_mut_obj_add_uint(d, root, "schema", 1) ||
        !yyjson_mut_obj_add_str(d, root, "entrypoint", "run") ||
        !yyjson_mut_obj_add_bool(d, root, "runtime_validated", 0) ||
        !yyjson_mut_obj_add_str(d, root, "provider", o->provider) ||
        !yyjson_mut_obj_add_str(d, root, "model", o->model) ||
        !(o->effort ? yyjson_mut_obj_add_str(d, root, "reasoning_effort", o->effort) :
                     yyjson_mut_obj_add_null(d, root, "reasoning_effort")) ||
        !(o->max_tokens ? yyjson_mut_obj_add_uint(d, root, "max_output_tokens", o->max_tokens) :
                         yyjson_mut_obj_add_null(d, root, "max_output_tokens")) ||
        !yyjson_mut_obj_add_uint(d, root, "configured_requests", o->requests) ||
        !yyjson_mut_obj_add_uint(d, root, "steps_per_run", o->steps) ||
        !yyjson_mut_obj_add_uint(d, root, "actions_per_batch", MU_TASK_ACTIONS) ||
        !yyjson_mut_obj_add_uint(d, root, "action_bytes", MU_TASK_ACTION_BYTES) ||
        !yyjson_mut_obj_add_uint(d, root, "command_timeout_ms", o->command_timeout_ms) ||
        !yyjson_mut_obj_add_bool(d, root, "plan", o->plan != 0) ||
        !yyjson_mut_obj_add_bool(d, root, "journal_selected", cli->directory != NULL) ||
        !yyjson_mut_obj_add_bool(d, root, "handoff_selected", cli->parent != 0) ||
        !yyjson_mut_obj_add_str(d, root, "effect_approval", "per_action_terminal") ||
        !yyjson_mut_obj_add_bool(d, root, "sandbox", 0) ||
        !yyjson_mut_obj_add_str(d, memory, "policy", cli->mode) ||
        !yyjson_mut_obj_add_uint(d, memory, "trigger_groups", cli->memory.trigger_groups) ||
        !yyjson_mut_obj_add_uint(d, memory, "keep_groups", cli->memory.keep_groups) ||
        !yyjson_mut_obj_add_bool(d, memory, "lookup_after_projection", evidence) ||
        !yyjson_mut_obj_add_uint(d, history, "records", capacity.records) ||
        !yyjson_mut_obj_add_uint(d, history, "bytes", capacity.bytes) ||
        !yyjson_mut_obj_add_bool(d, tools, "read", o->allow_read != 0) ||
        !yyjson_mut_obj_add_bool(d, tools, "search", o->scope.search != 0) ||
        !yyjson_mut_obj_add_bool(d, tools, "write", o->scope.write != 0) ||
        !yyjson_mut_obj_add_bool(d, tools, "exec", o->scope.exec != 0) ||
        !yyjson_mut_obj_add_bool(d, tools, "jobs", o->jobs != 0) ||
        !yyjson_mut_obj_add_bool(d, tools, "skills", o->scope.project_skills || o->scope.skills_dir) ||
        !yyjson_mut_obj_add_bool(d, tools, "mcp", o->mcp_config != NULL) ||
        !yyjson_mut_obj_add_uint(d, tools, "child_parallelism", (unsigned)o->parallel)) goto done;
    encoded = yyjson_mut_val_write_opts(root, 0, &writer.allocator, NULL, NULL);
    if (encoded) ok = say(stdout, encoded) && say(stdout, "\n");
done:
    mu_json_writer_close(&writer);
    if (!ok) (void)say(stderr, "Cannot describe parsed configuration\n");
    return ok ? 0 : 1;
}

int mu_run_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    mu_run_options_t cli;
    const mu_task_options_t *options = &cli.task;
    const char *error;
    size_t i, http_attempts, previous_http, child_http;
    mu_receipt_t receipt = {0};
#ifdef MU_WITH_STORE
    size_t run_id = 0;
    mu_store_t *store = NULL;
    mu_host_journal_t journal;
#endif
    mu_session_config_t config = {0};
    mu_local_decision_t decision;
    mu_session_result_t session = {0};
    int result = 1, report_incomplete = 0;
    char line[256];
    mu_provider_t *provider = NULL, *summary_provider = NULL;
    mu_task_t *task = NULL;
    mu_approval_t approval = {0};
    mu_task_context_t *context;
    mu_context_result_t context_result;
    mu_provider_options_t selection;
    mu_provider_report_t report;
    const mu_host_result_t *run = &session.main;
    mu_model_adapter_t adapter, summary_adapter = {0};
    mu_result_t rc;
    if (!mu_task_options_parse(argc, argv, &cli)) {
        (void)say(stderr, "Usage: mu run [--provider codex|anthropic|kimi|glm|deepseek|doubao|gemini] "
                  "--model ID --workspace /absolute/directory --allow-read\n"
                  MU_RUN_OPTIONS
                  "--reasoning-effort applies to Codex and DeepSeek. See --help for compiled providers.\n"
                  "--requests limits main, summary and child dispatches and HTTP attempts. No automatic retries.\n"
                  MU_RUN_HELP
                  "Summaries use the same provider and model without tools.\n"
                  "Memory is volatile by default. Write and exec flags enable per-action terminal prompts. "
                  "Noninteractive actions are denied. --allow-read also authorizes loading and sending workspace-root "
                  "AGENTS.md (up to 16384 bytes) at task start.\n");
        return 2;
    }
    if (*cancel) return 130;
    if (cli.describe) return describe(&cli);
    cli.task.receipt = &receipt;
    config.host = mu_task_host_config(options->steps);
    if (cli.memory.mode == MU_MEMORY_DECISION || cli.memory.mode == MU_MEMORY_CHECKPOINT) {
        if (mu_local_decision_init(&decision, options->text) != MU_OK) {
            (void)say(stderr, "Cannot bind decision memory to this task.\n");
            return 1;
        }
        cli.task.scope.evidence = &decision.evidence;
        mu_task_decision_config(&config, &decision.memory);
    }
    approval.scope = options->scope;
    approval.input = stdin; approval.output = stderr; approval.cancel = cancel; approval.timeout_ms = 300000;
    selection = (mu_provider_options_t){options->provider, options->model, options->plan ? mu_task_plan_policy() : mu_task_policy(&cli.memory),
        options->requests, (uint32_t)options->max_tokens, options->effort, NULL, NULL};
    provider = mu_provider_open(&selection, &adapter, &error);
    if (provider == NULL) { (void)say(stderr, error); (void)say(stderr, "\n"); goto done; }
    config.host.cancel = (mu_cancel_t){ cancelled, &approval };
    config.host.authorize_request = authorize_run;
    config.host.authorization_context = &approval;
    config.policy = mu_summary_policy(&cli.memory);
    config.model_requests = options->requests;
    context_result = mu_task_open(options, &config.host, &task, &error);
    if (context_result != MU_CONTEXT_OK) {
        (void)say(stderr, error); (void)say(stderr, "\nmodel_http_attempts=0; workspace context not loaded\n");
        if (context_result == MU_CONTEXT_CANCELLED) result = 130;
        goto done;
    }
    context = mu_task_context(task);
    (void)snprintf(line, sizeof(line), "workspace_rules=%s source=workspace-root/AGENTS.md bytes=%zu\n",
                   context->rules_present ? "loaded" : "absent", context->rules_bytes);
    if (!say(stderr, line) || (*mu_task_warnings(task) && !say(stderr, mu_task_warnings(task)))) goto done;
    approval.scope.jobs = mu_task_jobs(task);
    approval.scope.mcp = mu_task_mcp(task);
#ifdef MU_WITH_STORE
    if (cli.directory) {
        mu_changes_bind(mu_task_changes(task), &receipt, options->snapshots);
        if (mu_store_open_checked(cli.directory, options->workspace, &context->workspace_id, !cli.parent, &store) ||
            (cli.parent && mu_cli_handoff(store, cli.parent, context)) ||
            mu_store_fund(store, cli.parent, options->requests, &receipt)) {
            if (receipt.live) (void)say(stderr, "Inspect orphaned jobs before mu memory resources DIR LATEST_RUN --reconciled\n");
            (void)say(stderr, "Store or handoff refused. Check scope, private directory, lock, latest run and capacity. No inference sent.\n");
            goto done;
        }
        if (receipt.planning && !options->plan) {
            (void)say(stderr, "Read-only plan. Continue with --plan or start a separate task. No inference sent.\n");
            goto done;
        }
        if (options->plan) {
            if (receipt.planning == SIZE_MAX) goto done;
            ++receipt.planning;
        }
        if (cli.parent) mu_changes_resume(mu_task_changes(task), &receipt);
    }
#endif
    if (options->parallel) {
        if (!receipt.budget.granted) receipt.budget.granted = options->requests;
        cli.task.scope.changes = mu_task_changes(task);
        approval.scope.delegate = mu_agents_open(options,&context->workspace_id,mu_agent_provider_open,mu_cli_confirm_agent,&error);
        if (!approval.scope.delegate || mu_task_attach_agents(task,approval.scope.delegate)) {
            (void)say(stderr, "Cannot bind child tasks. No inference sent.\n"); goto done;
        }
    }
    error = cli.track ? mu_changes_track(mu_task_changes(task), cli.track) : NULL;
    if (!error && cli.actual) {
        error = cli.check_feedback ?
            mu_changes_select_feedback(mu_task_changes(task), cli.actual, cli.reference) :
            mu_changes_select(mu_task_changes(task), cli.actual, cli.reference);
    }
    if (error) {
        (void)say(stderr, error); (void)say(stderr, "\n"); goto done;
    }
    if (cli.memory.mode == MU_MEMORY_SUMMARY || cli.memory.mode == MU_MEMORY_ADAPTIVE) {
        selection.instructions = mu_session_summary_instructions();
        summary_provider = mu_provider_open(&selection, &summary_adapter, &error);
        if (summary_provider == NULL) { (void)say(stderr, error); (void)say(stderr, "\n"); goto done; }
        config.summary_bytes = SUMMARY_CAP;
        config.summary_input_bytes = SUMMARY_INPUT_CAP;
        config.json_workspace_bytes = SUMMARY_JSON_CAP;
    }
    if (approval.scope.mcp) {
#ifdef MU_WITH_STORE
        mu_store_pending_t pending;
        if (store && (mu_store_pending(store, &pending) || pending.run)) {
            (void)review_notice(store); goto done;
        }
#endif
        if (mu_cli_confirm_service(&approval, mu_mcp_command(approval.scope.mcp)) != MU_HOST_AUTH_ALLOW) {
            (void)say(stderr, "MCP launch not confirmed. No inference sent.\n");
            if (*cancel) result = 130;
            goto done;
        }
        receipt.live = 1;
        (void)snprintf(receipt.resources, sizeof(receipt.resources), "MCP startup pending\n");
    }
#ifdef MU_WITH_STORE
    if (cli.recall) {
        if (mu_store_open_checked(cli.recall, options->workspace, &context->workspace_id, 0, &store) ||
            mu_cli_recall(store, cli.key, cli.version, context)) {
            (void)say(stderr, "Required knowledge unavailable. Check scope, lock, key, version and expiry. No inference sent.\n");
            goto done;
        }
    } else if (cli.directory) {
        if (mu_store_start_classified(store, cli.parent, options->text, mu_local_is_reader, &journal, &run_id)) {
            (void)say(stderr, "Store or handoff refused. Check scope, private directory, lock, latest run and capacity. No inference sent.\n");
            goto done;
        }
        config.host.journal = &journal;
        (void)snprintf(line, sizeof(line), "store_run=%zu parent=%zu\n", run_id, cli.parent);
        if (!say(stderr, line)) goto done;
    }
#endif
    if (approval.scope.mcp) {
        char info[8192];
        mu_changes_untracked(mu_task_changes(task));
        error = mu_mcp_start(approval.scope.mcp, &config.host.cancel);
        if (!error) error = mu_mcp_show(approval.scope.mcp, 0, info, sizeof(info));
        if (!error && !say(stderr, info)) error = "Cannot display MCP discovery";
        if (error) {
            (void)say(stderr, error); (void)say(stderr, "\nMCP unavailable. No inference sent.\n");
            if (mu_mcp_stop(approval.scope.mcp)) report_incomplete = 1;
        }
        if (mu_mcp_record(approval.scope.mcp, &receipt) || mu_jobs_record(mu_task_jobs(task), &receipt))
            report_incomplete = 1;
#ifdef MU_WITH_STORE
        if (store && mu_store_checkpoint(store)) report_incomplete = 1;
#endif
        if (report_incomplete) (void)say(stderr, "Check MCP cleanup and task receipt.\n");
        if (*cancel) result = 130;
        if (report_incomplete || error) goto done;
    }
    previous_http = receipt.budget.http;
    rc = mu_task_run(task, &config, &adapter, summary_provider ? &summary_adapter : NULL, &session);
    child_http = receipt.budget.http - previous_http;
    if (approval.scope.delegate) {
        const char *children = mu_agents_report(approval.scope.delegate);
        if (children && (!say(stderr, "Child batch (unverified)\n") || !say(stderr,children) || !say(stderr,"\n")))
            report_incomplete = 1;
    }
    if (mu_task_jobs(task) || approval.scope.mcp) {
        if (mu_mcp_stop(approval.scope.mcp)) report_incomplete = 1;
        if (mu_jobs_stop_all(mu_task_jobs(task))) report_incomplete = 1;
        if (mu_mcp_record(approval.scope.mcp, &receipt)) report_incomplete = 1;
        if (mu_jobs_record(mu_task_jobs(task), &receipt) || !say(stderr, receipt.resources)) report_incomplete = 1;
    }
    if (mu_task_changes(task) && !*cancel) {
        mu_report_status_t status = {0};
        char *local = malloc(MU_CONTEXT_ATTACHMENT_CAP);
        if (cli.actual && mu_changes_check(mu_task_changes(task), cli.actual, cli.reference) != MU_CHECK_PASS)
            report_incomplete = 1;
        error = local ? mu_changes_report(mu_task_changes(task), NULL, cli.diff, local, MU_CONTEXT_ATTACHMENT_CAP, &status) :
            "Cannot allocate change report";
        if (status.incomplete) report_incomplete = 1;
        if (error || !say(stderr, local)) {
            (void)say(stderr, error ? error : "Cannot display report"); (void)say(stderr, "\n");
            report_incomplete = 1;
        }
        free(local);
    }
    if (cli.directory || approval.scope.delegate) {
        size_t calls = mu_provider_report(provider).attempts;
        if (summary_provider) calls += mu_provider_report(summary_provider).attempts;
        if (calls <= SIZE_MAX - receipt.budget.http) receipt.budget.http += calls;
        else report_incomplete = 1;
        (void)snprintf(line, sizeof(line), "task_granted=%zu charged=%zu reserved=%zu remaining=%zu known_http=%zu\n",
            receipt.budget.granted, receipt.budget.charged, receipt.budget.held, mu_budget_left(receipt.budget), receipt.budget.http);
        if (!say(stderr, line)) report_incomplete = 1;
    }
#ifdef MU_WITH_STORE
    if (cli.directory && (rc != MU_OK || mu_store_finish(store, &session))) {
        (void)snprintf(line, sizeof(line), "Journal finalization incomplete for run=%zu. Check mu memory inspect DIR before proceeding.\n", run_id);
        (void)say(stderr, line);
        if (session.error == MU_SESSION_OK) session.error = MU_SESSION_ARCHIVE;
    }
    if (cli.directory && options->snapshots && receipt.gap &&
        !say(stderr, "Snapshot coverage unavailable. The task receipt holds at most 1 MiB.\n")) report_incomplete = 1;
    if (cli.directory && (rc != MU_OK || !review_notice(store))) {
        (void)snprintf(line, sizeof(line),
            "Review diagnostic unavailable for run=%zu last_request=%zu. Pending state unknown. Check mu memory inspect DIR.\n",
            run_id, run->request_id);
        (void)say(stderr, line);
        report_incomplete = 1;
    }
    if (cli.directory && run->archived_records) {
        (void)snprintf(line, sizeof(line), "archived_records=%zu trace=hot_suffix_only\n", run->archived_records);
        if (!say(stderr, line)) goto done;
    }
#endif
    report = mu_provider_report(provider);
    http_attempts = report.attempts + child_http;
    if (approval.scope.delegate) {
        (void)snprintf(line, sizeof(line), "child_http_attempts=%zu\n",child_http);
        if (!say(stderr,line)) goto done;
    }
    if (summary_provider != NULL) {
        mu_provider_report_t auxiliary = mu_provider_report(summary_provider);
        (void)snprintf(line, sizeof(line), "summary_http_attempts=%zu summary_last_http_status=%ld summary_has_finish=%d summary_finish=%d summary_host_error=%d\n",
                       auxiliary.attempts, auxiliary.status, session.summary_has_finish,
                       session.summary_has_finish ? (int)session.summary_finish : -1, (int)session.summary_error);
        if (!say(stderr, line)) goto done;
        /* Each adapter performs at most one HTTP attempt per budgeted dispatch. */
        http_attempts += auxiliary.attempts;
    }
    (void)snprintf(line, sizeof(line), "model_http_attempts=%zu main_http_attempts=%zu main_last_http_status=%ld host_api=%d\n",
                   http_attempts, report.attempts, report.status, (int)rc);
    if (!say(stderr, line) || rc != MU_OK) goto done;
    (void)snprintf(line, sizeof(line), "memory=%s generation=%zu main_dispatches=%zu summary_dispatches=%zu memory_error=%s\n",
                   cli.mode, run->context_generation, session.main_dispatches, session.summary_dispatches, memory_error(session.error));
    if (!say(stderr, line) || !session.has_main) goto done;
    if (session.rejected_index_bytes) {
        (void)snprintf(line, sizeof(line), "rejected_index_bytes=%zu summary_limit_bytes=%zu\n",
                       session.rejected_index_bytes, config.summary_bytes);
        if (!say(stderr, line)) goto done;
    }
    if (cli.activity && !mu_activity_visit(run, config.host.journal, activity_line, stderr)) {
        (void)say(stderr, "Activity report incomplete. Inspect recorded outcomes before proceeding.\n");
        report_incomplete = 1;
    }
    /* Diagnostic logs expose metadata, not native reasoning, credentials, task
     * text, arguments or file contents. Approval prompts separately display the
     * action parameters on an interactive terminal; stdout carries final text.
     */
    for (i = 0; i < run->context.count; ++i) {
        const mu_record_t *record = &run->context.records[i];
        if (record->kind == MU_RECORD_DECISION)
            (void)snprintf(line, sizeof(line), "decision request=%zu kind=%d bytes=%zu\n", record->request_id,
                           (int)record->data.decision.kind, record->data.decision.text.size);
        else if (record->kind == MU_RECORD_ACTION)
            (void)snprintf(line, sizeof(line), "proposed model_request=%zu action=%zu\n", record->request_id, record->data.action.id);
        else if (record->kind == MU_RECORD_OBSERVATION)
            (void)snprintf(line, sizeof(line), "observation request=%zu model_request=%zu action=%zu status=%d bytes=%zu\n",
                           record->request_id, record->data.observation.model_request_id, record->data.observation.action_id,
                           (int)record->data.observation.status, record->data.observation.output.size);
        else continue;
        if (!say(stderr, line)) goto done;
    }
    (void)snprintf(line, sizeof(line), "host_kind=%d host_error=%d stage=%d has_finish=%d finish=%d\n",
                   (int)run->kind, (int)run->error, (int)run->stage, run->has_finish, run->has_finish ? (int)run->finish : -1);
    if (!say(stderr, line)) goto done;
    if (options->plan && run->has_finish && run->finish == MU_COMPLETED) {
        mu_plan_t plan = {.revision=1};
        const char *problem = mu_plan_capture(&plan, &run->context);
        if (problem) {
            (void)say(stderr, "Read-only plan did not match the required format. No execution started.\n");
            report_incomplete = 1;
        } else (void)say(stderr, "plan=read_only execution=not_started\n");
        mu_plan_clear(&plan);
    }
    if (session.error != MU_SESSION_ARCHIVE && run->context.count) {
        const mu_record_t *last = &run->context.records[run->context.count - 1];
        if (last->kind == MU_RECORD_DECISION && !answer(last->data.decision.text)) goto done;
    }
    if (run->kind == MU_HOST_KERNEL_FINISH && run->has_finish) {
        if (run->finish == MU_COMPLETED && session.error == MU_SESSION_OK && !report_incomplete) result = 0;
        else if (run->finish == MU_CANCELLED) result = 130;
    }
done:
    if (session.unclosed_summary != NULL) {
        result = 1;
        if (summary_adapter.close(session.unclosed_summary) != 0) {
            (void)say(stderr, "Summary cleanup remains incomplete; configuration retained until process exit.\n");
            summary_provider = NULL;
        }
    }
    if (mu_task_close(task) != 0) {
        (void)say(stderr, "Task cleanup remains incomplete; resources and configuration retained until process exit.\n");
        provider = NULL; result = 1;
    }
    if (mu_agents_close(approval.scope.delegate)) {
        (void)say(stderr, "Child cleanup incomplete. Resources retained until exit.\n"); result = 1;
    }
    if (summary_provider != NULL) mu_provider_close(summary_provider);
    mu_provider_close(provider);
#ifdef MU_WITH_STORE
    /* Release the recall lease only after disposing of all task projections. */
    if (mu_store_close(store)) {
        (void)say(stderr, "Store cleanup failed; verify persisted state.\n"); result = 1;
    }
#endif
    if (session.has_main && run->error == MU_HOST_AUTHORIZATION)
        (void)say(stderr, "Authorization I/O failed; the run was stopped.\n");
    if (result == 1) (void)say(stderr, "Task not verified as completed. No automatic retry.\n");
    return result;
}
