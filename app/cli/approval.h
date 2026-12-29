#ifndef MU_APPROVAL_H
#define MU_APPROVAL_H
#include "mu_host.h"
#include "actions/local_tools.h"
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
/** @file approval.h
 * @brief Reference-CLI policy: read consent plus fresh per-action terminal approval.
 */
/** Caller-owned policy/input state, live for the whole Host call. */
typedef struct {
    mu_local_scope_t scope; /**< Optional tools for this task, never persisted. */
    FILE *input; /**< Exclusively owned confirmation stream; must be the foreground canonical TTY. */
    FILE *output; /**< Approval display on the same TTY; no argument display on noninteractive rejection. */
    const volatile sig_atomic_t *cancel; /**< Optional sticky signal flag, borrowed for the run. */
    uint64_t timeout_ms; /**< Per-prompt deadline, 1..3600000 milliseconds; CLI uses 300000. */
    const char *isolated_output; /**< Borrowed validated ASCII leaf for a bound restricted CLI candidate, else NULL. */
    int supervised; /**< The current foreground script goes to an explicitly bound check supervisor. */
} mu_approval_t;
/** Host authorization callback, only after registration and tool validation.
 * read_file is allowed under the CLI's already-required --allow-read consent.
 * find_paths and search_text also require --allow-search for path discovery,
 * content scans and sending results.
 * Unknown/disabled actions or noninteractive input are denied. Enabled writes
 * and processes require a fresh exact "yes" line; all other replies/EOF/timeout
 * deny. Pending terminal input is flushed before displaying the action so old
 * queued replies cannot authorize new actions. Arguments are JSON-rendered with
 * non-ASCII escaped, preventing terminal controls or bidi text from hiding them.
 * No action execution, shell parsing or background I/O occurs. Descriptor flags
 * are restored; restoration/I/O failures are errors even after "yes".
 * Caller handles SIGPIPE and serializes both streams/open-file descriptions.
 * @param[in] context Non-NULL mu_approval_t, with the Host's signal flag.
 * @param[in] request Validated ACTION_REQUEST, borrowed only for this call.
 * @return ALLOW for an authorized read or confirmed action, DENY for policy
 * refusal or interrupted input, ERROR for a broken channel or allocation failure.
 * Host handles cancellation separately and stops on ERROR without a denial.
 */
mu_host_authorization_t mu_cli_authorize(void *context, const mu_request_t *request);
/** Display the caller's escaped local delegation note and exact parameters
 * of one parent batch or child effect. Uses a fresh foreground prompt.
 * @param[in] context Borrowed mu_approval_t with exclusive terminal access.
 * @param[in] note Escaped scope, grant and identity for this prompt only.
 * @param[in] request Validated batch or child action, borrowed through return.
 * @return ALLOW on confirmation, DENY on refusal, ERROR on channel failure.
 */
mu_host_authorization_t mu_cli_confirm_agent(void *context, const char *note, const mu_request_t *request);
/** Confirm one complete escaped local preview on the same terminal.
 * A bound isolated_output selects create-only delivery, otherwise worktree management.
 * A grant applies only to that preview. The caller must recheck the files.
 * @param[in] policy Caller-owned terminal and cancellation policy.
 * @param[in] note Complete escaped operation and file preview.
 * @return ALLOW for this transfer or removal, DENY on refusal, ERROR on channel failure.
 */
mu_host_authorization_t mu_cli_confirm_local(const mu_approval_t *policy, const char *note);
/** Review one explicit local service launch on the same trusted terminal.
 * @param[in] policy Caller-owned terminal and execution policy.
 * @param[in] configuration Validated launch JSON, borrowed for display only.
 * @return ALLOW for this launch, DENY for refusal or missing execution
 * consent, ERROR on channel or encoding failure. Calls need separate approval.
 */
mu_host_authorization_t mu_cli_confirm_service(const mu_approval_t *policy, const char *configuration);
/** Confirm one prevalidated repository operation, including initial read
 * consent. Caller enforces scope and supplies a complete escaped note.
 * Same foreground and cancellation rules as mu_cli_authorize. */
mu_host_authorization_t mu_cli_confirm_repository(const mu_approval_t *policy, const char *note);
#endif
