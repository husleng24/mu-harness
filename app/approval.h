#ifndef MU_APPROVAL_H
#define MU_APPROVAL_H
#include "mu_adapter.h"
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
/** @file approval.h
 * @brief Reference-CLI policy: read consent plus fresh per-action terminal approval.
 */
/** Caller-owned policy/input state, live for the whole Host call. */
typedef struct {
    int allow_write; /**< Enable prompting for write_file/edit_file, not blanket approval. */
    int allow_exec; /**< Enable prompting for run_process, not blanket approval. */
    FILE *input; /**< Exclusively owned confirmation stream; must be the foreground canonical TTY. */
    FILE *output; /**< Approval display on the same TTY; no argument display on noninteractive rejection. */
    const volatile sig_atomic_t *cancel; /**< Optional sticky signal flag, borrowed for the run. */
    uint64_t timeout_ms; /**< Per-prompt deadline, 1..3600000 milliseconds; CLI uses 300000. */
    int failed; /**< Sticky allocation/terminal/I/O failure; caller's cancellation query must observe it. */
} mu_approval_t;
/** Host authorization callback, only after registration and tool validation.
 * read_file is allowed under the CLI's already-required --allow-read consent.
 * Unknown/disabled actions or noninteractive input are denied. Enabled writes
 * and processes require a fresh exact "yes" line; all other replies/EOF/timeout
 * deny. Pending terminal input is flushed before displaying the action so old
 * queued replies cannot authorize new actions. Arguments are JSON-rendered with
 * non-ASCII escaped, preventing terminal controls or bidi text from hiding them.
 * No action execution, shell parsing or background I/O occurs. Descriptor flags
 * are restored; restoration/I/O failures set failed and deny, even after "yes".
 * Caller handles SIGPIPE and serializes both streams/open-file descriptions.
 * @param[in,out] context Non-NULL mu_approval_t; failed starts at zero.
 * @param[in] action Non-NULL validated action, borrowed only for this call.
 * @return Nonzero only for authorized read or an enabled, explicitly confirmed action.
 */
int mu_cli_authorize(void *context, const mu_action_t *action);
#endif
