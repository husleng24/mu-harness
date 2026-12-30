#ifndef MU_TEST_HTTP_SPY_H
#define MU_TEST_HTTP_SPY_H

#include "shared/http.h"
#include <curl/curl.h>
#include <stdint.h>

/* Intercept only the libcurl boundary. Production setup, buffers, progress,
 * budgets and provider headers run unchanged; perform cannot reach a network.
 */
typedef size_t (*write_fn)(char *, size_t, size_t, void *);
typedef int (*progress_fn)(void *, curl_off_t, curl_off_t, curl_off_t, curl_off_t);
struct http_spy {
    write_fn write;
    progress_fn progress;
    void *write_data, *progress_data;
    int cancel, cancel_during, overflow, performs, peer, host, redirects, version, auth, account, api_version, workspace;
    CURLoption fail_option;
    CURLcode result, info_result;
    long status, timeout, connect;
    int google, offer_action;
    uint32_t expected_tokens;
    const char *effort;
    char url[256], credential[MU_HTTP_KEY_CAP];
};

extern struct http_spy spy;

/* Each fixture handles the borrowed request body and supplies its own perform. */
void http_spy_post(const char *body);

#endif
