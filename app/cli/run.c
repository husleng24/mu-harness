#define _POSIX_C_SOURCE 200809L
#include "run.h"
#include "options.h"
#include "provider.h"
#include "approval.h"
#include "activity.h"
#include "submission.h"
#include "evidence/log.h"
#include "workspace/worktrees.h"
#ifdef MU_WITH_STORE
#include "store/receipt.h"
#include "workspace/changes.h"
#include <sys/stat.h>
#endif
#include "shared/posix_output.h"
#include "shared/text.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int say(FILE *stream, const char *text)
{
    uint64_t now = mu_posix_now_ms();
    return now < UINT64_MAX - 1000 && mu_posix_notice(stream, text, now + 1000, NULL) == MU_POSIX_OK;
}
static int activity_line(void *stream, const char *text) { return say(stream, text); }
static void diagnostic(const char *error)
{
    (void)say(stderr, error);
    (void)say(stderr, "\n");
}
static int review_notice(mu_store_pending_t pending)
{
    char line[512], blocked[64] = "";
    const char *state;
    int n;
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
#ifdef MU_WITH_STORE
int mu_report_command(int argc, char **argv)
{
    struct stat st;
    mu_workspace_id_t id;
    mu_store_t *store = NULL;
    mu_store_pending_t pending;
    mu_receipt_t r = {0};
    mu_changes_t *s;
    char *text, line[256];
    int rc = 1;
    if ((argc != 4 && argc != 5) || strcmp(argv[1], "--workspace") || argv[2][0] != '/' ||
        strcmp(argv[3], "--allow-read")) return 2;
    if (stat(argv[2], &st) || !S_ISDIR(st.st_mode)) return 1;
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    if (mu_store_open_checked(argv[0], argv[2], &id, 0, &store)) return 1;
    s = mu_changes_open(argv[2], &id);
    text = malloc(MU_CONTEXT_ATTACHMENT_CAP);
    mu_changes_bind(s, &r, 1);
    if (s && text && !mu_store_receipt(store, &r) && !mu_store_pending(store, &pending) && review_notice(pending)) {
        const char *error;
        mu_changes_resume(s, &r);
        (void)snprintf(line, sizeof(line), "task_granted=%zu charged=%zu remaining=%zu known_http=%zu "
            "unconfirmed_resources=%zu receipt=%s\n", r.budget.granted, r.budget.charged, mu_budget_left(r.budget),
            r.budget.http, r.live, r.known ? "present" : "unknown");
        error = mu_changes_report(s, argc == 5 ? argv[4] : NULL, 1, text, MU_CONTEXT_ATTACHMENT_CAP, NULL);
        if (error) diagnostic(error);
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
        if (mu_cli_confirm_local(&policy,text) != MU_HOST_AUTH_ALLOW) error = "Worktree operation denied";
        else {
            error = mu_trees_accept(trees,NULL,&fetch,text,MU_CONTEXT_ATTACHMENT_CAP);
            if (error && text[0]) (void)say(stderr,text);
        }
    }
    if (error) diagnostic(error);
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
static int loaded(void *context, int present, size_t bytes, const char *warnings)
{
    char line[256];
    (void)context;
    (void)snprintf(line, sizeof(line), "workspace_rules=%s source=workspace-root/AGENTS.md bytes=%zu\n",
                   present ? "loaded" : "absent", bytes);
    return say(stderr, line) && (!*warnings || say(stderr, warnings));
}
static mu_host_authorization_t launch(void *context, const char *command)
{
    return mu_cli_confirm_service(context, command);
}
static int discovered(void *context, const char *info) { (void)context; return say(stderr, info); }
static size_t attempts(void *owner) { return mu_provider_report(owner).attempts; }

static int deliver(mu_submission_t *s, const mu_approval_t *approval, const char *preview)
{
    char receipt[MU_LOCAL_OUTPUT_CAP + 1u] = "";
    mu_host_authorization_t decision = mu_cli_confirm_local(approval, preview);
    const char *error = decision == MU_HOST_AUTH_ALLOW ? mu_submission_accept(s, receipt, sizeof(receipt)) :
        decision == MU_HOST_AUTH_DENY ? "Delivery denied" : "Delivery confirmation failed";
    if (!error) return say(stderr, "delivery=new_file final_check=PASS\n") ? 0 : 1;
    if (*receipt) {
        /* Even a failed readback can follow successful publication. */
        char *text = malloc(MU_CONTEXT_ATTACHMENT_CAP);
        if (text) {
            mu_text_t line = {text, 0, MU_CONTEXT_ATTACHMENT_CAP, 0};
            mu_text_add(&line, "Delivery receipt (escaped bytes): ");
            mu_text_quote(&line, receipt);
            mu_text_add(&line, "\n");
            if (line.failed || !say(stderr, text)) diagnostic("Receipt display failed. Inspect target.");
            free(text);
        } else diagnostic("Receipt display failed. Inspect target.");
    }
    diagnostic(error);
    diagnostic("Delivery not verified. No automatic rollback.");
    return *approval->cancel ? 130 : 1;
}

/* Only a committed main-model failure belongs to this dispatch. In
 * particular, a preflight failure can leave the previous HTTP status in
 * the provider. A review hint neither retries nor renews a grant. */
static int interruption(const mu_submission_result_t *r, const mu_record_t *last,
                        mu_provider_report_t report, const mu_run_options_t *cli, int shown)
{
    const mu_host_result_t *run = &r->session.main;
    size_t dispatch = r->session.main_dispatches;
    const char *stage = report.failure_code ? report.failure_code(last->data.decision.text) : "unknown";
    int attempted = dispatch && report.attempts == dispatch;
    int no_attempt = dispatch && report.attempts == dispatch - 1;
    int unsent = no_attempt && !strcmp(stage, "unsent");
    int local = unsent || (no_attempt && (!strcmp(stage, "request") ||
                !strcmp(stage, "request_capacity") || !strcmp(stage, "http_budget")));
    int review = (unsent || (attempted && report.status == 500 && !strcmp(stage, "http"))) &&
        shown && r->run && !cli->parent && !r->incomplete && !r->cancelled && !r->archive_error &&
        !r->pending_unknown && !r->pending.run && !r->receipt->live && !r->receipt->budget.held &&
        r->session.error == MU_SESSION_OK && run->kind == MU_HOST_KERNEL_FINISH &&
        run->has_finish && run->finish == MU_MODEL_FAILURE && !run->pending.count;
    char line[512], status[8] = "unknown";
    int n;
    if (attempted && report.status >= 100 && report.status <= 599)
        (void)snprintf(status, sizeof(status), "%ld", report.status);
    n = snprintf(line, sizeof(line),
        "model_interruption run=%zu request=%zu dispatch=%zu stage=%s http=%s status=%s "
        "usage=%s decision=failure actions=none next=%s\n",
        r->run, last->request_id, dispatch, stage, attempted ? "attempted" : local ? "not_sent" : "unknown",
        status, last->data.decision.usage.known ? "reported" : "unknown", review ? "review" : "stop");
    if (n <= 0 || (size_t)n >= sizeof(line) || !say(stderr, line)) return 0;
    if (!r->run)
        return say(stderr, "Stop. No saved Run. Check earlier effects in the workspace before any new task.\n");
    if (!review)
        return say(stderr, "Stop. Inspect the failure and earlier effects with mu memory inspect DIR. Do not replay actions.\n");
    n = snprintf(line, sizeof(line),
        "Check mu memory inspect DIR, current files, rules and possible charges. Do not repeat earlier actions.\n"
        "Only after confirming effects and fresh permission, use the same workspace and "
        "--store DIR --handoff %zu --requests N (adds N).\n%s", r->run,
        cli->task.check_fd ? "Rebind a fresh --check-fd N for isolated checks. --allow-exec alone runs Bash locally.\n" : "");
    return n > 0 && (size_t)n < sizeof(line) && say(stderr, line);
}

/* Show metadata, not private reasoning, task text, arguments or file contents.
 * Local reports, action previews and the final answer have separate channels. */
static int show_run(const mu_run_options_t *cli, const mu_submission_result_t *r,
                    const mu_provider_t *provider, const mu_provider_t *summary,
                    const volatile sig_atomic_t *cancel)
{
    const mu_session_result_t *session = &r->session;
    const mu_host_result_t *run = &session->main;
    mu_provider_report_t report = mu_provider_report(provider);
    char line[256];
    size_t i;
    int shown = 1;
    if (r->run) {
        (void)snprintf(line, sizeof(line), "store_run=%zu parent=%zu\n", r->run, cli->parent);
        if (!say(stderr, line)) shown = 0;
    }
    if (r->children && (!say(stderr, "Child batch (unverified)\n") || !say(stderr,r->children) || !say(stderr,"\n"))) shown = 0;
    if (r->settlement) diagnostic(r->settlement);
    if (r->check_error) diagnostic(r->check_error);
    if ((mu_jobs_background(r->scope.jobs) || r->scope.mcp) && !say(stderr, r->receipt->resources)) shown = 0;
    if (r->report && !say(stderr, r->report)) { diagnostic("Cannot display report"); shown = 0; }
    if (r->run || r->scope.delegate) {
        mu_budget_t b = r->receipt->budget;
        (void)snprintf(line, sizeof(line), "task_granted=%zu charged=%zu reserved=%zu remaining=%zu known_http=%zu\n",
            b.granted, b.charged, b.held, mu_budget_left(b), b.http);
        if (!say(stderr, line)) shown = 0;
    }
    if (r->archive_error) {
        (void)snprintf(line, sizeof(line), "Journal finalization incomplete for run=%zu. Check mu memory inspect DIR before proceeding.\n", r->run);
        (void)say(stderr, line);
    }
    if (r->run && cli->task.snapshots && r->receipt->gap &&
        !say(stderr, "Snapshot coverage unavailable. The task receipt holds at most 1 MiB.\n")) shown = 0;
    if (r->pending_unknown || !review_notice(r->pending)) {
        (void)snprintf(line, sizeof(line),
            "Review diagnostic unavailable for run=%zu last_request=%zu. Pending state unknown. Check mu memory inspect DIR.\n",
            r->run, run->request_id);
        (void)say(stderr, line);
        shown = 0;
    }
    if (run->archived_records) {
        (void)snprintf(line, sizeof(line), "archived_records=%zu trace=hot_suffix_only\n", run->archived_records);
        if (!say(stderr, line)) shown = 0;
    }
    if (r->scope.delegate) {
        (void)snprintf(line, sizeof(line), "child_http_attempts=%zu\n", r->child_http);
        if (!say(stderr,line)) shown = 0;
    }
    if (summary) {
        mu_provider_report_t auxiliary = mu_provider_report(summary);
        (void)snprintf(line, sizeof(line), "summary_http_attempts=%zu summary_last_http_status=%ld summary_has_finish=%d summary_finish=%d summary_host_error=%d\n",
                       auxiliary.attempts, auxiliary.status, session->summary_has_finish,
                       session->summary_has_finish ? (int)session->summary_finish : -1, (int)session->summary_error);
        if (!say(stderr, line)) shown = 0;
    }
    (void)snprintf(line, sizeof(line), "model_http_attempts=%zu main_http_attempts=%zu main_last_http_status=%ld host_api=%d\n",
                   r->http, report.attempts, report.status, (int)r->api);
    if (!say(stderr, line) || r->api != MU_OK) return 0;
    (void)snprintf(line, sizeof(line), "memory=%s generation=%zu main_dispatches=%zu summary_dispatches=%zu memory_error=%s\n",
                   cli->mode, run->context_generation, session->main_dispatches, session->summary_dispatches, memory_error(session->error));
    if (!say(stderr, line) || !session->has_main) return 0;
    if (session->rejected_index_bytes) {
        (void)snprintf(line, sizeof(line), "rejected_index_bytes=%zu summary_limit_bytes=%zu\n",
                       session->rejected_index_bytes, r->summary_limit);
        if (!say(stderr, line)) shown = 0;
    }
    if (cli->activity && !mu_activity_visit(run, r->journal, activity_line, stderr)) {
        diagnostic("Activity report incomplete. Inspect recorded outcomes before proceeding.");
        shown = 0;
    }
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
        if (!say(stderr, line)) return 0;
    }
    (void)snprintf(line, sizeof(line), "host_kind=%d host_error=%d stage=%d has_finish=%d finish=%d\n",
                   (int)run->kind, (int)run->error, (int)run->stage, run->has_finish, run->has_finish ? (int)run->finish : -1);
    if (!say(stderr, line)) return 0;
    if (cli->task.plan && r->ready && !say(stderr, "plan=read_only execution=not_started\n")) shown = 0;
    if (run->context.count) {
        const mu_record_t *last = &run->context.records[run->context.count - 1];
        if (last->kind == MU_RECORD_DECISION) {
            if (last->data.decision.kind == MU_DECISION_FAILURE &&
                !interruption(r, last, report, cli, shown && !*cancel)) return 0;
            if (!r->archive_error && session->error != MU_SESSION_ARCHIVE && !answer(last->data.decision.text)) return 0;
        }
    }
    if (run->error == MU_HOST_AUTHORIZATION) diagnostic("Authorization I/O failed; the run was stopped.");
    return shown;
}

int mu_run_command(int argc, char **argv, const volatile sig_atomic_t *cancel)
{
    mu_run_options_t cli;
    mu_approval_t approval = {.input=stdin, .output=stderr, .cancel=cancel, .timeout_ms=300000};
    mu_submission_policy_t policy = {.context=&approval, .cancel={cancelled,&approval}, .authorize=authorize_run,
        .child=mu_agent_provider_open, .review_child=mu_cli_confirm_agent, .loaded=loaded, .launch=launch, .discovered=discovered};
    mu_submission_t *task = NULL;
    const mu_submission_result_t *r;
    mu_agent_model_t model = {.attempts=attempts}, summary = {.attempts=attempts};
    mu_provider_options_t selection;
    const char *error;
    int result = 1;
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
    /* Reject unavailable providers before touching the selected workspace or
     * journal. Opening a provider does not prepare or dispatch a model. */
    selection = (mu_provider_options_t){cli.task.provider, cli.task.model, mu_submission_instructions(&cli),
        cli.task.requests, (uint32_t)cli.task.max_tokens, cli.task.effort, NULL, NULL};
    model.owner = mu_provider_open(&selection, &model.adapter, &error);
    if (!model.owner) { diagnostic(error); goto done; }
    error = mu_submission_open(&cli, &policy, &task);
    r = task ? mu_submission_result(task) : NULL;
    if (error) {
        diagnostic(error);
        diagnostic("model_http_attempts=0; task preparation failed");
        if (r && r->receipt && r->receipt->live) diagnostic("Inspect orphaned jobs before mu memory resources DIR LATEST_RUN --reconciled");
        if (r) (void)review_notice(r->pending);
        if (r && r->cancelled) result = 130;
        goto done;
    }
    approval.scope = r->scope;
    approval.isolated_output = r->isolated_output;
    approval.supervised = cli.task.check_fd != 0;
    if (r->summary_instructions) {
        selection.instructions = r->summary_instructions;
        summary.owner = mu_provider_open(&selection, &summary.adapter, &error);
        if (!summary.owner) { diagnostic(error); goto done; }
    }
    error = mu_submission_run(task, &model, summary.owner ? &summary : NULL);
    r = mu_submission_result(task);
    if (error) {
        diagnostic(error);
        if (r->settlement) diagnostic(r->settlement);
        if (r->scope.mcp) diagnostic("MCP unavailable. No inference sent.");
        if (r->cancelled) result = 130;
    } else if (show_run(&cli, r, model.owner, summary.owner, cancel)) {
        if (r->cancelled || (r->isolated_output && *cancel)) {
            if (r->session.main.has_finish && r->session.main.finish == MU_COMPLETED)
                diagnostic("Finalization cancelled; required checks or reports may be missing.");
            result = 130;
        } else if (r->ready) {
            if (r->preview) result = deliver(task, &approval, r->preview);
            else if (!r->isolated_output || say(stderr, "candidate_inputs=unchanged delivery=not_requested\n")) result = 0;
        }
    }
done:
    error = mu_submission_close(&task);
    if (error) { diagnostic(error); result = 1; }
    if (!task) {
        if (summary.owner) mu_provider_close(summary.owner);
        if (model.owner) mu_provider_close(model.owner);
    } else diagnostic("Resources and configuration retained until process exit.");
    if (result == 1) diagnostic("Task not verified as completed. No automatic retry.");
    return result;
}
