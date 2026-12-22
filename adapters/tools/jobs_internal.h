#ifndef MU_JOBS_INTERNAL_H
#define MU_JOBS_INTERNAL_H
#include "jobs.h"
#include "local_internal.h"

/* Both the live reader and a historical receipt must describe the same
 * sample. The caller has already checked that offset does not exceed end. */
static inline size_t mu_job_slice(uint64_t offset, uint64_t end, size_t cap, uint64_t *first)
{
    uint64_t oldest = end > MU_JOB_LOG ? end - MU_JOB_LOG : 0;
    *first = offset < oldest ? oldest : offset;
    return end - *first > cap ? cap : (size_t)(end - *first);
}

/* The collector is the only caller that touches the process or its descriptors. */
int mu_process_validate_start(const mu_action_t *action, int *pty);
/* Private foreground-only log. No workspace or background launch rights.
 * The local collection owns it through mu_jobs_close. */
mu_jobs_t *mu_jobs_log_open(void);
const char *mu_job_handle(const mu_job_t *job);
/* Only the foreground collector calls this after draining its pipes. */
int mu_job_exceeds_prefix(const mu_job_t *job);
void mu_job_launched(mu_job_t *job, uint64_t deadline);
void mu_job_append(mu_job_t *job, int stream, const unsigned char *bytes, size_t size);
int mu_job_flush(mu_job_t *job, int *fd);
void mu_job_result(mu_job_t *job, int status, int cancelled, int timed_out,
    int incomplete, int cleanup_failed, const char *error);
int mu_jobs_validate(mu_local_operation_t operation, const mu_action_t *action);
int mu_jobs_execute(mu_jobs_t *jobs, mu_local_operation_t op, const mu_request_t *r,
    const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *out);
int mu_jobs_foreground(mu_jobs_t *jobs, mu_process_t *process, mu_files_t *files,
    const mu_request_t *request, const mu_cancel_t *cancel, mu_tool_output_t *out);
#endif
