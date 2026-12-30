#include "http_spy.h"
#include "models/anthropic/anthropic_http.h"
#include "check.h"
#include <stdarg.h>
#include <string.h>

struct http_spy spy;

CURLcode __wrap_curl_easy_setopt(CURL *curl, CURLoption option, ...)
{
    va_list args;
    (void)curl;
    if (option == spy.fail_option) return CURLE_FAILED_INIT;
    va_start(args, option);
    if (option == CURLOPT_WRITEFUNCTION) spy.write = va_arg(args, write_fn);
    else if (option == CURLOPT_XFERINFOFUNCTION) spy.progress = va_arg(args, progress_fn);
    else if (option == CURLOPT_WRITEDATA) spy.write_data = va_arg(args, void *);
    else if (option == CURLOPT_XFERINFODATA) spy.progress_data = va_arg(args, void *);
    else if (option == CURLOPT_URL) {
        const char *url = va_arg(args, const char *);
        CHECK(strlen(url) < sizeof(spy.url)); strcpy(spy.url, url);
    } else if (option == CURLOPT_POSTFIELDS) {
        http_spy_post(va_arg(args, const char *));
    } else if (option == CURLOPT_HTTPHEADER) {
        struct curl_slist *node = va_arg(args, struct curl_slist *);
        for (; node != NULL; node = node->next) {
            if (strncmp(node->data, "Authorization: Bearer ", 22) == 0) {
                CHECK(strlen(node->data + 22) < sizeof(spy.credential)); strcpy(spy.credential, node->data + 22);
            }
            if (strncmp(node->data, "x-goog-api-key: ", 16) == 0) {
                spy.google = 1; CHECK(strlen(node->data + 16) < sizeof(spy.credential)); strcpy(spy.credential, node->data + 16);
            }
            if (strcmp(node->data, "Authorization: Bearer synthetic-key") == 0) spy.auth = 1;
            if (strcmp(node->data, "ChatGPT-Account-ID: synthetic-account") == 0) spy.account = 1;
            if (strcmp(node->data, "anthropic-version: " MU_ANTHROPIC_VERSION) == 0) spy.api_version = 1;
            if (strcmp(node->data, "anthropic-workspace-id: synthetic-workspace") == 0) spy.workspace = 1;
        }
    } else if (option < CURLOPTTYPE_OBJECTPOINT) {
        long value = va_arg(args, long);
        if (option == CURLOPT_SSL_VERIFYPEER) spy.peer = value == 1;
        if (option == CURLOPT_SSL_VERIFYHOST) spy.host = value == 2;
        if (option == CURLOPT_FOLLOWLOCATION) spy.redirects = value == 0;
        if (option == CURLOPT_HTTP_VERSION) spy.version = value == CURL_HTTP_VERSION_1_1;
        if (option == CURLOPT_TIMEOUT_MS) spy.timeout = value;
        if (option == CURLOPT_CONNECTTIMEOUT_MS) spy.connect = value;
    }
    va_end(args); return CURLE_OK;
}

CURLcode __wrap_curl_easy_getinfo(CURL *curl, CURLINFO info, ...)
{
    va_list args;
    long *status;
    (void)curl; CHECK(info == CURLINFO_RESPONSE_CODE);
    va_start(args, info); status = va_arg(args, long *); *status = spy.status; va_end(args);
    return spy.info_result;
}
