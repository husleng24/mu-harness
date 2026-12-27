#ifndef MU_JOBS_INTERNAL_H
#define MU_JOBS_INTERNAL_H
#include "jobs.h"
#include "local_internal.h"

/* Both the live reader and a historical receipt must describe the same
 * sample. The caller has already checked that offset does not exceed end. */
#include "evidence/range.h"
int mu_process_validate_start(const mu_action_t *action, int *pty);
int mu_jobs_validate(mu_local_operation_t operation, const mu_action_t *action);
int mu_jobs_execute(mu_jobs_t *jobs, mu_local_operation_t op, const mu_request_t *r,
    const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *out);
#endif
