#ifndef MU_ENV_H
#define MU_ENV_H
#include "workspace/snapshot.h"
#include "workspace/stage.h"
#include "evidence/log.h"
#include "runtime.h"

/** @file env.h
 * @brief Local, serialized access to a pinned workspace and optional execution.
 * This interface is for trusted callers, not an authorization mechanism.
 * No operation starts implicitly. Callers supply live, non-overlapping storage
 * and a cancellation descriptor for each call. All diagnostics are static.
 */
#define MU_LOCAL_FILE_CAP 262144u /**< Maximum existing/resulting text-file bytes for mutation. */
#define MU_PROCESS_CAPTURE_CAP 2048u /**< Captured prefix bytes per output stream; excess is drained. */
#define MU_PROCESS_FAILURE_TAIL_CAP 256u /**< Extra suffix bytes per overlong stream on a normal failed command. */
#define MU_PROGRAM_ARGS 64u /**< Maximum argv entries, excluding NULL. */
/** Allow a full 64 KiB script plus the fixed interpreter arguments and NULs. */
#define MU_PROGRAM_BYTES (65536u + 128u)

typedef struct mu_env mu_env_t;
typedef struct {
    const char *workspace; /**< Absolute path, no symlink traversal. */
    const mu_workspace_id_t *identity; /**< Check before use, optional except for restricted execution. */
    int write; /**< Enables native file mutation. Does NOT restrict an ordinary program. */
    uint64_t timeout_ms; /**< Zero disables execution. Otherwise 1..3600000 per command. */
    mu_jobs_t *logs; /**< Optional retained foreground evidence. Borrow exclusively through close. */
    mu_stage_t *stage; /**< Optional admitted restricted stage. Borrow exclusively through close. */
    mu_runtime_t *runtime; /**< Alternative Linux lease. Exclusive, pinned identity. 1..30000 ms (full build 1..180000) foreground only, or zero for read-only without logs. */
    int check_fd; /**< Zero, or a private connected Linux AF_UNIX SOCK_SEQPACKET descriptor >=3.
        Exclusively borrow it through close with a pinned identity and positive deadline. All programs
        go to this trusted supervisor. It must isolate the exact approved invocation, verify the
        input and destroy all effects before replying. Opening sets FD_CLOEXEC. An unconfirmed
        reply disables further execution on this owner. See docs/check-supervisor.md. No fallback. */
    const uint64_t *work_deadline_ms; /**< Optional repository foreground deadline, absolute
        CLOCK_MONOTONIC milliseconds. Borrow through close and update only between calls.
        The earlier of this deadline and timeout_ms limits launch and execution, excluding
        cleanup. Zero means expired. NULL keeps the per-command timeout alone. */
} mu_env_config_t;

/** Open an owner or return NULL without starting work. Configuration strings
 * and identity are copied or consumed. Ordinary execution has the caller's OS
 * access, even if write is false. A Darwin stage confines writes to its
 * admitted leaf; reads, mutations and launches reject detected stage drift.
 * A Linux runtime confines programs to the leased workspace, scratch and
 * read-only toolchain. The runtime, not the native write flag, determines
 * program write access. Both modes require cwd "." and forbid background jobs.
 * Callers also check drift at approval and publication boundaries.
 * Unsupported restrictions fail closed. */
mu_env_t *mu_env_open(const mu_env_config_t *config);
/** Check a proposed exclusive borrow against this owner's actual root,
 * native grants, deadline, logs and restriction. Reopen the named root to
 * reject a stale binding. Nonzero means an exact match, not authorization. */
int mu_env_matches(const mu_env_t *env, const mu_env_config_t *config);
/** Close after outstanding calls. NULL succeeds. Nonzero retains the owner
 * for cleanup only. The caller releases any borrowed log owner separately. */
int mu_env_close(mu_env_t *env);
/** Read one complete regular file relative to the pinned root. Same byte,
 * capacity, cancellation and error contract as mu_workspace_read_bytes. */
mu_workspace_result_t mu_env_read(mu_env_t *env, const char *path,
    const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size, const char **error);

typedef struct {
    int applied; /**< 1 published, 0 unchanged, -1 unknown. Never infer rollback. */
    int durable; /**< Both syncs confirmed after publication. */
    int pending; /**< A temporary entry still requires cleanup. */
    const char *error, *cleanup_error; /**< Independently report operation and cleanup faults. */
} mu_replacement_t;
/** Install complete NUL-free UTF-8 text. A NULL expected preimage requires
 * atomic exclusive creation. Otherwise compare exact bytes and recheck the
 * inspected file before rename. Replacement is NOT a compare-and-swap; exclude
 * competing writers. The result always describes this attempt, including
 * cancellation after rename. Never retries. Review uncertain effects locally. */
mu_replacement_t mu_env_replace(mu_env_t *env, const char *path,
    const char *expected, const char *replacement, const mu_cancel_t *cancel);

typedef struct {
    unsigned char bytes[MU_PROCESS_CAPTURE_CAP + MU_PROCESS_FAILURE_TAIL_CAP];
    size_t size; /**< Bytes retained here: prefix followed by suffix. */
    uint64_t omitted; /**< Unretained gap between prefix and suffix. */
} mu_stream_t;
typedef struct {
    char job[MU_JOB_HANDLE]; /**< Exact retained foreground log, never a path. */
    int stream; /**< 0 stdout or 1 stderr. */
    uint64_t offset; /**< First authorized byte. */
    size_t length; /**< Exact length, 1..MU_JOB_LOG. */
} mu_log_span_t;
typedef struct {
    mu_log_span_t source; /**< Requested source, not an additional access grant. */
    int sampled; /**< Only then are coverage and incomplete known. Expired logs have no sample. */
    uint64_t retained_from, end; /**< Retained interval [retained_from, end) before this command. */
    int incomplete, prepared; /**< Prepared does not prove the program read the copy. */
} mu_disclosure_t;
typedef struct {
    int started, code, signal, launch_errno; /**< Code -1 without a normal exit. */
    int setup; /**< Reached process setup, even if cwd or launch subsequently failed. */
    int timed_out, cancelled, incomplete; /**< Incomplete drain is independent of retention. */
    mu_stream_t streams[2]; /**< Raw stdout and stderr, not NUL terminated. */
    char log[MU_JOB_HANDLE]; /**< Optional retained execution; empty without a published log. */
    const char *error; /**< NULL only on an observed successful command. */
    int checked; /**< Supervisor confirmed a normal exit, unchanged input and complete cleanup.
        This is a fact about this invocation only, independent of success and authorization. */
    mu_disclosure_t disclosure; /**< Zero without an explicit source selection. */
    int confined_failure; /**< Repository launcher exited normally with a nonzero code, the pipes
        were drained, and group and launcher cleanup were confirmed. The command may have
        changed the candidate and scratch. Neither proof of project execution nor success. */
    int repository_settled; /**< Known launcher status with drained streams and reap, or
        timeout before fork under a work deadline. Requires complete log handling, empty
        cgroup and successful lease revalidation. Excludes cancellation
        and launch or lifecycle errors. May accompany timeout, signal or success. Says
        nothing about file contents, test coverage, authorization or publication. */
} mu_execution_t;
/** Validate a relative working directory and NULL-terminated program
 * arguments without I/O. On success return nonzero and write the copied
 * argument size (including terminators) to the caller's bytes slot. */
int mu_program_valid(const char *cwd, const char *const *argv, size_t *bytes);
/** Execute argv directly, with no shell interpretation or inherited stdin.
 * cwd is "." or a relative directory. argv must be NULL-terminated and fit
 * MU_PROGRAM_ARGS and MU_PROGRAM_BYTES. PATH=/usr/bin:/bin, C locale.
 * Zero means inspect result (including refusal, timeout or nonzero exit),
 * not command success. Nonzero means a lifecycle or evidence failure; stop
 * using the owner and close it. Results are value copies, not live borrows.
 * With a log owner, streams exceeding the prefix retain bounded originals.
 * In repository mode started and exit describe the enforcing launcher;
 * nonzero exit may include failure before the project program ran. */
int mu_env_run(mu_env_t *env, const char *cwd, const char *const *argv,
    const mu_cancel_t *cancel, mu_execution_t *result);
/** As mu_env_run, but requires a repository runtime, a foreground
 * log and separate caller authorization for this exact source and program.
 * Exposes only a read-only copy at /evidence for this invocation. Rejects
 * incomplete or missing ranges before launch; does not renew the log.
 * The program can copy disclosed bytes. In this mode started and exit refer
 * to the enforcing launcher, not proof of project execution or acceptance. */
int mu_env_analyze(mu_env_t *env, const mu_log_span_t *source,
    const char *cwd, const char *const *argv, const mu_cancel_t *cancel, mu_execution_t *result);
#endif
