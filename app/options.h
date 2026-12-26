#ifndef MU_OPTIONS_H
#define MU_OPTIONS_H
#include "task.h"
/** @file options.h
 * @brief Frontend argument parsing for single tasks and workbench startup.
 */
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
#endif
