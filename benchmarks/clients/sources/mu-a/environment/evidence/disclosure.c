#define _GNU_SOURCE
#include "internal.h"
#include "evidence/range.h"
#include <stdlib.h>
#include <string.h>
#ifdef __linux__
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#endif

const char *mu_log_prepare(mu_jobs_t *jobs, const mu_log_span_t *source, mu_command_t *command,
                           mu_disclosure_t *facts)
{
#ifdef __linux__
    mu_job_status_t status = {0};
    unsigned char *data;
    uint64_t first;
    size_t n;
    int fd, copy = -1;
    const char *error;
    if (!memchr(source->job, 0, sizeof(source->job)) || !mu_job_handle_valid(source->job) || !source->length ||
        source->length > MU_JOB_LOG || source->offset > UINT64_MAX - source->length || source->stream < 0 ||
        source->stream > 1 || mu_jobs_background(jobs))
        return "invalid_evidence";
    facts->source = *source;
    data = malloc(source->length);
    if (!data) return "evidence_capacity";
    error =
        mu_jobs_read(jobs, source->job, source->stream, source->offset, data, source->length, &first, &n, &status);
    /* This owner publishes only sealed foreground handles. An out-of-range
     * read still samples their status, unlike an expired or unknown handle. */
    facts->sampled = status.done;
    facts->end = status.next[source->stream];
    facts->retained_from = mu_job_available(0, facts->end);
    facts->incomplete = status.incomplete;
    if (error) goto done;
    error = "evidence_gap";
    if (first != source->offset || n != source->length || !status.done || status.cleanup || status.incomplete)
        goto done;
    /* bwrap consumes a private, exact-length file, not the ring or a path
     * that could be exchanged between approval and launch. */
    error = "evidence_snapshot";
    fd = memfd_create("mu-span", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0) goto done;
    if (write(fd, data, n) == (ssize_t)n && !lseek(fd, 0, SEEK_SET) &&
        !fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL))
        copy = fcntl(fd, F_DUPFD_CLOEXEC, 5);
    if (close(fd) || copy < 0) {
        if (copy >= 0) (void)close(copy);
        goto done;
    }
    command->evidence = copy;
    facts->prepared = 1;
    error = NULL;
done:
    free(data);
    return error;
#else
    (void)jobs;
    (void)source;
    (void)command;
    (void)facts;
    return "evidence_disabled";
#endif
}
