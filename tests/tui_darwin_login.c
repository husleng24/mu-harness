#include "models/codex/auth.h"
#include "check.h"

/* Replace login at link time, retaining the real bounded prompt and
 * cancellation waits. No network or credentials are used. */
mu_auth_result_t mu_test_login(const mu_auth_io_t *io, mu_auth_method_t method,
                               mu_auth_credential_t *credential)
{
    uint64_t now = io->now_ms(io->context);
    (void)credential;
    CHECK(method == MU_AUTH_DEVICE && now < UINT64_MAX - 5000u);
    CHECK(io->device(io->context, "https://example.invalid/", "TEST-CODE", now + 5000u) == MU_AUTH_OK);
    CHECK(io->wait(io->context, 5000u) == MU_AUTH_CANCELLED);
    return MU_AUTH_CANCELLED;
}
