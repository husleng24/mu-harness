#ifndef MU_TASK_H
#define MU_TASK_H
#include "mu_session.h"
#include "context.h"
#include "plan.h"
#include "tools/local_tools.h"
#include "shared/receipt.h"
#include <stdint.h>
/** @file task.h
 * @brief Shared single-task assembly and bounded resource ownership for CLI/TUI.
 */
#define MU_TASK_RECORDS 128u /**< Record slots per history block, including pending diagnostics. */
#define MU_TASK_BYTES 524288u /**< Public payload bytes per history block. */
#define MU_TASK_ACTION_BYTES 65536u /**< Per-batch action payload bytes. */
#define MU_TASK_ACTIONS 8u /**< Maximum proposals in one application batch. */
/** Effective application options; strings borrow their frontend owner or argv. */
typedef struct {
    const char *provider; /**< Explicit service selection; defaults to codex, no fallback. */
    const char *model; /**< Optional during parsing; required for a production provider. */
    const char *workspace; /**< Selection; resolve absolute path and obtain read consent before task open. */
    const mu_workspace_id_t *workspace_id; /**< Optional reviewed root identity. Borrow unchanged through close. */
    const char *text; /**< Optional draft during parsing; required before task open. */
    const char *skill; /**< Optional one-shot skill selection, only from enabled roots. */
    const char *effort; /**< Optional provider-specific reasoning setting. */
    size_t requests; /**< HTTP attempts per provider owner, not kernel steps. */
    size_t steps; /**< External requests per kernel run. */
    size_t max_tokens; /**< Optional provider token bound; zero uses its default. */
    uint64_t command_timeout_ms; /**< Positive process deadline in milliseconds. */
    mu_local_scope_t scope; /**< Optional tools for this task, never persisted. */
    int allow_read; /**< Frontend read/rule-send consent; not persisted in settings. */
    int capture; /**< Request an owned one-shot change report; conversations supply their own. */
    int snapshots; /**< Explicit local file snapshot storage consent for this invocation. */
    int plan; /**< Read-only planning, no process, service or delegation capability. */
    const mu_plan_t *approved; /**< Frozen guidance only. Borrow through the final session close. */
    const char *mcp_config; /**< Explicit startup JSON, borrowed. No launch during task creation. */
    const char *worktrees; /**< Private external batch directory. Allows Git inspection for write-mode proposals. */
    const char *include_path; /**< Optional relative text file to preview and seed into each approved checkout. */
    int parallel; /**< Zero disables delegation. Otherwise one or two worker slots. */
    int jobs; /**< Enable task process tools, with exec consent and per-operation approval. */
    mu_receipt_t *receipt; /**< Borrowed root task state, serialized through the active Run. */
    void *meter; /**< Provider instance for measuring HTTP calls after a turn. */
    size_t (*attempts)(void *meter); /**< Optional, cumulative count on this instance only. */
} mu_task_options_t;
/** Public history allocation limits, not native protocol or model token capacity. */
typedef struct {
    size_t records; /**< Record slots, including pending diagnostics. */
    size_t bytes; /**< Payload bytes, including pending diagnostics. */
} mu_task_capacity_t;
/** Describe the same bounded public history allocation used by task creation.
 * @param[in] steps Kernel step allowance; even SIZE_MAX is bounded safely.
 * @param[in] evidence Nonzero for a one-shot task with historical lookup.
 * Use zero for append-only conversations and one-shot tasks without lookup.
 * @return Allocation limits. Does not allocate, perform I/O or validate a model.
 */
mu_task_capacity_t mu_task_capacity(size_t steps, int evidence);
/** @return Shared defaults; no request allowance, workspace, task, model or permissions. */
mu_task_options_t mu_task_options_defaults(void);
/** Apply explicit arguments to initialized defaults without I/O. Missing model,
 * workspace and read consent are allowed for interactive onboarding. -C aliases
 * --workspace; a relative path must be resolved by the interactive frontend.
 * Changing provider without --model clears an inherited model. Output is
 * unchanged on failure; explicit strings borrow argv. Does not authorize I/O.
 * @return Nonzero on valid syntax and option combinations.
 */
int mu_task_options_overlay(int argc, char **argv, mu_task_options_t *options);
/** Local preview requested at workbench startup. No submission intent. */
typedef struct {
    int picker; /**< --resume without an ID lists saved sessions. */
    int preview; /**< -c/--continue or --resume ID. */
    size_t session; /**< Zero selects the last accepted USER in this workspace. */
} mu_task_start_t;
/** Like mu_task_options_overlay plus optional workbench history selection.
 * Store-free builds reject selection flags. Both outputs are unchanged on
 * failure. The initial draft is always text, even when it resembles a flag. */
int mu_task_options_start(int argc, char **argv, mu_task_options_t *options, mu_task_start_t *start);
/** CLI-only extensions. No interactive settings or ambient grants are consulted. */
typedef struct {
    mu_task_options_t task; /**< Common task options; strings borrow argv or static defaults. */
    mu_memory_options_t memory; /**< One-task context policy and complete-group limits. */
    const char *mode; /**< Name of the selected policy for diagnostics. */
    const char *directory; /**< Explicit journal directory, or NULL. */
    size_t parent; /**< Handoff source; zero for a fresh task. */
    const char *recall; /**< Explicit read-only knowledge directory, or NULL. */
    const char *key; /**< Required for recall only. */
    const char *version; /**< Exact recall version, not an inferred fallback. */
    int describe; /**< Describe parsed configuration only; never open task resources. */
    int activity; /**< Explicitly list operation metadata and observed file change paths on stderr. */
    int diff; /**< Include local text changes on stderr. */
    const char *track; /**< Optional selected baseline path before the first action. */
    const char *actual, *reference; /**< Optional authorized result and pinned reference paths. */
    int check_feedback; /**< Share snapshot verdicts for approved file operations on actual. */
} mu_run_options_t;
/** Parse a one-shot command without I/O. Requires absolute workspace, --allow-read,
 * model, task and explicit --requests shared by main and summary dispatches.
 * Omitted --memory selects decision. Decision retains two complete groups
 * unless --memory-keep-groups specifies a positive count. It has no trigger.
 * Checkpoint requires explicit trigger > keep >= 1 and uses no auxiliary model.
 * CLI request and step limits accept positive size_t, not the TUI settings range.
 * @return Nonzero on success; output is unchanged on failure.
 */
int mu_task_options_parse(int argc, char **argv, mu_run_options_t *out);
/** Return an exact read-only configuration for planning. Keeps only
 * authorized reads, search, skills, local reports and the shared budget. */
void mu_task_restrict_plan(mu_task_options_t *options);
/** Static policy for a read-only plan, with its result schema. */
const char *mu_task_plan_policy(void);
/** @param[in] memory One-shot context options, or NULL for an append-only conversation.
 * @return Static trusted application instructions, never workspace rules.
 */
const char *mu_task_policy(const mu_memory_options_t *memory);
/** @return Static instructions for one explicitly assigned child. */
const char *mu_task_child_policy(void);
/** @return Static workbench instructions for in-turn user updates, optional
 * command reports, accepted plan and any initial historical attachment.
 * No payloads or retained inputs. */
const char *mu_task_turn_policy(mu_turn_input_t first, int executing_plan);
/** @return Zero-initialized policy with existing application execution limits. */
mu_host_config_t mu_task_host_config(size_t steps);
/** Bind an exclusive decision descriptor and set the one-shot view, history
 * and encoding bounds, using the already configured host step allowance.
 * Does not set the memory policy, tool scope or any execution budget.
 * @param[in,out] session Non-NULL configuration before session startup.
 * @param[in,out] memory Initialized descriptor, borrowed until session cleanup.
 * Only its optional detail limit is changed. */
void mu_task_decision_config(mu_session_config_t *session, mu_decision_memory_t *memory);
/** Allocate a single history block and kernel storage for a conversation.
 * @param[out] storage Zero-initialized owner, still empty on failure.
 * @param[in] kernel Host kernel limits, borrowed for this call only.
 * @return Nonzero on success; release with mu_task_storage_close after all borrows end.
 */
int mu_task_storage_init(mu_host_storage_t *storage, const mu_config_t *kernel);
/** Release an exclusively owned application pool (possibly empty) and reset it. */
void mu_task_storage_close(mu_host_storage_t *storage);
/** Opaque, single-use task owner; calls on it must be serialized. */
typedef struct mu_task mu_task_t;
/** Load root rules, assemble tools and allocate bounded caller storage. No model
 * or tool adapter is opened yet. Options/policy callback state and their strings
 * must remain immutable/live until close, except policy callback state is borrowed
 * only through construction and synchronous run. Cleanup never calls policy.
 * Without allow_read, return MU_CONTEXT_ERROR before reading rules.
 * The write/exec flags select advertised tools. When either is enabled both
 * kinds remain registered for validation. An authorization callback must
 * independently enforce this scope and obtain consent before each effect.
 * Snapshot metadata is available on success.
 * @param[in] options Non-NULL immutable selection, valid workspace and task text.
 * @param[in] config Initialized Host policy with empty user_attachment. Copied, callback state borrowed.
 * @param[out] task Non-NULL empty owner slot; remains NULL on failure.
 * @param[out] error Static, content-free diagnostic, NULL on success.
 * @return Context outcome; no resources are retained on failure.
 */
mu_context_result_t mu_task_open(const mu_task_options_t *options,
    const mu_host_config_t *config, mu_task_t **task, const char **error);
/** Assemble a conversation turn for mu_task_run_session only. Same contract as
 * mu_task_open except the Host session already owns its storage binding, so
 * this task neither allocates nor borrows a history pool at open. The turn
 * supplies the task instead of options->text. Its strings are copied at open.
 * Keep any validated PNG immutable through mu_task_run_session. The turn
 * exclusively supplies the private payload to the Host.
 */
mu_context_result_t mu_task_open_turn(const mu_task_options_t *options, mu_turn_input_t turn,
    const mu_host_config_t *config, mu_task_t **task, const char **error);
/** @return Borrowed context until close. Only explicit CLI handoff/recall may
 * replace the initial input, and only before running the task.
 */
mu_task_context_t *mu_task_context(mu_task_t *task);
/** Borrow the optional one-shot change report until successful task close. */
mu_changes_t *mu_task_changes(mu_task_t *task);
/** Return escaped local skill warnings for this Run. Borrow through close. */
const char *mu_task_warnings(mu_task_t *task);
/** Borrow the optional CLI-owned process service until task close. */
mu_jobs_t *mu_task_jobs(mu_task_t *task);
/** Borrow the CLI's optional configured service until task close. Discovery
 * must complete before Run. No discovery or refresh during a Run. */
mu_mcp_t *mu_task_mcp(mu_task_t *task);
/** Bind an optional queue after the one-shot workspace and durable budget
 * have been loaded. The queue outlives the Run. Return zero on success. */
int mu_task_attach_agents(mu_task_t *task, mu_delegation_t *queue);
/** Run once with the single-task Memory coordinator and the Host policy used
 * at open (a journal may be attached before dispatch). Model configuration must
 * outlive cleanup. The task owns retained main model/tool cleanup; the caller
 * owns any unclosed_summary in the result. History borrows task storage.
 * @return mu_session_run status; reuse or passing a conversation turn returns
 * MU_INVALID_STATE without dispatch.
 */
mu_result_t mu_task_run(mu_task_t *task, const mu_session_config_t *config,
    const mu_model_adapter_t *model, const mu_model_adapter_t *summary, mu_session_result_t *result);
/** Execute a turn from mu_task_open_turn once. Callback state is borrowed only
 * through this call. The task owns retained tool cleanup; the session owns the
 * model and backs result record views until the next turn or session close.
 * @return Host session status; result is set only on MU_OK. Reuse or passing
 * a one-shot task returns MU_INVALID_STATE without dispatch.
 */
mu_result_t mu_task_run_session(mu_task_t *task, mu_host_session_t *session, mu_host_result_t *result);
/** Retry only retained cleanup handles, then release all task memory. Does not
 * replay work. NULL succeeds. Nonzero retains the entire task and all external
 * configuration borrows for a later explicit close; caller must not resume it.
 * @return Zero on success (owner invalidated), nonzero on incomplete cleanup.
 */
int mu_task_close(mu_task_t *task);
#endif
