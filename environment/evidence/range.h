#ifndef MU_LOG_RANGE_H
#define MU_LOG_RANGE_H
#include "log.h"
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
