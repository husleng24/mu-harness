#include "jobs_internal.h"
#include "shared/text.h"
#include <inttypes.h>

const char *mu_jobs_input(mu_jobs_t *jobs, const char *id, mu_bytes_t bytes, int eof)
{
    return mu_jobs_send(jobs, id, bytes.data, bytes.size, eof);
}

static void describe(mu_text_t *text, const char *id, const mu_job_status_t *s, int compact)
{
    mu_text_add(text, "%s %s %s exit=%d signal=%d timeout=%d stopped=%d cleanup=%s",
        id, s->done ? "ended" : s->launched ? "running" : "launching", s->pty ? "pty" : "pipes",
        s->code, s->signal, s->timeout, s->stopped, s->cleanup ? "pending" : s->done ? "done" : "active");
    if (!compact) mu_text_add(text, " readiness=unknown left_ms=%" PRIu64 " stdout=%" PRIu64
        " stderr=%" PRIu64 " queued=%zu stdin=%s incomplete=%d", s->remaining_ms, s->next[0], s->next[1],
        s->pending, s->closed ? "closed" : "open", s->incomplete);
    if (s->error) mu_text_add(text, " error=%s", s->error);
    mu_text_add(text, "\n");
}
int mu_jobs_record(mu_jobs_t *jobs, mu_receipt_t *r)
{
    size_t i;
    mu_text_t text;
    if (!r || (!mu_jobs_background(jobs) && !r->service[0])) return 0;
    text = (mu_text_t){r->resources, 0, sizeof(r->resources), 0};
    r->resources[0] = 0;
    r->live = (size_t)!!r->service_live;
    if (*r->service) mu_text_add(&text, "%s", r->service);
    for (i = 0; jobs && i < MU_JOB_SLOTS; ++i) {
        const char *handle = mu_jobs_handle(jobs, i);
        mu_job_status_t status;
        if (!handle) continue;
        if (mu_jobs_status(jobs, handle, &status)) return 1;
        if (!status.done || status.cleanup) ++r->live;
        describe(&text, handle, &status, 1);
    }
    return text.failed;
}
const char *mu_jobs_show(mu_jobs_t *jobs, const char *id, int stream, uint64_t offset,
                         char *buffer, size_t capacity)
{
    mu_text_t text = {buffer, 0, capacity, 0};
    mu_job_status_t s;
    const char *error;
    size_t i;
    if (!jobs || !buffer || !capacity) return "Job service disabled";
    mu_text_add(&text, "Task jobs    local only    start does not imply readiness\n");
    if (!id) {
        for (i = 0; i < MU_JOB_SLOTS + MU_FOREGROUND_LOGS; ++i) {
            const char *handle = mu_jobs_handle(jobs, i);
            if (!handle) continue;
            error = mu_jobs_status(jobs, handle, &s);
            if (error) return error;
            if (i >= MU_JOB_SLOTS) mu_text_add(&text, "Foreground log   ");
            describe(&text, handle, &s, 0);
        }
        mu_text_add(&text, "/jobs read ID stdout|stderr OFFSET   /jobs forget ID\n");
        if (mu_jobs_background(jobs))
            mu_text_add(&text, "/jobs input ID LINE   /jobs eof ID   /jobs stop ID   PTYs merge streams and may echo. Never enter secrets.\n");
    } else {
        unsigned char data[4096];
        uint64_t first;
        size_t count;
        error = mu_jobs_read(jobs, id, stream, offset, data, sizeof(data), &first, &count, &s);
        if (error) return error;
        describe(&text, id, &s, 0);
        if (first > offset) mu_text_add(&text, "Overwritten [%" PRIu64 ",%" PRIu64 ")\n", offset, first);
        mu_text_add(&text, "%s start=%" PRIu64 " next=%" PRIu64 " end=%" PRIu64 "\n",
            stream ? "stderr" : s.pty ? "merged" : "stdout", first, first + count, s.next[stream]);
        for (i = 0; i < count; ++i) {
            if (data[i] == '\n') mu_text_add(&text, "\n");
            else mu_text_escape(&text, (const char *)data + i, 1);
        }
    }
    return text.failed ? "Job display capacity exhausted" : NULL;
}
