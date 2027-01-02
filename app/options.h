#ifndef MU_OPTIONS_H
#define MU_OPTIONS_H
#include "submission.h"
/** @file options.h
 * @brief Frontend argument parsing for single tasks and workbench startup.
 */
/** Static diagnostic name, or "unknown" for an invalid mode. */
const char *mu_task_memory_name(mu_memory_mode_t mode);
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
/** Parse a one-shot command without I/O. Requires absolute workspace, --allow-read,
 * model, task and explicit --requests shared by main and summary dispatches.
 * Omitted --memory selects decision. Decision retains two complete groups
 * unless --memory-keep-groups specifies a positive count. It has no trigger.
 * Checkpoint requires explicit trigger > keep >= 1 and uses no auxiliary model.
 * Capacity takes the Decision limits and needs a main adapter with a
 * measurement at submission. Restricted commands do not support it.
 * Native is explicit for ordinary deepseek/deepseek-flash tasks, with no
 * group counts, plan, delegate, isolated output, check supervisor or recall.
 * It never implies permission to save a journal.
 * CLI request and step limits accept positive size_t, not the TUI settings range.
 * @return Nonzero on success; output is unchanged on failure.
 */
int mu_task_options_parse(int argc, char **argv, mu_run_options_t *out);
/** As mu_task_options_parse but require an explicit command deadline
 * with execution. An omitted --max-tokens resolves to 4096 before both
 * start approval and worker dispatch. With draft nonzero, a missing task is allowed only for
 * subsequent manual editing. Never dispatch until the deployment separately
 * checks scope and supplies the authorized manifest and final task text. */
int mu_task_options_restricted(int argc, char **argv, mu_run_options_t *out, int draft);
#endif
