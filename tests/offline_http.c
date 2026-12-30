#include "http_spy.h"
#include "check.h"
#include <stdio.h>
#include <string.h>

/* The trusted PTY peer supplies one JSON response or fault per request. */
void http_spy_post(const char *body)
{
    CHECK(printf("request %s\n", body) > 0 && fflush(stdout) == 0);
}

CURLcode __wrap_curl_easy_perform(CURL *curl)
{
    char raw[4096];
    size_t n;
    int incomplete;
    (void)curl;
    CHECK(spy.auth && spy.peer && spy.host && spy.redirects && spy.version);
    CHECK(strcmp(spy.url, "https://api.deepseek.com/chat/completions") == 0);
    spy.status = 0;
    if (!fgets(raw, sizeof(raw), stdin)) return CURLE_RECV_ERROR;
    n = strlen(raw);
    CHECK(n > 0 && raw[n - 1] == '\n');
    CHECK(spy.write != NULL && spy.write(raw, 1, n, spy.write_data) == n);
    incomplete = strcmp(raw, "!fault incomplete_500\n") == 0;
    spy.status = incomplete || strcmp(raw, "!fault 500\n") == 0 ? 500 : 200;
    return incomplete ? CURLE_PARTIAL_FILE : CURLE_OK;
}
