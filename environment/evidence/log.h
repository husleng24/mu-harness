#ifndef MU_LOG_H
#define MU_LOG_H
#include "mu_cancel.h"
#include "mu_workspace_id.h"
#include <stddef.h>

typedef struct mu_jobs mu_jobs_t;
/** @file log.h
 * @brief Task-owned process handles. Calls on one owner are serialized;
 * independent collector threads only drain pipes and settle child status.
 * Requires explicit authorization outside this interface. Never a sandbox.
 */
#define MU_JOB_HANDLE 17u /**< 16 hexadecimal characters and a terminator. */
#define MU_JOB_LITERAL 256u /**< Maximum literal search length in bytes. */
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
/** Copy a command (same limits as mu_environment_run) and launch it in a separate process group.
 * Wait for launch or failure, never for service readiness. No arguments or
 * cancel descriptor are borrowed past return. On failure a nonempty handle
 * identifies a retained diagnostic. Returns NULL or a static error. */
const char *mu_jobs_launch(mu_jobs_t *jobs, const char *cwd, const char *const *argv, int pty, const mu_cancel_t *cancel,
                          char handle[MU_JOB_HANDLE]);
/** Borrow a handle until the next owner mutation. Slots 0..MU_JOB_SLOTS-1
 * are background jobs, then foreground logs newest first. NULL for holes. */
const char *mu_jobs_handle(const mu_jobs_t *jobs, size_t slot);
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
 * Inspect terminal status for pending bytes and write errors. A broken
 * input pipe must not require the caller to ignore SIGPIPE process-wide.
 * PTY output can echo input. Refuses a second pending write or PTY EOF. */
const char *mu_jobs_send(mu_jobs_t *jobs, const char *handle, const unsigned char *data, size_t size, int eof);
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
/** As mu_jobs_read, optionally starting at the first complete match of a
 * NUL-terminated literal (1..MU_JOB_LITERAL bytes), or NULL for a plain page.
 * A miss returns an empty page at the sampled end. No access to lost bytes. */
const char *mu_jobs_page(mu_jobs_t *jobs, const char *id, int stream, uint64_t offset, const char *literal,
    unsigned char *data, size_t cap, uint64_t *first, size_t *size, mu_job_status_t *status);
#endif
