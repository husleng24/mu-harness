#include "http.h"
#include <curl/curl.h>
#include <openssl/crypto.h>
#include <string.h>

typedef struct {
    char *data;
    size_t capacity, used;
    int oversized;
    const mu_cancel_t *cancel;
    const mu_http_receiver_t *receiver;
    CURL *curl;
} transfer_t;
static int cancelled(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
static size_t receive(char *data, size_t size, size_t count, void *context)
{
    transfer_t *t = context;
    size_t bytes;
    if (size != 0 && count > (size_t)-1 / size) { t->oversized = 1; return 0; }
    bytes = size * count;
    if (bytes > t->capacity - t->used) { t->oversized = 1; return 0; }
    if (bytes != 0) memcpy(t->data + t->used, data, bytes);
    t->used += bytes;
    if (bytes && t->receiver && !cancelled(t->cancel)) {
        long status;
        if (curl_easy_getinfo(t->curl, CURLINFO_RESPONSE_CODE, &status) == CURLE_OK && status == 200)
            t->receiver->received(t->receiver->context, t->used);
    }
    return bytes;
}
static int progress(void *context, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d)
{
    transfer_t *t = context;
    (void)a; (void)b; (void)c; (void)d;
    return cancelled(t->cancel);
}
int mu_http_header_value(const char *value, size_t capacity)
{
    size_t i;
    if (value == NULL) return 0;
    for (i = 0; i < capacity; ++i) {
        if (value[i] == 0) return i != 0;
        if ((unsigned char)value[i] < 33 || (unsigned char)value[i] > 126) return 0;
    }
    return 0;
}
mu_http_result_t mu_http_post(mu_http_state_t *state, const char *url,
    const char *const *lines, size_t count, const char *body,
    const mu_cancel_t *cancel, char *response, size_t capacity, size_t *size, long *status,
    const mu_http_receiver_t *receiver)
{
    transfer_t t = {response, capacity, 0, 0, cancel, receiver, NULL};
    struct curl_slist *headers = NULL, *node;
    CURL *curl = NULL;
    CURLcode code, info;
    size_t i, j;
    mu_http_result_t rc = MU_HTTP_ERROR;
    if (state == NULL) return rc;
    state->status = 0;
    if (cancel == NULL || (receiver && !receiver->received)) return rc;
    if (cancelled(cancel)) return MU_HTTP_CANCELLED;
    if (state->calls >= state->limit) return MU_HTTP_BUDGET;
    if (url == NULL || strncmp(url, "https://", 8) != 0 || strchr(url, '@') != NULL ||
        body == NULL || response == NULL || size == NULL || status == NULL || capacity == 0 ||
        state->timeout_ms <= 0 || count > 8 || (count != 0 && lines == NULL)) return rc;
    for (i = 0; i < count; ++i) {
        struct curl_slist *next;
        if (lines[i] == NULL) goto done;
        for (j = 0; j < 32768 && lines[i][j]; ++j)
            if ((unsigned char)lines[i][j] < 32 || (unsigned char)lines[i][j] > 126) goto done;
        if (j == 0 || j == 32768) goto done;
        next = curl_slist_append(headers, lines[i]);
        if (next == NULL) goto done;
        headers = next;
    }
    curl = curl_easy_init();
    if (curl == NULL) goto done;
    t.curl = curl;
#define SET(option, value) do { if (curl_easy_setopt(curl, option, value) != CURLE_OK) goto done; } while (0)
    SET(CURLOPT_URL, url);
#if LIBCURL_VERSION_NUM >= 0x075500
    SET(CURLOPT_PROTOCOLS_STR, "https");
#else
    SET(CURLOPT_PROTOCOLS, (long)CURLPROTO_HTTPS);
#endif
    /* Fresh handles and HTTP/1.1 avoid stale-connection reuse and HTTP/2's
     * internal REFUSED_STREAM/GOAWAY replays outside the attempt counter.
     */
    SET(CURLOPT_HTTP_VERSION, (long)CURL_HTTP_VERSION_1_1);
    SET(CURLOPT_FOLLOWLOCATION, 0L);
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_TIMEOUT_MS, state->timeout_ms);
    SET(CURLOPT_CONNECTTIMEOUT_MS, state->timeout_ms < 10000 ? state->timeout_ms : 10000L);
    SET(CURLOPT_HTTPHEADER, headers);
    SET(CURLOPT_POSTFIELDS, body);
    SET(CURLOPT_WRITEFUNCTION, receive);
    SET(CURLOPT_WRITEDATA, (void *)&t);
    SET(CURLOPT_NOPROGRESS, 0L);
    SET(CURLOPT_XFERINFOFUNCTION, progress);
    SET(CURLOPT_XFERINFODATA, (void *)&t);
    SET(CURLOPT_USERAGENT, "mu-harness/0.1");
#undef SET
    if (cancelled(cancel)) { rc = MU_HTTP_CANCELLED; goto done; }
    ++state->calls;
    code = curl_easy_perform(curl);
    info = curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &state->status);
    if (info != CURLE_OK || state->status < 100 || state->status > 599) state->status = 0;
    if (t.oversized) rc = MU_HTTP_CAPACITY;
    else if (cancelled(cancel)) rc = MU_HTTP_CANCELLED;
    else if (code == CURLE_OPERATION_TIMEDOUT) rc = MU_HTTP_TIMEOUT;
    /* Headers can precede a broken body. An early receive error without
     * evidence of a response remains an unclassified transport failure. */
    else if (code == CURLE_PARTIAL_FILE || (code == CURLE_RECV_ERROR && (state->status || t.used)))
        rc = MU_HTTP_INCOMPLETE;
    else if (code == CURLE_OK && state->status >= 200) { *size = t.used; *status = state->status; rc = MU_HTTP_OK; }
done:
    if (curl != NULL) curl_easy_cleanup(curl);
    for (node = headers; node != NULL; node = node->next) OPENSSL_cleanse(node->data, strlen(node->data));
    curl_slist_free_all(headers);
    return rc;
}
mu_http_result_t mu_http_key_post(mu_http_state_t *state, const char *url, const char *prefix,
    const char *key, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    char authorization[MU_HTTP_KEY_CAP + 64u];
    const char *headers[] = { authorization, "Content-Type: application/json", "Accept: application/json" };
    size_t prefix_size;
    mu_http_result_t rc;
    state->status = 0;
    if (cancelled(cancel)) return MU_HTTP_CANCELLED;
    if (state->calls >= state->limit) return MU_HTTP_BUDGET;
    prefix_size = strlen(prefix);
    if (prefix_size > 64 || !mu_http_header_value(key, MU_HTTP_KEY_CAP)) return MU_HTTP_ERROR;
    memcpy(authorization, prefix, prefix_size);
    memcpy(authorization + prefix_size, key, strlen(key) + 1);
    rc = mu_http_post(state, url, headers, 3, body, cancel, response, capacity, size, status, NULL);
    OPENSSL_cleanse(authorization, sizeof(authorization));
    return rc;
}
