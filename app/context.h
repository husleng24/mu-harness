#ifndef MU_CONTEXT_H
#define MU_CONTEXT_H
#include "mu_adapter.h"
/** @file context.h
 * @brief Application task-start context policy, not a model or kernel responsibility.
 */
#define MU_CONTEXT_TASK_CAP 16384u /**< Maximum original task UTF-8 bytes, excluding NUL. */
#define MU_CONTEXT_RULES_CAP 16384u /**< Maximum root AGENTS.md bytes; no truncation. */
/** An owned initial USER input and non-sensitive provenance metadata. */
typedef struct {
    mu_bytes_t input; /**< Owned immutable bytes; pass as mu_host_run's task input. */
    size_t rules_bytes; /**< Complete root-file byte count, zero for absent/empty. */
    int rules_present; /**< Distinguishes an existing empty file from absence. */
} mu_task_context_t;
/** Context preparation result; failures retain no resources. */
typedef enum {
    MU_CONTEXT_OK, /**< Complete context available, including when rules are absent. */
    MU_CONTEXT_ERROR, /**< Invalid input, file/encoding/capacity/allocation/cleanup failure. */
    MU_CONTEXT_CANCELLED /**< Cancelled with successful cleanup, no context published. */
} mu_context_result_t;
/** Snapshot only workspace-root AGENTS.md, after explicit workspace read consent.
 * Missing AGENTS.md is normal; a missing workspace or unsafe/unreadable/oversized
 * file is not. Uses the same Linux path/type boundary as file tools. Never scans
 * parents/nested rules, follows includes, expands environment variables or reloads.
 * Input is always JSON {task,workspace_rules:{source,content}}, or
 * {task,workspace_rules:null} when absent. source="workspace-root/AGENTS.md";
 * the task string value preserves original bytes even if it itself contains JSON.
 * Rules remain USER-level context, never system/developer policy or authorization.
 * Caller must keep trusted application policy and permissions separate; quoting
 * is framing, not a prompt-injection sandbox. No model/tool request is scheduled.
 * Allocations are bounded by these input caps and worst-case JSON expansion.
 * @param[in] workspace Existing absolute workspace under workspace.h's contract.
 * @param[in] task Nonempty NUL-terminated UTF-8 task within MU_CONTEXT_TASK_CAP.
 * @param[in] cancel Non-NULL descriptor, requested may be NULL; borrows end on return.
 * @param[out] context Non-NULL empty destination, disjoint from inputs/error;
 * zeroed on failure, owned on success. Do not race load/use/close of one owner.
 * @param[out] error Non-NULL static content-free diagnostic slot; NULL on success.
 * @return Explicit result. I/O/cleanup errors are not downgraded to cancellation.
 */
mu_context_result_t mu_task_context_load(const char *workspace, const char *task,
    const mu_cancel_t *cancel, mu_task_context_t *context, const char **error);
/** Release input after Host no longer needs it; safe on NULL/empty destinations.
 * @param[in,out] context Owner to free and zero; do not copy ownership.
 */
void mu_task_context_close(mu_task_context_t *context);
#endif
