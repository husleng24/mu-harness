#ifndef MU_COLLECTOR_H
#define MU_COLLECTOR_H
#include "internal.h"
void mu_job_launched(mu_job_t *job, uint64_t deadline);
void mu_job_append(mu_job_t *job, int stream, const unsigned char *bytes, size_t size);
int mu_job_flush(mu_job_t *job, int *fd);
void mu_job_result(mu_job_t *job, const mu_execution_t *result, int cleanup_failed);
#endif
