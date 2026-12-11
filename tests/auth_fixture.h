#ifndef MU_AUTH_FIXTURE_H
#define MU_AUTH_FIXTURE_H
/* Fabricated bytes, not valid signed tokens or real account credentials. */
#define AUTH_TEST_ACCESS "e30.eyJodHRwczovL2FwaS5vcGVuYWkuY29tL2F1dGgiOnsiY2hhdGdwdF9hY2NvdW50X2lkIjoidGVzdC1hY2NvdW50In19.c2ln"
#define AUTH_TEST_VERIFIER "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
#define AUTH_TEST_TOKEN "{\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"refresh+one&two\",\"expires_in\":3600}"
#define AUTH_TEST_CACHE "{\"version\":1,\"provider\":\"openai-codex\",\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"refresh-one\",\"expires_at\":1700003600}"
#define AUTH_TEST_DEVICE "{\"device_auth_id\":\"device-id\",\"user_code\":\"TEST-CODE\",\"interval\":\"5\"}"
#define AUTH_TEST_CODE "{\"authorization_code\":\"test-code\",\"code_verifier\":\"" AUTH_TEST_VERIFIER "\"}"
#endif
