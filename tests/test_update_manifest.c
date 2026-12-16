#include "update/manifest.h"
#include "check.h"
#include <openssl/evp.h>
#include <string.h>

static const char linux_target[] = "linux-x86_64-gnu-full-v1";
static const char mac_target[] = "macos-universal2-full-v1";
static const char payload[] =
    "{ \"schema\":1,\"project\":\"husleng24/mu-harness\",\"channel\":\"stable\",\"tag\":\"v0.10.0\","
    "\"assets\":[{\"name\":\"mu-linux-x86_64-gnu-full-v1\",\"size\":1,"
    "\"sha256\":\"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\"},"
    "{\"name\":\"mu-macos-universal2-full-v1\",\"size\":67108864,"
    "\"sha256\":\"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff\"}]}\n";

static void versions(void)
{
    static const char *invalid[] = {
        NULL, "", ".", "0.1", "0.1.", ".1.0", "1..0", "-1.2.3", "0.01.0", "01.2.3",
        "1.2.00", " 1.2.3", "1.2.3 ", "v1.2.3", "1.2.3+git", "1.2.3-rc1", "1.2.3.4",
        "4294967296.0.0", "1.4294967296.0", "1.1.4294967296", "1.1.18446744073709551616"
    };
    size_t i;
    CHECK(mu_update_compare("0.9.9", "0.10.0") == -1);
    CHECK(mu_update_compare("0.10.0", "0.9.9") == 1);
    CHECK(mu_update_compare("0.0.0", "0.0.0") == 0);
    CHECK(mu_update_compare("1.2.3", "1.2.4") == -1);
    CHECK(mu_update_compare("2.0.0", "1.4294967295.4294967295") == 1);
    CHECK(mu_update_compare("4294967295.4294967295.4294967295", "4294967295.4294967295.4294967295") == 0);
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        CHECK(mu_update_compare(invalid[i], "0.1.0") == 2);
        CHECK(mu_update_compare("9.0.0", invalid[i]) == 2);
    }
}

/* Sign each malformed payload as well, so schema checks run after real authentication. */
static size_t envelope(EVP_PKEY *key, const char *body, char *out)
{
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    unsigned char sig[64], signature[89], encoded[MU_UPDATE_MANIFEST_MAX + 1];
    size_t size = sizeof(sig), n = strlen(body);
    int count;
    CHECK(ctx && EVP_DigestSignInit(ctx, NULL, NULL, NULL, key) == 1);
    CHECK(EVP_DigestSign(ctx, sig, &size, (const unsigned char *)body, n) == 1 && size == 64);
    EVP_MD_CTX_free(ctx);
    CHECK(EVP_EncodeBlock(signature, sig, 64) == 88);
    CHECK(n <= MU_UPDATE_MANIFEST_MAX / 4 * 3);
    CHECK(EVP_EncodeBlock(encoded, (const unsigned char *)body, (int)n) > 0);
    count = snprintf(out, MU_UPDATE_MANIFEST_MAX + 1, "{\"payload\":\"%s\",\"signature\":\"%s\"}",
                     (const char *)encoded, (const char *)signature);
    CHECK(count > 0 && (size_t)count <= MU_UPDATE_MANIFEST_MAX);
    return (size_t)count;
}

static void rejected(const char *text, size_t length, const unsigned char key[32])
{
    mu_update_asset_t asset;
    unsigned char before[sizeof(asset)];
    memset(&asset, 0xa5, sizeof(asset));
    memcpy(before, &asset, sizeof(asset));
    CHECK(mu_update_manifest(text, length, key, linux_target, &asset) != NULL);
    CHECK(memcmp(before, &asset, sizeof(asset)) == 0);
}

static void invalid_payloads(EVP_PKEY *signer, const unsigned char key[32])
{
    static const struct { const char *match, *replacement; } invalid[] = {
        {"\"schema\":1", "\"schema\":1.0"}, {"\"schema\":1", "\"schema\":2"},
        {"\"schema\":1", "\"schema\":1,\"schema\":1"},
        {"\"schema\":1", "\"schema\":1,\"extra\":true"},
        {"\"project\":", "\"another\":"}, {"husleng24", "someone"}, {"stable", "nightly"},
        {"v0.10.0", "0.10.0"}, {"v0.10.0", "v0.10.0-rc1"}, {"v0.10.0", "v0.10.00"},
        {"v0.10.0", "v0.10.0\\u0000"}, {"v0.10.0", "v0.10.0\xff"},
        {"macos-universal2-full-v1", "linux-x86_64-gnu-full-v1"},
        {"mu-macos", "../mu-macos"}, {"mu-macos", "https://example.org/mu-macos"},
        {"\"size\":1", "\"size\":1,\"size\":1"}, {"\"size\":1", "\"size\":1,\"url\":\"\""},
        {"\"size\":1", "\"size\":0"}, {"\"size\":1", "\"size\":1.0"},
        {"\"size\":1", "\"size\":-1"}, {"67108864", "67108865"},
        {"67108864", "18446744073709551616"}, {"67108864", "\"2\""},
        {"\"sha256\":", "\"sha256\\u0000\":"}, {"0123", "012"}, {"0123", "01234"},
        {"ffff", "Ffff"}, {"ffff", "fffg"}, {"ffff", "ff\\u0000f"}
    };
    char body[1024], text[MU_UPDATE_MANIFEST_MAX + 1];
    size_t i, n;
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        const char *at = strstr(payload, invalid[i].match);
        int count;
        CHECK(at != NULL);
        count = snprintf(body, sizeof(body), "%.*s%s%s", (int)(at - payload), payload,
                         invalid[i].replacement, at + strlen(invalid[i].match));
        CHECK(count > 0 && (size_t)count < sizeof(body));
        n = envelope(signer, body, text);
        rejected(text, n, key);
    }
    n = envelope(signer, "{\"schema\":1,\"project\":\"husleng24/mu-harness\",\"channel\":\"stable\","
                         "\"tag\":\"v0.10.0\",\"assets\":[]}", text);
    rejected(text, n, key);
}

static void manifests(EVP_PKEY *signer, const unsigned char key[32])
{
    char text[MU_UPDATE_MANIFEST_MAX + 1], body[12193];
    unsigned char wrong[32];
    mu_update_asset_t asset;
    size_t i, n = envelope(signer, payload, text);
    char *p;
    CHECK(mu_update_manifest(text, n, key, linux_target, &asset) == NULL);
    CHECK(strcmp(asset.version, "0.10.0") == 0 && asset.size == 1);
    for (i = 0; i < sizeof(asset.sha256); ++i)
        CHECK(asset.sha256[i] == 1u + 34u * (i % 8u));
    CHECK(mu_update_manifest(text, n, key, mac_target, &asset) == NULL);
    CHECK(asset.size == 67108864);
    for (i = 0; i < sizeof(asset.sha256); ++i) CHECK(asset.sha256[i] == 255);
    CHECK(mu_update_manifest(text, n, key, NULL, &asset) != NULL);
    CHECK(mu_update_manifest(text, n, key, linux_target, NULL) != NULL);
    rejected(NULL, n, key);
    rejected(text, 0, key);
    rejected(text, n, NULL);
    memcpy(wrong, key, sizeof(wrong));
    wrong[0] ^= 1;
    rejected(text, n, wrong);
    rejected(text, n - 1, key);
    rejected(text, n + 1, key);
    p = strrchr(text, '=');
    CHECK(p != NULL && p == text + n - 3 && p[-1] == '=');
    /* Change only unused signature bits. A permissive decoder yields the same signature. */
    ++p[-2];
    rejected(text, n, key);
    --p[-2];
    p[0] = 'A';
    rejected(text, n, key);
    p[0] = '=';
    p[-4] = p[-4] == 'A' ? 'B' : 'A';
    rejected(text, n, key);
    n = envelope(signer, payload, text);
    p = strstr(text, ":\"");
    CHECK(p != NULL);
    /* Replace the first space with a newline. The document still has the
     * same meaning but is no longer the message signed by this envelope. */
    CHECK(!memcmp(p + 2, "eyAi", 4));
    memcpy(p + 2, "ewoi", 4);
    rejected(text, n, key);
    memcpy(p + 2, "eyAi", 4);
    p[2] = p[2] == 'A' ? 'B' : 'A';
    rejected(text, n, key);
    p[2] = '-';
    rejected(text, n, key);
    p[2] = ' ';
    rejected(text, n, key);
    n = envelope(signer, payload, text);
    strcpy(text + n - 1, ",\"command\":\"mu\"}");
    rejected(text, strlen(text), key);
    strcpy(text + n - 1, ",\"payload\":null}");
    rejected(text, strlen(text), key);

    strcpy(body, payload);
    p = strstr(body, "},{");
    CHECK(p != NULL);
    strcpy(p + 1, "]}");
    n = envelope(signer, body, text);
    CHECK(mu_update_manifest(text, n, key, mac_target, &asset) == NULL);
    CHECK(!asset.size && strcmp(asset.version, "0.10.0") == 0);
    for (i = 0; i < sizeof(asset.sha256); ++i) CHECK(asset.sha256[i] == 0);
    CHECK(mu_update_manifest(text, n, key, linux_target, &asset) == NULL && asset.size == 1);

    /* Signed whitespace is part of the message. The envelope need not be terminated. */
    memset(body, ' ', sizeof(body) - 1);
    memcpy(body, payload, sizeof(payload) - 1);
    body[sizeof(body) - 1] = '\0';
    n = envelope(signer, body, text);
    memset(text + n, ' ', sizeof(text) - n);
    CHECK(mu_update_manifest(text, MU_UPDATE_MANIFEST_MAX, key, linux_target, &asset) == NULL);
    rejected(text, MU_UPDATE_MANIFEST_MAX + 1, key);
}

int main(void)
{
    EVP_PKEY_CTX *ctx;
    EVP_PKEY *signer = NULL;
    unsigned char key[32];
    size_t n = sizeof(key);
    versions();
    ctx = EVP_PKEY_CTX_new_id(EVP_PKEY_ED25519, NULL);
    CHECK(ctx && EVP_PKEY_keygen_init(ctx) == 1 && EVP_PKEY_keygen(ctx, &signer) == 1);
    EVP_PKEY_CTX_free(ctx);
    CHECK(EVP_PKEY_get_raw_public_key(signer, key, &n) == 1 && n == sizeof(key));
    manifests(signer, key);
    invalid_payloads(signer, key);
    EVP_PKEY_free(signer);
    return 0;
}
