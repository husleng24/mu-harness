#ifndef MU_JOBS_INTERNAL_H
#define MU_JOBS_INTERNAL_H
#include "jobs.h"
#include "local_internal.h"

/* Both the live reader and a historical receipt must describe the same
 * sample. The caller has already checked that offset does not exceed end. */
static inline uint64_t mu_job_available(uint64_t offset, uint64_t end)
{
    uint64_t oldest = end > MU_JOB_LOG ? end - MU_JOB_LOG : 0;
    return offset < oldest ? oldest : offset;
}
static inline size_t mu_job_length(uint64_t start, uint64_t end, size_t cap)
{
    return end - start > cap ? cap : (size_t)(end - start);
}
/* As mu_jobs_read, optionally starting at the first complete match of a
 * validated nonempty literal. A miss returns an empty page at the sampled end. */
const char *mu_jobs_page(mu_jobs_t *jobs, const char *id, int stream, uint64_t offset, const char *literal,
    unsigned char *data, size_t cap, uint64_t *first, size_t *size, mu_job_status_t *status);

/* The collector is the only caller that touches the process or its descriptors. */
int mu_process_validate_start(const mu_action_t *action, int *pty);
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
