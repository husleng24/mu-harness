#ifndef MU_JOBS_H
#define MU_JOBS_H
#include "local_tools.h"
#include "shared/receipt.h"

/** @file jobs.h
 * @brief Task-owned process handles. Calls on one owner are serialized;
 * independent collector threads only drain pipes and settle child status.
 * Requires explicit authorization outside this interface. Never a sandbox.
 */
#define MU_JOB_HANDLE 17u /**< 16 hexadecimal characters and a terminator. */
#define MU_JOB_LOG 65536u /**< Bytes retained per stream, per process. */
#define MU_JOB_SLOTS 8u /**< Background slots including finished jobs. */
#define MU_FOREGROUND_LOGS 2u /**< Most recent truncated foreground executions, independent of background slots. */
#define MU_JOB_INPUT 65536u /**< Maximum bytes in one pending write. */
typedef struct {
    int launched, done, cleanup, code, signal, stopped, timeout, pty, closed, incomplete;
    uint64_t next[2], remaining_ms; /**< End offsets for stdout and stderr, time left. */
    size_t pending; /**< Input bytes still queued. */
    const char *error; /**< Static diagnostic, NULL if none. Never a readiness signal. */
} mu_job_status_t;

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

/** Create a foreground-only log owner with no background process capability.
 * Returns NULL on allocation failure. Release with mu_jobs_close. */
mu_jobs_t *mu_jobs_log_open(void);
/** Nonzero only for an owner configured for background jobs. NULL is false.
 * This is not authorization to launch or control a process. */
int mu_jobs_background(const mu_jobs_t *jobs);
/** Configure a log-only owner once between Runs, before lending it for
 * background work. Same inputs as mu_jobs_open. Never starts a process or
 * replaces retained logs. Nonzero on failure, leaving the owner unchanged. */
int mu_jobs_enable_background(mu_jobs_t *jobs, const char *workspace, const mu_workspace_id_t *identity,
                              uint64_t timeout_ms);
/** Copy the workspace, identity and deadline. No child or thread is created.
 * Returns NULL on invalid configuration or allocation failure. */
mu_jobs_t *mu_jobs_open(const char *workspace, const mu_workspace_id_t *identity, uint64_t timeout_ms);
/** Start a validated {argv,cwd,pty} command in a separate process group.
 * Wait for launch or failure, never for service readiness. No arguments or
 * cancel descriptor are borrowed past return. On failure a nonempty handle
 * identifies a retained diagnostic. Returns NULL or a static error. */
const char *mu_jobs_start(mu_jobs_t *jobs, mu_bytes_t arguments, const mu_cancel_t *cancel,
                          char handle[MU_JOB_HANDLE]);
/** Read a status snapshot. Code is -1 without a confirmed normal exit.
 * Rejects stale handles. Static diagnostics or NULL on success. */
const char *mu_jobs_status(mu_jobs_t *jobs, const char *handle, mu_job_status_t *status);
/** Read raw bytes for a stream at a byte offset. first > offset indicates a
 * lost prefix. Never reads ahead of a live producer or waits for more bytes.
 * stream=0 for stdout/PTY, 1 for stderr on pipes only. The most recent
 * MU_FOREGROUND_LOGS retired foreground IDs are diagnosed as expired;
 * an unknown ID or older retirement is not proof of any execution. */
const char *mu_jobs_read(mu_jobs_t *jobs, const char *handle, int stream, uint64_t offset,
    unsigned char *data, size_t capacity, uint64_t *first, size_t *size, mu_job_status_t *status);
/** Queue one authorized write without recording the input. A NULL result
 * means accepted, not consumed. eof closes a pipe after the queued bytes.
 * PTY output can echo input. Refuses a second pending write or PTY EOF. */
const char *mu_jobs_input(mu_jobs_t *jobs, const char *handle, mu_bytes_t data, int eof);
/** Request group termination, drain and join. No signal uses a persisted PID.
 * A failed cleanup retains ownership. */
const char *mu_jobs_stop(mu_jobs_t *jobs, const char *handle);
/** Free a finished, joined handle, destroying the two log buffers. */
const char *mu_jobs_forget(mu_jobs_t *jobs, const char *handle);
/** Stop all work, keeping terminal results. Returns zero on successful
 * cleanup. NULL accepted. Caller must retain the owner if cleanup fails. */
int mu_jobs_stop_all(mu_jobs_t *jobs);
/** Stop and release all resources. Same failure ownership as stop_all. */
int mu_jobs_close(mu_jobs_t *jobs);
/** List retained outcomes or display one escaped log page. A NULL handle
 * selects the list, including retained foreground logs, newest first
 * after the background jobs. Never sends bytes to a provider. */
const char *mu_jobs_show(mu_jobs_t *jobs, const char *handle, int stream, uint64_t offset,
                         char *text, size_t capacity);
/** Snapshot local resources into a receipt without logs, commands or input.
 * Never restores a live handle from a receipt. Returns zero on success. */
int mu_jobs_record(mu_jobs_t *jobs, mu_receipt_t *receipt);
#endif
