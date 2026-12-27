#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "collector.h"
#include "range.h"
#include "platform/clock.h"
#include <stdio.h>
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include "platform/nonce.h"
#include <sys/wait.h>
#include <unistd.h>

struct mu_job {
    pthread_mutex_t lock;
    pthread_t thread;
    int joinable, stop, eof;
    char id[MU_JOB_HANDLE];
    mu_job_status_t status;
    uint64_t deadline;
    unsigned char logs[2][MU_JOB_LOG];
    unsigned char input[MU_JOB_INPUT];
    size_t offset;
    /* Only the collector accesses these fields until join. It never
     * borrows the Run's tool owner, cancellation callback or Host storage. */
    mu_environment_t *env;
    mu_command_t command;
    char strings[];
};

enum { SLOT_COUNT = MU_JOB_SLOTS + MU_FOREGROUND_LOGS };
struct mu_jobs {
    char workspace[MU_WORKSPACE_PATH_CAP];
    mu_workspace_id_t identity;
    uint64_t timeout_ms;
    mu_job_t *slots[SLOT_COUNT]; /* Background jobs, then sealed logs, newest first. */
    mu_job_t *pending; /* Not visible until capture ends. Retain on failed cleanup. */
    char retired[MU_FOREGROUND_LOGS][MU_JOB_HANDLE];
    size_t next_retired;
};

static const char stale[] = "Unknown or expired job handle";
static const char cleanup[] = "Process cleanup not confirmed. Retain owner for cleanup";
static void lock(mu_job_t *job) { if (pthread_mutex_lock(&job->lock)) abort(); }
static void unlock(mu_job_t *job) { if (pthread_mutex_unlock(&job->lock)) abort(); }

mu_jobs_t *mu_jobs_log_open(void)
{
    return calloc(1, sizeof(mu_jobs_t));
}

int mu_jobs_background(const mu_jobs_t *jobs)
{
    return jobs && jobs->workspace[0];
}

int mu_jobs_enable_background(mu_jobs_t *jobs, const char *workspace, const mu_workspace_id_t *id, uint64_t timeout_ms)
{
    if (!jobs || mu_jobs_background(jobs) || !workspace || workspace[0] != '/' ||
        strlen(workspace) >= MU_WORKSPACE_PATH_CAP || !id || !timeout_ms || timeout_ms > 3600000) return 1;
    strcpy(jobs->workspace, workspace);
    jobs->identity = *id;
    jobs->timeout_ms = timeout_ms;
    return 0;
}

mu_jobs_t *mu_jobs_open(const char *workspace, const mu_workspace_id_t *id, uint64_t timeout_ms)
{
    mu_jobs_t *jobs = mu_jobs_log_open();
    if (mu_jobs_enable_background(jobs, workspace, id, timeout_ms)) { free(jobs); return NULL; }
    return jobs;
}

static mu_job_t **find(mu_jobs_t *jobs, const char *id)
{
    size_t i;
    if (!jobs || !id) return NULL;
    for (i = 0; i < SLOT_COUNT; ++i)
        if (jobs->slots[i] && !strcmp(jobs->slots[i]->id, id)) return &jobs->slots[i];
    return NULL;
}
static int retired(const mu_jobs_t *jobs, const char *id)
{
    size_t i;
    if (!jobs || !id || !*id) return 0;
    for (i = 0; i < MU_FOREGROUND_LOGS; ++i)
        if (!strcmp(jobs->retired[i], id)) return 1;
    return 0;
}
static const char *missing(const mu_jobs_t *jobs, const char *id)
{
    return retired(jobs, id) ? "Expired foreground log" : stale;
}
static mu_job_t *create(mu_jobs_t *jobs, size_t capacity)
{
    uint64_t nonce;
    mu_job_t *job;
    if (!mu_nonce(&nonce)) return NULL;
    if (capacity > MU_PROGRAM_BYTES + MU_WORKSPACE_PATH_CAP || !(job = calloc(1, sizeof(*job) + capacity))) return NULL;
    (void)snprintf(job->id, sizeof(job->id), "%016" PRIx64, nonce);
    if (find(jobs, job->id) || retired(jobs, job->id) || pthread_mutex_init(&job->lock, NULL)) {
        free(job); return NULL;
    }
    job->status.code = -1;
    return job;
}

const char *mu_jobs_handle(const mu_jobs_t *jobs, size_t slot)
{
    return jobs && slot < SLOT_COUNT && jobs->slots[slot] ? jobs->slots[slot]->id : NULL;
}

static int mu_job_exceeds_prefix(const mu_job_t *job)
{
    return job->status.next[0] > MU_PROCESS_CAPTURE_CAP || job->status.next[1] > MU_PROCESS_CAPTURE_CAP;
}

void mu_job_launched(mu_job_t *job, uint64_t deadline)
{
    lock(job);
    job->status.launched = 1;
    job->deadline = deadline;
    unlock(job);
}

void mu_job_append(mu_job_t *job, int stream, const unsigned char *bytes, size_t size)
{
    size_t offset, first;
    lock(job);
    /* One drain is at most 4096 bytes. Preserve a monotonic byte coordinate
     * independently of how often a caller samples the two streams. */
    if (size > MU_JOB_LOG || job->status.next[stream] > UINT64_MAX - size) {
        job->status.incomplete = 1;
        job->stop = 1;
        unlock(job);
        return;
    }
    offset = (size_t)(job->status.next[stream] % MU_JOB_LOG);
    first = size < MU_JOB_LOG - offset ? size : MU_JOB_LOG - offset;
    memcpy(job->logs[stream] + offset, bytes, first);
    memcpy(job->logs[stream], bytes + first, size - first);
    job->status.next[stream] += size;
    unlock(job);
}

int mu_job_flush(mu_job_t *job, int *fd)
{
    int failed = 0;
    lock(job);
    if (job->status.pending) {
        ssize_t n = write(*fd, job->input + job->offset, job->status.pending);
        if (n > 0) {
            job->offset += (size_t)n;
            job->status.pending -= (size_t)n;
        } else if (n < 0 && errno != EAGAIN && errno != EINTR) failed = 1;
    }
    if (!job->status.pending && job->eof) {
        if (close(*fd)) failed = 1;
        *fd = -1;
        job->status.closed = 1;
    }
    unlock(job);
    return failed;
}

void mu_job_result(mu_job_t *job, int status, int cancelled, int timed_out, int incomplete,
                   int cleanup_failed, const char *error)
{
    lock(job);
    if (status >= 0 && WIFEXITED(status)) job->status.code = WEXITSTATUS(status);
    if (status >= 0 && WIFSIGNALED(status)) job->status.signal = WTERMSIG(status);
    job->status.timeout = timed_out;
    job->status.stopped = cancelled;
    job->status.incomplete |= incomplete;
    job->status.cleanup = cleanup_failed;
    job->status.closed = 1;
    job->status.error = error;
    unlock(job);
}
static int stopping(void *context)
{
    mu_job_t *job = context;
    int stop;
    lock(job); stop = job->stop; unlock(job);
    return stop;
}
static int close_files(mu_job_t *job)
{
    if (mu_environment_close(job->env)) return 1;
    job->env = NULL;
    return 0;
}
static void *collect(void *context)
{
    mu_job_t *job = context;
    mu_execution_t result = {0};
    mu_cancel_t cancel = {stopping, job};
    sigset_t blocked;
    int failed;
    /* Nonblocking input may race a peer exit. Block SIGPIPE only on this
     * disposable thread. The launched child receives its own clean mask. */
    failed = sigemptyset(&blocked) || sigaddset(&blocked, SIGPIPE) ||
        pthread_sigmask(SIG_BLOCK, &blocked, NULL) || mu_process_run(job->env, &job->command, &cancel, &result);
    if (close_files(job)) failed = 1;
    lock(job);
    if (failed) job->status.cleanup = 1;
    job->status.done = 1;
    unlock(job);
    return NULL;
}
static void sample(mu_job_t *job, mu_job_status_t *s)
{
    uint64_t now = mu_posix_now_ms();
    *s = job->status;
    s->remaining_ms = !s->done && now < job->deadline ? job->deadline - now : 0;
}
const char *mu_jobs_status(mu_jobs_t *jobs, const char *id, mu_job_status_t *status)
{
    mu_job_t **slot = find(jobs, id);
    mu_job_t *job;
    if (!slot) return missing(jobs, id);
    if (!status) return stale;
    job = *slot;
    lock(job); sample(job, status); unlock(job);
    return NULL;
}

const char *mu_jobs_launch(mu_jobs_t *jobs, const char *cwd, const char *const *argv, int pty,
    const mu_cancel_t *cancel, char id[MU_JOB_HANDLE])
{
    mu_job_t *job;
    size_t i, bytes, used;
    if (!id) return stale;
    id[0] = 0;
    if (!mu_jobs_background(jobs) || !cancel || (pty != 0 && pty != 1) || !mu_program_valid(cwd, argv, &bytes))
        return "Invalid start_process arguments";
    if (cancel->requested && cancel->requested(cancel->context)) return "Cancelled before launch";
    for (i = 0; i < MU_JOB_SLOTS && jobs->slots[i]; ++i) {}
    if (i == MU_JOB_SLOTS) return "All job slots occupied. Inspect /jobs before forgetting a finished job";
    used = strlen(cwd) + 1;
    job = create(jobs, bytes + used);
    if (!job) return "Cannot reserve a process handle";
    jobs->slots[i] = job;
    job->status.pty = pty;
    strcpy(id, job->id);
    job->command.cwd = job->strings;
    memcpy(job->strings, cwd, used);
    /* The worker outlives its caller. Own every argument before publishing
     * the command to the thread, including empty arguments and cwd. */
    for (i = 0; argv[i]; ++i) {
        size_t n = strlen(argv[i]) + 1;
        job->command.argv[i] = job->strings + used;
        memcpy(job->strings + used, argv[i], n);
        used += n;
    }
    job->env = mu_environment_open(&(mu_environment_config_t){.workspace=jobs->workspace,
        .identity=&jobs->identity, .timeout_ms=jobs->timeout_ms});
    if (job->env) {
        job->env->process.job = job;
        job->env->process.interactive = 1;
        job->env->process.pty = pty;
    }
    if (!job->env || pthread_create(&job->thread, NULL, collect, job)) {
        job->status.done = 1;
        job->status.cleanup = close_files(job);
        job->status.error = "Cannot open workspace or create process collector";
        return job->status.error;
    }
    job->joinable = 1;
    for (;;) {
        mu_job_status_t status;
        if (cancel->requested && cancel->requested(cancel->context)) {
            if (mu_jobs_stop(jobs, id)) return cleanup;
            return "Cancelled during launch. Inspect job status";
        }
        if (mu_jobs_status(jobs, id, &status)) return stale;
        if (status.cleanup) return cleanup;
        if (status.launched) return NULL;
        if (status.done) return status.error ? status.error : "Launch not confirmed";
        (void)poll(NULL, 0, 2);
    }
}

/* Match original bytes, including hits spanning the physical end of the
 * ring. Never start before the oldest retained byte or wrap past end. */
static uint64_t locate(const unsigned char *ring, uint64_t from, uint64_t end, const char *literal)
{
    size_t len = strlen(literal);
    for (; end - from >= len; ++from) {
        size_t at = (size_t)(from % MU_JOB_LOG);
        size_t n = len < MU_JOB_LOG - at ? len : MU_JOB_LOG - at;
        if (!memcmp(ring + at, literal, n) && !memcmp(ring, literal + n, len - n)) return from;
    }
    return end;
}

const char *mu_jobs_page(mu_jobs_t *jobs, const char *id, int stream, uint64_t offset, const char *literal,
    unsigned char *data, size_t cap, uint64_t *first, size_t *size, mu_job_status_t *s)
{
    mu_job_t **slot = find(jobs, id), *job;
    size_t at, n;
    uint64_t end;
    if (!slot) return missing(jobs, id);
    if (!data || !first || !size || !s || (stream != 0 && stream != 1)) return stale;
    if (literal && (!*literal || strlen(literal) > MU_JOB_LITERAL)) return "Invalid log query";
    job = *slot;
    lock(job);
    sample(job, s);
    end = s->next[stream];
    if ((s->pty && stream) || offset > end) {
        unlock(job);
        return s->pty && stream ? "PTY merges stderr into stdout" : "Offset beyond current stream end";
    }
    /* The query, page and status must refer to a single sample even if
     * the background collector immediately overwrites those bytes. */
    *first = mu_job_available(offset, end);
    if (literal) *first = locate(job->logs[stream], *first, end, literal);
    *size = mu_job_length(*first, end, cap);
    at = (size_t)(*first % MU_JOB_LOG);
    n = *size < MU_JOB_LOG - at ? *size : MU_JOB_LOG - at;
    memcpy(data, job->logs[stream] + at, n);
    memcpy(data + n, job->logs[stream], *size - n);
    unlock(job);
    return NULL;
}

const char *mu_jobs_read(mu_jobs_t *jobs, const char *id, int stream, uint64_t offset,
    unsigned char *data, size_t cap, uint64_t *first, size_t *size, mu_job_status_t *s)
{
    return mu_jobs_page(jobs, id, stream, offset, NULL, data, cap, first, size, s);
}

const char *mu_jobs_send(mu_jobs_t *jobs, const char *id, const unsigned char *data, size_t size, int eof)
{
    mu_job_t **slot = find(jobs, id), *job;
    const char *error = NULL;
    if (!slot) return stale;
    if ((!size && !eof) || (size && !data) || size > MU_JOB_INPUT) return "Invalid job input size";
    job = *slot;
    lock(job);
    if (!job->status.launched || job->status.done || job->status.closed || job->stop || job->eof)
        error = "Job stdin closed";
    else if (job->status.pending) error = "Previous input still queued";
    else if (job->status.pty && eof) error = "PTY cannot half-close. Send a terminal control character or stop the job";
    else {
        if (size) memcpy(job->input, data, size);
        job->offset = 0;
        job->status.pending = size;
        job->eof = eof;
    }
    unlock(job);
    return error;
}
static void stop(mu_job_t *job)
{
    lock(job); job->stop = 1; unlock(job);
}
static int join(mu_job_t *job)
{
    if (job->joinable) {
        if (pthread_join(job->thread, NULL)) return 1;
        job->joinable = 0;
    }
    if (job->status.cleanup) {
        if (close_files(job)) return 1;
        job->status.cleanup = 0;
        if (!job->status.error) job->status.error = "Collector or initial cleanup failed";
    }
    return 0;
}
const char *mu_jobs_stop(mu_jobs_t *jobs, const char *id)
{
    mu_job_t **slot = find(jobs, id);
    if (!slot || slot >= &jobs->slots[MU_JOB_SLOTS]) return stale;
    stop(*slot);
    return join(*slot) ? cleanup : NULL;
}
static int dispose(mu_job_t **slot)
{
    mu_job_t *job = *slot;
    if (!job) return 0;
    if (join(job) || pthread_mutex_destroy(&job->lock)) return 1;
    free(job);
    *slot = NULL;
    return 0;
}
static int retire(mu_jobs_t *jobs, mu_job_t **slot)
{
    char id[MU_JOB_HANDLE];
    memcpy(id, (*slot)->id, sizeof(id));
    if (dispose(slot)) return 1;
    memcpy(jobs->retired[jobs->next_retired], id, sizeof(id));
    jobs->next_retired = (jobs->next_retired + 1) % MU_FOREGROUND_LOGS;
    return 0;
}
const char *mu_jobs_forget(mu_jobs_t *jobs, const char *id)
{
    mu_job_t **slot = find(jobs, id);
    mu_job_status_t s;
    if (!slot || mu_jobs_status(jobs, id, &s)) return stale;
    if (!s.done) return "Stop the job before forgetting it";
    if (slot >= &jobs->slots[MU_JOB_SLOTS]) return retire(jobs, slot) ? cleanup : NULL;
    return dispose(slot) ? cleanup : NULL;
}
int mu_jobs_stop_all(mu_jobs_t *jobs)
{
    int failed = 0;
    size_t i;
    if (!jobs) return 0;
    for (i = 0; i < MU_JOB_SLOTS; ++i) if (jobs->slots[i]) stop(jobs->slots[i]);
    for (i = 0; i < MU_JOB_SLOTS; ++i) if (jobs->slots[i] && join(jobs->slots[i])) failed = 1;
    return failed;
}
int mu_jobs_close(mu_jobs_t *jobs)
{
    size_t i;
    int failed = 0;
    if (!jobs) return 0;
    if (mu_jobs_stop_all(jobs)) return 1;
    if (dispose(&jobs->pending)) failed = 1;
    for (i = 0; i < SLOT_COUNT; ++i) if (dispose(&jobs->slots[i])) failed = 1;
    if (!failed) free(jobs);
    return failed;
}

int mu_foreground(mu_environment_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                  mu_execution_t *result)
{
    mu_jobs_t *jobs = env->logs;
    mu_process_t *p = &env->process;
    size_t i;
    int rc;
    if (jobs->pending || !(jobs->pending = create(jobs, 0))) return 1;
    p->job = jobs->pending;
    p->job->status.closed = 1;
    rc = mu_process_run(env, command, cancel, result);
    p->job = NULL;
    jobs->pending->status.done = 1;
    /* Only a new log reference consumes retention. No file in the
     * workspace backs these bytes, and reading never renews a slot. */
    if (rc || !mu_job_exceeds_prefix(jobs->pending)) return dispose(&jobs->pending) || rc;
    for (i = MU_JOB_SLOTS; i < SLOT_COUNT && jobs->slots[i]; ++i) {}
    if (i == SLOT_COUNT) {
        --i;
        if (retire(jobs, &jobs->slots[i])) return 1;
    }
    for (; i > MU_JOB_SLOTS; --i) jobs->slots[i] = jobs->slots[i - 1];
    strcpy(result->log, jobs->pending->id);
    jobs->slots[MU_JOB_SLOTS] = jobs->pending;
    jobs->pending = NULL;
    return 0;
}
