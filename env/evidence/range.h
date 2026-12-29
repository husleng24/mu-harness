#ifndef MU_LOG_RANGE_H
#define MU_LOG_RANGE_H
#include "log.h"
#include <string.h>

static inline int mu_job_handle_valid(const char *id)
{
    return id && strlen(id) == MU_JOB_HANDLE - 1u && strspn(id, "0123456789abcdef") == MU_JOB_HANDLE - 1u;
}
static inline uint64_t mu_job_available(uint64_t offset, uint64_t end)
{
    uint64_t oldest = end > MU_JOB_LOG ? end - MU_JOB_LOG : 0;
    return offset < oldest ? oldest : offset;
}
static inline size_t mu_job_length(uint64_t start, uint64_t end, size_t cap)
{
    return end - start > cap ? cap : (size_t)(end - start);
}
#endif
