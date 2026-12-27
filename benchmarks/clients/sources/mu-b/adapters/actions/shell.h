#ifndef MU_SHELL_H
#define MU_SHELL_H
#include "local_tools.h"
/** @file shell.h
 * @brief Explicit user shell, outside the model action protocol.
 */
typedef struct mu_shell mu_shell_t; /**< Single-use process and cleanup owner. */
/** Reviewed location and limits. A directory descriptor pins the verified
 * device and inode through launch. This does not freeze its contents. */
typedef struct {
    const char *workspace; /**< Path under the local tools workspace contract. */
    uint64_t process_timeout_ms; /**< 1..3600000 ms, excluding bounded cleanup. */
    mu_workspace_id_t identity; /**< Identity of the reviewed workspace. */
} mu_shell_config_t;
/** Execute an already authorized, nonempty UTF-8 script (at most
 * MU_LOCAL_ARGUMENT_CAP bytes) as /bin/sh -c in the workspace root.
 * Same process group, environment, null stdin, output and deadlines as
 * the foreground bash tool. This can change files and access the network. No isolation.
 * All arguments are non-NULL, disjoint and borrowed for this synchronous
 * call. The caller provides exclusive access to both output slots.
 * @return NULL for a complete process report, including nonzero exits,
 * timeout or cancellation after launch. Inspect the report for outcome.
 * A static diagnostic instead means no report is available. Side effects
 * may already have occurred. Always close the returned owner, even on
 * failure. Report bytes (at most MU_LOCAL_OUTPUT_CAP, JSON, not terminated)
 * are borrowed until close. No action, approval or model event is created.
 */
const char *mu_shell_run(const mu_shell_config_t *config, const char *script,
    const mu_cancel_t *cancel, mu_shell_t **owner, mu_bytes_t *report);
/** Borrow the native outcome through close, or NULL without an owner.
 * Only a completed shell report establishes availability. */
const mu_execution_t *mu_shell_facts(const mu_shell_t *owner);
/** Release an owner, including NULL. Nonzero retains the owner for close
 * only. Do not execute further work until child cleanup succeeds. */
int mu_shell_close(mu_shell_t *owner);
#endif
