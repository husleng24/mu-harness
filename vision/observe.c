/* Disposable verification only. This link-time observer never reads the
 * credential or changes the request. No live call without an exact match
 * to a previously inspected, credential-free request for the same case. */
#define _POSIX_C_SOURCE 200809L
#include "models/deepseek/deepseek_http.h"
#include "shared/json.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

mu_http_result_t __real_mu_deepseek_post(void *, const char *, const mu_cancel_t *, char *, size_t, size_t *, long *);

static int same(FILE *input, const char *body)
{
    unsigned char bytes[4096];
    size_t n, left = strlen(body);
    while ((n = fread(bytes, 1, sizeof(bytes), input))) {
        if (n > left || memcmp(bytes, body, n)) return 0;
        left -= n; body += n;
    }
    return !left && feof(input) && !ferror(input);
}

mu_http_result_t __wrap_mu_deepseek_post(void *context, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    static const char sample[] = "{\"id\":\"inspect\",\"choices\":[{\"index\":0,\"finish_reason\":\"stop\","
        "\"message\":{\"role\":\"assistant\",\"content\":\"OFFLINE_ONLY\"}}]}";
    const char *path = getenv("MU_CHECK_REQUEST"), *mode = getenv("MU_CHECK_MODE");
    const char *report = getenv("MU_CHECK_REPORT");
    mu_deepseek_http_t *t = context;
    mu_http_result_t rc;
    mu_json_t parsed = {0};
    const char *model = "unknown", *answer = "other";
    int matches;
    size_t input = 0, output = 0;
    FILE *f;
    if (!path || !mode || !report || t->http.limit != 1 || t->http.calls) return MU_HTTP_BUDGET;
    if (!strcmp(mode, "inspect")) {
        f = fopen(path, "wx");
        if (!f) return MU_HTTP_ERROR;
        matches = fputs(body, f) >= 0;
        if (fclose(f) || !matches || capacity < sizeof(sample)) return MU_HTTP_ERROR;
        memcpy(response, sample, sizeof(sample));
        *size = sizeof(sample) - 1; *status = t->http.status = 200;
        ++t->http.calls;
        return MU_HTTP_OK;
    }
    if (strcmp(mode, "live") || !(f = fopen(path, "r"))) return MU_HTTP_ERROR;
    matches = same(f, body);
    if (fclose(f) || !matches || !(f = fopen(report, "wx"))) return MU_HTTP_ERROR;
    rc = __real_mu_deepseek_post(context, body, cancel, response, capacity, size, status);
    if (rc == MU_HTTP_OK && *status == 200 && mu_json_read(&parsed, response, *size, capacity)) {
        yyjson_val *root = yyjson_doc_get_root(parsed.doc);
        yyjson_val *usage = yyjson_obj_get(root, "usage");
        yyjson_val *choice = yyjson_arr_get_first(yyjson_obj_get(root, "choices"));
        const char *id = mu_json_string(yyjson_obj_get(root, "model"));
        const char *s = mu_json_string(yyjson_obj_get(yyjson_obj_get(choice, "message"), "content"));
        if (id && !strncmp(id, "deepseek-", 9) && strlen(id) <= 96 &&
            strspn(id, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_") == strlen(id)) model = id;
        if (s && (!strcmp(s, "无图") || (strlen(s) == 4 && strspn(s, "0123456789") == 4))) answer = s;
        input = (size_t)yyjson_get_uint(yyjson_obj_get(usage, "prompt_tokens"));
        output = (size_t)yyjson_get_uint(yyjson_obj_get(usage, "completion_tokens"));
    }
    fprintf(f, "{\"calls\":%zu,\"http\":%ld,\"transport\":%d,\"request_bytes\":%zu,\"model\":\"%s\","
        "\"answer\":\"%s\",\"input_tokens\":%zu,\"output_tokens\":%zu}\n",
        t->http.calls, t->http.status, (int)rc, strlen(body), model, answer, input, output);
    fclose(f);
    mu_json_close(&parsed);
    return rc;
}
