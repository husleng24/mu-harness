#ifndef MU_TASK_H
#define MU_TASK_H
#include "mu_session.h"
#include "context.h"
#include <stdint.h>
/** @file task.h
 * @brief Shared single-task assembly and bounded resource ownership for CLI/TUI.
 */
#define MU_TASK_RECORDS 128u /**< Per-run record slots, including pending diagnostics. */
#define MU_TASK_BYTES 524288u /**< Per-run public payload bytes. */
#define MU_TASK_ACTION_BYTES 65536u /**< Per-batch action payload bytes. */
/** Effective application options; strings borrow their frontend owner or argv. */
typedef struct {
    const char *provider; /**< Explicit service selection; defaults to codex, no fallback. */
    const char *model; /**< Optional during parsing; required for a production provider. */
    const char *workspace; /**< Selection; resolve absolute path and obtain read consent before task open. */
    const char *text; /**< Optional draft during parsing; required before task open. */
    const char *effort; /**< Optional provider-specific reasoning setting. */
    size_t requests; /**< HTTP attempts per provider owner, not kernel steps. */
    size_t steps; /**< External requests per kernel run. */
    size_t max_tokens; /**< Optional provider token bound; zero uses its default. */
    uint64_t command_timeout_ms; /**< Positive process deadline in milliseconds. */
    int allow_write; /**< Enable write/edit approval, never grant it automatically. */
    int allow_exec; /**< Enable process approval, never grant it automatically. */
    int allow_read; /**< Frontend read/rule-send consent; not persisted in settings. */
} mu_task_options_t;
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
} mu_run_options_t;
/** Parse a one-shot command without I/O. Requires absolute workspace, --allow-read,
 * model, task and explicit --requests shared by main and summary dispatches.
 * CLI request and step limits accept positive size_t, not the TUI settings range.
 * @return Nonzero on success; output is unchanged on failure.
 */
int mu_task_options_parse(int argc, char **argv, mu_run_options_t *out);
/** @param[in] memory One-shot context options, or NULL for an append-only conversation.
 * @return Static trusted application instructions, never workspace rules.
 */
const char *mu_task_policy(const mu_memory_options_t *memory);
/** @return Zero-initialized policy with existing application execution limits. */
mu_host_config_t mu_task_host_config(size_t steps);
/** Opaque, single-use task owner; calls on it must be serialized. */
typedef struct mu_task mu_task_t;
/** Load root rules, assemble tools and allocate bounded caller storage. No model
 * or tool adapter is opened yet. Options/policy callback state and their strings
 * must remain immutable/live until close, except policy callback state is borrowed
 * only through construction and synchronous run. Cleanup never calls policy.
 * Snapshot metadata is available on success.
 * @param[in] options Non-NULL immutable selection, valid workspace and task text.
 * @param[in] config Non-NULL initialized Host policy; copied, callback state borrowed.
 * @param[out] task Non-NULL empty owner slot; remains NULL on failure.
 * @param[out] error Static, content-free diagnostic, NULL on success.
 * @return Context outcome; no resources are retained on failure.
 */
mu_context_result_t mu_task_open(const mu_task_options_t *options,
    const mu_host_config_t *config, mu_task_t **task, const char **error);
/** Assemble a task while borrowing caller-funded storage instead of allocating it.
 * Same construction contract as mu_task_open; storage and backing areas must
 * remain live through close and all returned views. Used by the session owner;
 * it must supply the same storage bound to its Host session. Never frees storage.
 */
mu_context_result_t mu_task_open_with_storage(const mu_task_options_t *options,
    const mu_host_config_t *config, const mu_host_storage_t *storage, mu_task_t **task, const char **error);
/** @return Borrowed context until close. Only explicit CLI handoff/recall may
 * replace the initial input, and only before running the task.
 */
mu_task_context_t *mu_task_context(mu_task_t *task);
/** Run once with the single-task Memory coordinator and the Host policy used
 * at open (a journal may be attached before dispatch). Model configuration must
 * outlive cleanup. The task owns retained main model/tool cleanup; the caller
 * owns any unclosed_summary in the result. History borrows task storage.
 * @return mu_session_run status; repeated execution returns MU_INVALID_STATE.
 */
mu_result_t mu_task_run(mu_task_t *task, const mu_session_config_t *config,
    const mu_model_adapter_t *model, const mu_model_adapter_t *summary, mu_session_result_t *result);
/** Execute once using the persistent Host model/history rather than opening a
 * one-shot model. Same result rules as mu_task_run; session owns model cleanup.
 * Callback state is borrowed only through this call. Storage was borrowed via
 * mu_task_open_with_storage; returned record views also require the session live.
 */
mu_result_t mu_task_run_session(mu_task_t *task, mu_host_session_t *session);
/** @return Borrowed result after a successful run API call, until close. */
const mu_host_result_t *mu_task_result(const mu_task_t *task);
/** Retry only retained cleanup handles, then release all task memory. Does not
 * replay work. NULL succeeds. Nonzero retains the entire task and all external
 * configuration borrows for a later explicit close; caller must not resume it.
 * @return Zero on success (owner invalidated), nonzero on incomplete cleanup.
 */
int mu_task_close(mu_task_t *task);
#endif
