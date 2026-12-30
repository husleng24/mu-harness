#include "provider.h"
#include <string.h>

mu_provider_failure_t mu_provider_failure(mu_provider_report_t report,
    size_t dispatch, mu_bytes_t diagnostic)
{
    const char *stage = report.failure_code ? report.failure_code(diagnostic) : "unknown";
    mu_provider_failure_t f = {.stage=stage, .http="unknown"};
    if (!dispatch) return f;
    if (report.attempts == dispatch) {
        f.http = "attempted";
        if (report.status >= 100 && report.status <= 599) f.status = report.status;
        if (!strcmp(stage, "http")) f.rejection = f.status;
    } else if (report.attempts == dispatch - 1) {
        /* Local failures may leave the preceding dispatch's status intact. */
        f.unsent = !strcmp(stage, "unsent");
        if (f.unsent || !strcmp(stage, "request") || !strcmp(stage, "request_capacity") ||
            !strcmp(stage, "http_budget")) f.http = "not_sent";
    }
    return f;
}
