#include "models/codex/auth.h"
#include "auth_fixture.h"
#include "check.h"
#include <string.h>

typedef struct {
    const char *endpoint;
    const char *body_part;
    long status;
    const char *response;
    mu_auth_result_t result;
} reply_t;

typedef struct {
    reply_t replies[8];
    size_t count, calls, random_calls, device_calls, browser_calls, waits;
    unsigned pauses[8];
    uint64_t now, wall, advance;
    int cancel, cancel_on_wait, cancel_on_post, random_failure, browser_mode;
} fixture_t;

static int cancelled(void *context) { return ((fixture_t *)context)->cancel; }
static uint64_t now_ms(void *context) { return ((fixture_t *)context)->now; }
static uint64_t wall_time(void *context) { return ((fixture_t *)context)->wall; }
static int random_bytes(void *context, unsigned char *out, size_t size)
{
    fixture_t *fixture = context;
    size_t i;
    if (fixture->random_failure) return 1;
    for (i = 0; i < size; ++i) out[i] = (unsigned char)(i + fixture->random_calls * 32);
    ++fixture->random_calls;
    return 0;
}
static mu_auth_result_t wait_ms(void *context, unsigned milliseconds)
{
    fixture_t *fixture = context;
    CHECK(fixture->waits < 8);
    fixture->pauses[fixture->waits++] = milliseconds;
    fixture->now += milliseconds;
    fixture->cancel = fixture->cancel_on_wait;
    return fixture->cancel ? MU_AUTH_CANCELLED : MU_AUTH_OK;
}
static mu_auth_result_t device(void *context, const char *url, const char *code, uint64_t deadline)
{
    fixture_t *fixture = context;
    CHECK(fixture->now < deadline);
    CHECK(strcmp(url, "https://auth.openai.com/codex/device") == 0);
    CHECK(strcmp(code, "TEST-CODE") == 0);
    ++fixture->device_calls;
    return MU_AUTH_OK;
}
static mu_auth_result_t browser(void *context, const char *url, uint64_t deadline, char *out, size_t capacity)
{
    fixture_t *fixture = context;
    const char *start = strstr(url, "&state=");
    char state[65];
    size_t size;
    int length = 0;
    CHECK(deadline == 1000 + MU_AUTH_LOGIN_MS);
    CHECK(strstr(url, "code_challenge=6oZqdX5MOLq_qBJ8vppAnT4fk6AP8UiP9zX8-Rev_9A&") != NULL);
    CHECK(strstr(url, "code_challenge_method=S256") != NULL);
    CHECK(strstr(url, "originator=mu-harness") != NULL);
    CHECK(start != NULL);
    start += 7;
    size = strcspn(start, "&");
    CHECK(size < sizeof(state));
    memcpy(state, start, size);
    state[size] = 0;
    ++fixture->browser_calls;
    switch (fixture->browser_mode) {
    case 0: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=code%%2Bwith%%26bytes&state=%s", state); break;
    case 1: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=x"); break;
    case 2: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=x&state=wrong"); break;
    case 3: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=x&state=%s&%%73tate=%s", state, state); break;
    case 4: length = snprintf(out, capacity, "http://evil.test/auth/callback?code=x&state=%s", state); break;
    case 5: length = snprintf(out, capacity, "bare-code"); break;
    case 6: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?error=access_denied&state=%s", state); break;
    case 7: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=x%%00y&state=%s", state); break;
    case 8: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=x&code=y&state=%s", state); break;
    case 9: length = snprintf(out, capacity, "http://localhost:1455/auth/callback?code=%%xx&state=%s", state); break;
    default: CHECK(0);
    }
    CHECK(length > 0 && (size_t)length < capacity);
    return MU_AUTH_OK;
}
static mu_auth_result_t post(void *context, const char *url, const char *type, const char *body,
                             uint64_t deadline, char *response, size_t capacity, size_t *size, long *status)
{
    fixture_t *fixture = context;
    const reply_t *reply;
    CHECK(fixture->calls < fixture->count && fixture->now < deadline);
    reply = &fixture->replies[fixture->calls++];
    CHECK(strstr(url, reply->endpoint) != NULL);
    CHECK(strstr(body, reply->body_part) != NULL);
    CHECK(strcmp(type, strstr(url, "/oauth/token") != NULL ?
        "application/x-www-form-urlencoded" : "application/json") == 0);
    if (strstr(body, "code_verifier=") != NULL)
        CHECK(strstr(body, "code_verifier=" AUTH_TEST_VERIFIER) != NULL);
    fixture->now += fixture->advance;
    if (fixture->cancel_on_post) fixture->cancel = 1;
    if (reply->result != MU_AUTH_OK) return reply->result;
    *size = strlen(reply->response);
    CHECK(*size < capacity);
    memcpy(response, reply->response, *size);
    *status = reply->status;
    return MU_AUTH_OK;
}
static mu_auth_io_t initialize(fixture_t *fixture)
{
    mu_auth_io_t io = { fixture, cancelled, now_ms, wall_time, random_bytes, wait_ms, device, browser, post };
    *fixture = (fixture_t){0};
    fixture->now = 1000;
    fixture->wall = 1700000000;
    return io;
}
static void add(fixture_t *fixture, const char *endpoint, const char *body, long status, const char *response)
{
    reply_t reply = { endpoint, body, status, response, MU_AUTH_OK };
    CHECK(fixture->count < 8);
    fixture->replies[fixture->count++] = reply;
}
static void unchanged(const mu_auth_io_t *io, mu_auth_method_t method, mu_auth_result_t expected)
{
    mu_auth_credential_t credential;
    unsigned char before[sizeof(credential)];
    memset(&credential, 0xa5, sizeof(credential));
    memcpy(before, &credential, sizeof(credential));
    CHECK(mu_auth_login(io, method, &credential) == expected);
    CHECK(memcmp(before, &credential, sizeof(credential)) == 0);
}
static void test_browser(void)
{
    fixture_t fixture;
    mu_auth_io_t io = initialize(&fixture);
    mu_auth_credential_t credential;
    int mode;
    add(&fixture, "/oauth/token", "code=code%2Bwith%26bytes", 200, AUTH_TEST_TOKEN);
    CHECK(mu_auth_login(&io, MU_AUTH_BROWSER, &credential) == MU_AUTH_OK);
    CHECK(strcmp(credential.access, AUTH_TEST_ACCESS) == 0);
    CHECK(strcmp(credential.refresh, "refresh+one&two") == 0);
    CHECK(strcmp(credential.account_id, "test-account") == 0 && credential.expires_at == 1700003600);
    CHECK(fixture.calls == 1 && fixture.browser_calls == 1 && fixture.device_calls == 0);
    for (mode = 1; mode <= 9; ++mode) {
        io = initialize(&fixture);
        fixture.browser_mode = mode;
        unchanged(&io, MU_AUTH_BROWSER, mode == 6 ? MU_AUTH_DENIED : MU_AUTH_PROTOCOL);
        CHECK(fixture.calls == 0);
    }
    io = initialize(&fixture);
    fixture.random_failure = 1;
    unchanged(&io, MU_AUTH_BROWSER, MU_AUTH_IO);
    CHECK(fixture.browser_calls == 0 && fixture.calls == 0);
}
static void test_device(void)
{
    fixture_t fixture;
    mu_auth_io_t io = initialize(&fixture);
    mu_auth_credential_t credential;
    add(&fixture, "/usercode", "client_id", 200, AUTH_TEST_DEVICE);
    add(&fixture, "/deviceauth/token", "device-id", 403, "");
    add(&fixture, "/deviceauth/token", "TEST-CODE", 429, "{\"error\":\"slow_down\"}");
    add(&fixture, "/deviceauth/token", "TEST-CODE", 200, AUTH_TEST_CODE);
    add(&fixture, "/oauth/token", "redirect_uri=https%3A%2F%2Fauth.openai.com%2Fdeviceauth%2Fcallback", 200, AUTH_TEST_TOKEN);
    CHECK(mu_auth_login(&io, MU_AUTH_DEVICE, &credential) == MU_AUTH_OK);
    CHECK(fixture.calls == 5 && fixture.device_calls == 1 && fixture.browser_calls == 0);
    CHECK(fixture.waits == 3 && fixture.pauses[0] == 5000 && fixture.pauses[1] == 5000 && fixture.pauses[2] == 10000);
    CHECK(strcmp(credential.account_id, "test-account") == 0);
    io = initialize(&fixture);
    add(&fixture, "/usercode", "client_id", 200, "{\"device_auth_id\":\"id\\\"\\\\x\",\"user_code\":\"TEST-CODE\",\"interval\":1}");
    add(&fixture, "/deviceauth/token", "id\\\"\\\\x", 400, "{\"error\":\"access_denied\"}");
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_DENIED);
    CHECK(fixture.calls == 2);
    io = initialize(&fixture);
    add(&fixture, "/usercode", "client_id", 200, "{\"device_auth_id\":\"x\",\"user_code\":\"TEST-CODE\",\"interval\":450}");
    add(&fixture, "/deviceauth/token", "TEST-CODE", 404, "");
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_TIMEOUT);
    CHECK(fixture.calls == 2 && fixture.now == 1000 + MU_AUTH_LOGIN_MS);
}
static void test_failures_and_cancellation(void)
{
    fixture_t fixture;
    mu_auth_io_t io;
    const char *invalid[] = {
        "{}", "[]", AUTH_TEST_TOKEN " trailing", "{\"expires_in\":-1}",
        "{\"access_token\":\"" AUTH_TEST_ACCESS "\",\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"r\",\"expires_in\":3600}",
        "{\"access_token\":\"a\\u0000b\",\"refresh_token\":\"r\",\"expires_in\":3600}",
        "{\"access_token\":\"bad.jwt.payload\",\"refresh_token\":\"r\",\"expires_in\":3600}",
        "{\"access_token\":\"\xc0\xaf\",\"refresh_token\":\"r\",\"expires_in\":3600}",
        "{\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"r\",\"expires_in\":18446744073709551615}"
    };
    size_t i;
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        io = initialize(&fixture);
        add(&fixture, "/oauth/token", "code=", 200, invalid[i]);
        unchanged(&io, MU_AUTH_BROWSER, MU_AUTH_PROTOCOL);
        CHECK(fixture.calls == 1);
    }
    io = initialize(&fixture);
    add(&fixture, "/usercode", "client_id", 500, "secret must never be logged");
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_HTTP);
    CHECK(fixture.calls == 1 && fixture.device_calls == 0);
    io = initialize(&fixture);
    add(&fixture, "/usercode", "client_id", 200, AUTH_TEST_DEVICE);
    add(&fixture, "/deviceauth/token", "TEST-CODE", 500, "{\"error\":\"slow_down\"}");
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_HTTP);
    CHECK(fixture.calls == 2);
    io = initialize(&fixture);
    fixture.cancel = 1;
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_CANCELLED);
    CHECK(fixture.calls == 0 && fixture.random_calls == 0);
    io = initialize(&fixture);
    fixture.cancel_on_wait = 1;
    add(&fixture, "/usercode", "client_id", 200, AUTH_TEST_DEVICE);
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_CANCELLED);
    CHECK(fixture.calls == 1);
    io = initialize(&fixture);
    fixture.cancel_on_post = 1;
    add(&fixture, "/oauth/token", "code=", 200, AUTH_TEST_TOKEN);
    unchanged(&io, MU_AUTH_BROWSER, MU_AUTH_CANCELLED);
    io = initialize(&fixture);
    fixture.advance = MU_AUTH_LOGIN_MS;
    add(&fixture, "/usercode", "client_id", 200, AUTH_TEST_DEVICE);
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_TIMEOUT);
    CHECK(fixture.device_calls == 0);
    io = initialize(&fixture);
    fixture.now = UINT64_MAX - 1;
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_IO);
    io = initialize(&fixture);
    add(&fixture, "/usercode", "client_id", 200, "");
    fixture.replies[0].result = MU_AUTH_CAPACITY;
    unchanged(&io, MU_AUTH_DEVICE, MU_AUTH_CAPACITY);
    unchanged(NULL, MU_AUTH_DEVICE, MU_AUTH_INVALID);
    unchanged(&io, (mu_auth_method_t)99, MU_AUTH_INVALID);
}
static void test_refresh_and_cache(void)
{
    fixture_t fixture;
    mu_auth_io_t io = initialize(&fixture);
    mu_auth_credential_t credential, decoded;
    unsigned char before[sizeof(credential)];
    char json[MU_AUTH_JSON_CAP + 1u], cache[] = AUTH_TEST_CACHE;
    size_t size = 99;
    CHECK(mu_auth_decode(cache, strlen(cache), &credential) == MU_AUTH_OK);
    strcpy(credential.refresh, "refresh+one&two");
    add(&fixture, "/oauth/token", "refresh_token=refresh%2Bone%26two", 200, AUTH_TEST_TOKEN);
    CHECK(mu_auth_refresh(&io, &credential, &credential) == MU_AUTH_OK);
    CHECK(fixture.calls == 1 && fixture.browser_calls == 0 && fixture.device_calls == 0);
    CHECK(mu_auth_encode(&credential, json, sizeof(json), &size) == MU_AUTH_OK);
    CHECK(mu_auth_decode(json, size, &decoded) == MU_AUTH_OK);
    CHECK(strcmp(decoded.access, credential.access) == 0 && strcmp(decoded.refresh, credential.refresh) == 0);
    CHECK(decoded.expires_at == credential.expires_at);
    json[0] = 'x';
    size = 99;
    CHECK(mu_auth_encode(&credential, json, 1, &size) == MU_AUTH_CAPACITY);
    CHECK(json[0] == 'x' && size == 99);
    io = initialize(&fixture);
    add(&fixture, "/oauth/token", "grant_type=refresh_token", 401, "do-not-log");
    memcpy(before, &credential, sizeof(credential));
    CHECK(mu_auth_refresh(&io, &credential, &credential) == MU_AUTH_HTTP);
    CHECK(memcmp(before, &credential, sizeof(credential)) == 0 && fixture.calls == 1);
    CHECK(mu_auth_decode(cache, strlen(cache) - 1, &credential) == MU_AUTH_PROTOCOL);
    CHECK(memcmp(before, &credential, sizeof(credential)) == 0);
    CHECK(mu_auth_decode(cache, MU_AUTH_JSON_CAP + 1u, &credential) == MU_AUTH_CAPACITY);
    CHECK(memcmp(before, &credential, sizeof(credential)) == 0);
    {
        char duplicate[] = "{\"version\":1," AUTH_TEST_CACHE;
        /* Remove the second opening brace, leaving an otherwise valid document
         * whose duplicate version field is the only defect.
         */
        char *brace = strchr(duplicate + 1, '{');
        CHECK(brace != NULL);
        memmove(brace, brace + 1, strlen(brace));
        CHECK(mu_auth_decode(duplicate, strlen(duplicate), &credential) == MU_AUTH_PROTOCOL);
        CHECK(memcmp(before, &credential, sizeof(credential)) == 0);
    }
    strcpy(credential.account_id, "another-account");
    CHECK(mu_auth_encode(&credential, json, sizeof(json), &size) == MU_AUTH_INVALID);
}
int main(void)
{
    test_browser();
    test_device();
    test_failures_and_cancellation();
    test_refresh_and_cache();
    puts("auth: all checks passed (synthetic credentials, no network)");
    return 0;
}
