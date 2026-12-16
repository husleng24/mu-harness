#include "transport.h"
#include "manifest.h"
#include "shared/posix_output.h"
#include <curl/curl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RELEASES "https://github.com/husleng24/mu-harness/releases/"
#define MANIFEST "mu-update-v1.json"
#define CDN "https://release-assets.githubusercontent.com/"

struct mu_update_transfer {
    CURLM *multi;
    CURL *easy;
    int attached, redirects, binary;
    uint64_t deadline;
    size_t discarded;
    mu_update_sink_fn sink;
    void *context;
    const volatile sig_atomic_t *stop;
};

int mu_update_redirect(const char *url, int binary)
{
    static const char prefix[] = RELEASES "download/v";
    char tag[33];
    const char *slash, *s;
    size_t n;
    if (!url) return 0;
    for (s = url; *s; ++s)
        if (s - url >= 8192 || (unsigned char)*s <= 32 || (unsigned char)*s > 126 ||
            *s == '\\' || *s == '#') return 0;
    if (!strncmp(url, CDN, sizeof(CDN)-1)) return url[sizeof(CDN)-1] != 0;
    if (binary || strncmp(url, prefix, sizeof(prefix)-1)) return 0;
    url += sizeof(prefix)-1;
    slash = strchr(url, '/');
    if (!slash || strcmp(slash, "/" MANIFEST)) return 0;
    n = (size_t)(slash - url);
    if (n >= sizeof(tag)) return 0;
    memcpy(tag, url, n); tag[n] = 0;
    return mu_update_compare(tag, "0.0.0") != 2;
}

static size_t receive(char *data, size_t size, size_t count, void *user)
{
    mu_update_transfer_t *t = user;
    size_t n;
    long status;
    if (*t->stop || (size && count > SIZE_MAX / size) ||
        curl_easy_getinfo(t->easy, CURLINFO_RESPONSE_CODE, &status) != CURLE_OK) return 0;
    n = size * count;
    /* Never mix HTML redirect/error bodies with signed bytes. */
    if (status != 200) {
        if (n > MU_UPDATE_MANIFEST_MAX - t->discarded) return 0;
        t->discarded += n;
        return n;
    }
    return t->sink(t->context, data, n) ? n : 0;
}

static const char *request(mu_update_transfer_t *t, const char *url)
{
    uint64_t now = mu_posix_now_ms();
    if (now >= t->deadline) return "Update request timed out";
    if (*t->stop) return "Update cancelled";
    if (curl_easy_setopt(t->easy, CURLOPT_URL, url) != CURLE_OK ||
        curl_easy_setopt(t->easy, CURLOPT_TIMEOUT_MS, (long)(t->deadline - now)) != CURLE_OK ||
        curl_multi_add_handle(t->multi, t->easy) != CURLM_OK) return "Cannot start update request";
    t->attached = 1;
    return NULL;
}

const char *mu_update_start(mu_update_transfer_t **out, const char *target, const char *version,
    long timeout_ms, mu_update_sink_fn sink, void *context, const volatile sig_atomic_t *stop)
{
    mu_update_transfer_t *t;
    char url[256] = RELEASES "latest/download/" MANIFEST;
    uint64_t now = mu_posix_now_ms();
    const char *error = "Cannot configure secure update transfer";
    const curl_version_info_data *info;
    int n;
    *out = NULL;
    if (*stop) return "Update cancelled";
    if (timeout_ms <= 0 || now >= UINT64_MAX - (uint64_t)timeout_ms) return "Invalid update deadline";
    info = curl_version_info(CURLVERSION_NOW);
    if (!info || !(info->features & CURL_VERSION_ASYNCHDNS)) return "Updates require asynchronous DNS";
    if (version) {
        if (mu_update_compare(version, "0.0.0") == 2) return "Invalid release version";
        n = snprintf(url, sizeof(url), RELEASES "download/v%s/mu-%s", version, target);
        if (n < 0 || (size_t)n >= sizeof(url)) return error;
    }
    t = calloc(1, sizeof(*t));
    if (!t) return "Cannot allocate update transfer";
    t->deadline = now + (uint64_t)timeout_ms;
    t->sink = sink; t->context = context; t->stop = stop; t->binary = version != NULL;
    t->multi = curl_multi_init();
    t->easy = curl_easy_init();
    if (!t->multi || !t->easy) goto failed;
#define SET(option, value) do { if (curl_easy_setopt(t->easy, option, value) != CURLE_OK) goto failed; } while (0)
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_USERAGENT, "mu-harness-update");
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    SET(CURLOPT_FOLLOWLOCATION, 0L);
    SET(CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1);
    SET(CURLOPT_WRITEFUNCTION, receive);
    SET(CURLOPT_WRITEDATA, t);
    SET(CURLOPT_MAXFILESIZE_LARGE, (curl_off_t)(version ? MU_UPDATE_ASSET_MAX : MU_UPDATE_MANIFEST_MAX));
#undef SET
    error = request(t, url);
    if (!error) { *out = t; return NULL; }
failed:
    mu_update_close(t);
    return error;
}

const char *mu_update_poll(mu_update_transfer_t *t, int wait, int *done, uint64_t *retry_after)
{
    int running, remaining;
    long status = 0;
    CURLMsg *msg;
    *retry_after = 0;
    *done = 0;
    if (*t->stop) return "Update cancelled";
    if (mu_posix_now_ms() >= t->deadline) return "Update request timed out";
    if (curl_multi_perform(t->multi, &running) != CURLM_OK) return "Update transfer failed";
    if (running) {
        if (wait && curl_multi_wait(t->multi, NULL, 0, 50, NULL) != CURLM_OK)
            return "Update wait failed";
        return NULL;
    }
    msg = curl_multi_info_read(t->multi, &remaining);
    if (!msg || msg->msg != CURLMSG_DONE || msg->easy_handle != t->easy)
        return "Incomplete update response";
    if (*t->stop) return "Update cancelled";
    if (msg->data.result == CURLE_OPERATION_TIMEDOUT || mu_posix_now_ms() >= t->deadline)
        return "Update request timed out";
    if (msg->data.result != CURLE_OK ||
        curl_easy_getinfo(t->easy, CURLINFO_RESPONSE_CODE, &status) != CURLE_OK)
        return "Update transfer failed or exceeded its limit";
    if (status == 200) { *done = 1; return NULL; }
    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
        char *next = NULL;
        char url[8193];
        if (++t->redirects > 2 || curl_easy_getinfo(t->easy, CURLINFO_REDIRECT_URL, &next) != CURLE_OK ||
            !mu_update_redirect(next, t->binary)) return "Rejected update redirect";
        strcpy(url, next);
        if (curl_multi_remove_handle(t->multi, t->easy) != CURLM_OK) return "Cannot release redirect";
        t->attached = 0;
        return request(t, url);
    }
    if (status == 429 || status == 403 || status == 503) {
#if LIBCURL_VERSION_NUM >= 0x074200
        curl_off_t delay = 0;
        if (curl_easy_getinfo(t->easy, CURLINFO_RETRY_AFTER, &delay) == CURLE_OK && delay > 0)
            *retry_after = (uint64_t)delay;
#endif
        return "Release service unavailable or rate limited";
    }
    return status == 404 ? "Release file not found" : "Release service returned an HTTP error";
}

void mu_update_close(mu_update_transfer_t *t)
{
    if (!t) return;
    if (t->attached) (void)curl_multi_remove_handle(t->multi, t->easy);
    if (t->easy) curl_easy_cleanup(t->easy);
    if (t->multi) (void)curl_multi_cleanup(t->multi);
    free(t);
}
