#ifndef MU_CONTEXT_H
#define MU_CONTEXT_H
#include "mu_adapter.h"
#include "mu_workspace_id.h"
/** @file context.h
 * @brief Application task-start context policy, not a model or kernel responsibility.
 */
#define MU_CONTEXT_TASK_CAP 16384u /**< Maximum original task UTF-8 bytes, excluding NUL. */
#define MU_CONTEXT_RULES_CAP 16384u /**< Maximum root AGENTS.md bytes; no truncation. */
#define MU_CONTEXT_ATTACHMENT_CAP 98304u /**< Encoded USER attachment budget per task. */
/** Source of an optional application-provided USER attachment. */
typedef enum {
    MU_INPUT_PLAIN, /**< Manual text with optional PNG, or plain text. */
    MU_INPUT_HANDOFF, /**< Selected historical evidence for the first USER of a new instance. */
    MU_INPUT_SHELL /**< Process report for an explicitly shared user command. */
} mu_input_source_t;
/** One explicit turn, borrowed only through input preparation. */
typedef struct {
    const char *text; /**< User task as for mu_task_context_load. */
    mu_input_source_t source; /**< Selects exactly one provenance or none. */
    const char *attachment; /**< One JSON object or NULL for MU_INPUT_PLAIN. */
    const char *skill; /**< Optional selection for task assembly, independent of attachment. */
    mu_bytes_t png; /**< Optional validated static PNG on plain session turns only. Borrow through Run. */
    size_t review_run; /**< Optional local review label across instances; zero uses the Host Run. Never sent or saved. */
} mu_turn_input_t;
/** An owned USER or steering envelope and non-sensitive provenance metadata. */
typedef struct {
    mu_bytes_t input; /**< Owned immutable bytes for the corresponding Host input. */
    mu_workspace_id_t workspace_id; /**< Rule snapshot's root, even when rules are absent. Unused for steering. */
    size_t rules_bytes; /**< Complete root-file byte count, zero for absent/empty. */
    char *root_rules; /**< Owned initial text for later precondition checks, NULL if absent. */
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
/** Same ownership and failure contract as mu_task_context_load. When set,
 * expected must match the opened directory before reading rules. A handoff
 * adds one untrusted object in a USER handoff array. A user command adds a
 * user_shell report without the script. Only pass an application-produced
 * object within MU_CONTEXT_ATTACHMENT_CAP with explicit send consent. The
 * caller vouches for provenance. This validates the source tag, presence
 * of its payload and JSON structure, not the schema or truth of the report.
 * A PNG adds only its byte count to the public envelope. The caller must
 * validate the image and retain its private bytes separately through the Run.
 * @param[in] workspace Authorized absolute workspace directory.
 * @param[in] expected Optional identity to verify before reading.
 * @param[in] input Borrowed task and optional attachment for this turn.
 * @param[in] cancel Cooperative cancellation descriptor for the snapshot.
 * @param[out] context Empty destination. Owns the complete input on success.
 * @param[out] error Static content-free diagnostic, NULL on success.
 * @return MU_CONTEXT_OK, MU_CONTEXT_CANCELLED or MU_CONTEXT_ERROR.
 */
mu_context_result_t mu_task_context_load_turn(const char *workspace, const mu_workspace_id_t *expected, mu_turn_input_t input,
    const mu_cancel_t *cancel, mu_task_context_t *context, const char **error);
/** Encode a separate {task,steering:true} for the current Run. No file
 * access, rule replacement, attachments, scheduling or execution permission.
 * @param[in] text Explicit NUL-terminated UTF-8 update within MU_CONTEXT_TASK_CAP.
 * @param[out] context Empty owner of the encoded input. Close after use.
 * @return Nonzero on success, zero with empty context on failure.
 */
int mu_task_context_steer(const char *text, mu_task_context_t *context);
/** Append one application-generated JSON object to an owned initial USER.
 * Fields share the original envelope and attachment capacity. Caller supplies
 * disjoint, NUL-terminated strings and guarantees valid JSON and unique keys.
 * @param[in,out] context Exclusive owner. Success invalidates old input spans.
 * @param[in] key New application key, 1..32 lowercase ASCII letters or underscores.
 * @param[in] value Serialized object without surrounding whitespace.
 * @return Nonzero on success. Failure leaves the input unchanged.
 */
int mu_task_context_add(mu_task_context_t *context, const char *key, const char *value);
/** Release input after Host no longer needs it; safe on NULL/empty destinations.
 * @param[in,out] context Owner to free and zero; do not copy ownership.
 */
void mu_task_context_close(mu_task_context_t *context);
#endif
