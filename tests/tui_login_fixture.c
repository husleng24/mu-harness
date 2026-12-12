#define _POSIX_C_SOURCE 200809L
#include "auth_fixture.h"
#include "check.h"
#include "models/codex/auth_posix.h"
#include "shared/http.h"
#include <curl/curl.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>

/* Fail one specific terminal handoff, never the final restoration attempt. */
int __real_tcsetattr(int fd, int when, const struct termios *mode);
int __wrap_tcsetattr(int fd, int when, const struct termios *mode)
{
    const char *fault = getenv("MU_TEST_WRITE");
    if (fault != NULL && !(mode->c_lflag & ECHO)) {
        struct termios current;
        CHECK(tcgetattr(fd, &current) == 0);
        if (((mode->c_lflag & ICANON) && strcmp(fault, "begin-prompt") == 0) ||
            (!(mode->c_lflag & ICANON) && !(current.c_lflag & ECHO) && strcmp(fault, "end-prompt") == 0)) {
            errno = EIO;
            return -1;
        }
    }
    return __real_tcsetattr(fd, when, mode);
}

/* Keep the real POSIX prompt, clock, entropy, polling and credential store.
 * Force the manual browser path without reserving a port on the test host. */
int __wrap_bind(int fd, const struct sockaddr *address, socklen_t length)
{
    (void)fd; (void)address; (void)length;
    errno = EADDRINUSE;
    return -1;
}
CURLcode __wrap_curl_easy_perform(CURL *curl)
{
    (void)curl;
    CHECK(0 && "unexpected transport in offline login test");
    return CURLE_FAILED_INIT;
}
static mu_auth_result_t post(void *context, const char *url, const char *type, const char *body,
    uint64_t deadline, char *response, size_t capacity, size_t *size, long *status)
{
    const char *reply;
    (void)context; (void)type; (void)deadline;
    if (strstr(url, "/deviceauth/usercode")) {
        reply = "{\"device_auth_id\":\"fixture-id\",\"user_code\":\"TEST-CODE\",\"interval\":1}";
    } else if (strstr(url, "/deviceauth/token")) {
        CHECK(strstr(body, "fixture-id") && strstr(body, "TEST-CODE"));
        reply = AUTH_TEST_CODE;
    } else {
        CHECK(strstr(url, "/oauth/token"));
        if (strstr(body, "code=PRIVATE_MANUAL_CODE"))
            reply = "{\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"browser-fixture\",\"expires_in\":3600}";
        else {
            CHECK(strstr(body, "code=test-code"));
            reply = AUTH_TEST_TOKEN;
        }
    }
    *status = 200; *size = strlen(reply);
    CHECK(*size < capacity);
    memcpy(response, reply, *size + 1);
    return MU_AUTH_OK;
}
mu_auth_io_t __real_mu_auth_posix_io(mu_auth_posix_t *platform);
mu_auth_io_t __wrap_mu_auth_posix_io(mu_auth_posix_t *platform)
{
    mu_auth_io_t io = __real_mu_auth_posix_io(platform);
    io.post = post;
    return io;
}
mu_http_result_t __wrap_mu_http_post(mu_http_state_t *state, const char *url,
    const char *const *headers, size_t count, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status)
{
    int n;
    int followup = strstr(body, "check again") != NULL;
    (void)cancel;
    CHECK(state->calls == (size_t)followup && state->calls < state->limit && count >= 2 && strstr(url, "/codex/responses"));
    CHECK(strcmp(headers[0], "Authorization: Bearer " AUTH_TEST_ACCESS) == 0);
    CHECK(strcmp(headers[1], "ChatGPT-Account-ID: test-account") == 0);
    CHECK(strstr(body, "check fixture") && !strstr(body, "PRIVATE_MANUAL_CODE") && !strstr(body, "TEST-CODE"));
    CHECK(strstr(body, "\"model\":\"gpt-6.3-astra\"") && strstr(body, "\"reasoning\":{\"effort\":\"high\"}"));
    CHECK(!strstr(body, "reasoning_effort"));
    CHECK(strstr(body, "write_file") && strstr(body, "edit_file") && strstr(body, "run_process"));
    CHECK(!strstr(body, "input_tokens") && !strstr(body, "output_tokens"));
    n = snprintf(response, capacity,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r%zu\",\"status\":\"completed\","
        "\"usage\":{\"input_tokens\":%d,\"output_tokens\":%d},"
        "\"output\":[{\"type\":\"message\",\"id\":\"m%zu\",\"role\":\"assistant\",\"status\":\"completed\","
        "\"content\":[{\"type\":\"output_text\",\"text\":\"STORED_LOGIN_USED\"}]}]}}\n\n",
        state->calls, followup ? 2500 : 1200, followup ? 80 : 50, state->calls);
    CHECK(n > 0 && (size_t)n < capacity);
    ++state->calls;
    *status = state->status = 200;
    *size = (size_t)n;
    return MU_HTTP_OK;
}
