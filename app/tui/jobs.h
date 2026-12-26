#ifndef MU_TUI_JOBS_H
#define MU_TUI_JOBS_H
#include "shell.h"
#include "actions/jobs.h"

/** @file jobs.h
 * @brief Local job controls. Only call when no Host worker is running.
 */
/** Parse one command without any model submission. start/pty only set up
 * a normal shell review. The caller gates input against unresolved effects
 * and records state changes. Any returned string is a static diagnostic. */
const char *mu_tui_jobs(mu_tui_shell_t *shell, const mu_tui_setup_t *setup,
    char *args, char *buffer, size_t capacity);
/** Start the exact command from a reviewed background shell item. The caller
 * must revalidate the workspace and acquire the application lease first.
 * Returns NULL or a static diagnostic. No echo or report is forwarded. */
const char *mu_tui_job_start(const mu_tui_setup_t *setup, const char *script, int pty);
#endif
