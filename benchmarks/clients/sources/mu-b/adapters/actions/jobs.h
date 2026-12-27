#ifndef MU_JOBS_H
#define MU_JOBS_H
#include "local_tools.h"
#include "shared/receipt.h"

#include "evidence/log.h"

/** Immutable location of bytes in one successful read_job observation.
 * All positions count original bytes on a single stream, before escaping. */
typedef struct {
    char job[MU_JOB_HANDLE]; /**< Historical ID. Does not grant access to a job. */
    int stream; /**< 0 for stdout, 1 for stderr. */
    int pty, incomplete; /**< Merged PTY and incomplete capture are independent. */
    uint64_t offset, start; /**< Requested offset and first returned byte, or end on a search miss. */
    uint64_t next, end; /**< Exclusive page end and stream end at the sample. */
    uint64_t available; /**< First retained byte at or after offset, before any search. */
    int searched, matched; /**< Only a searched page reports a hit or miss in [available,end). */
} mu_job_page_t;

/** Check and locate a previously accepted read_job page without live job access.
 * The caller establishes request identity and success. This checks the page
 * fields against the arguments and each other, not the command's exit status.
 * For a literal lookup it also checks the query and returned prefix. An
 * archived page cannot independently prove the absence of an earlier match.
 * @param[in] arguments Borrowed original read_job arguments, JSON.
 * @param[in] receipt Borrowed corresponding tool output, JSON.
 * @param[out] page Separate caller storage. Contains a value copy on success.
 * @return Zero on success. Nonzero on invalid, missing or inconsistent inputs
 * or insufficient parsing resources. On failure page is unchanged. Independent
 * calls may overlap. No I/O, authorization, retention or cursor advancement.
 */
int mu_job_page_decode(mu_bytes_t arguments, mu_bytes_t receipt, mu_job_page_t *page);

/** Start a validated {argv,cwd,pty} command in a separate process group.
 * Wait for launch or failure, never for service readiness. No arguments or
 * cancel descriptor are borrowed past return. On failure a nonempty handle
 * identifies a retained diagnostic. Returns NULL or a static error. */
const char *mu_jobs_start(mu_jobs_t *jobs, mu_bytes_t arguments, const mu_cancel_t *cancel,
                          char handle[MU_JOB_HANDLE]);
/** Queue one authorized write without recording the input. A NULL result
 * means accepted, not consumed. eof closes a pipe after the queued bytes.
 * PTY output can echo input. Refuses a second pending write or PTY EOF. */
const char *mu_jobs_input(mu_jobs_t *jobs, const char *handle, mu_bytes_t data, int eof);
/** List retained outcomes or display one escaped log page. A NULL handle
 * selects the list, including retained foreground logs, newest first
 * after the background jobs. Never sends bytes to a provider. */
const char *mu_jobs_show(mu_jobs_t *jobs, const char *handle, int stream, uint64_t offset,
                         char *text, size_t capacity);
/** Snapshot local resources into a receipt without logs, commands or input.
 * Never restores a live handle from a receipt. Returns zero on success. */
int mu_jobs_record(mu_jobs_t *jobs, mu_receipt_t *receipt);
#endif
