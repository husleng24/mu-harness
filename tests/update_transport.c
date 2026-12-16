/* Offline GET boundary for the two test CLIs. Never linked into mu. */
#define _POSIX_C_SOURCE 200809L
#include "update/transport.h"
#include "check.h"
#include <openssl/evp.h>
#include <string.h>
#include <unistd.h>

struct mu_update_transfer {
    FILE *stream;
    int manifest;
    mu_update_sink_fn sink;
    void *context;
    const volatile sig_atomic_t *stop;
};

static void fixture(char path[4096], const char *file)
{
    const char *home = getenv("HOME");
    int n;
    CHECK(home && *home == '/');
    n = snprintf(path, 4096, "%s/feed/%s", home, file);
    CHECK(n > 0 && n < 4096);
}

static int enabled(const char *file)
{
    char path[4096];
    fixture(path, file);
    return access(path, F_OK) == 0;
}

/* RFC 8032 section 7.1, test 1. The public test vector signs only fixtures.
 * The normal manifest verifier sees exactly the same bytes as in production. */
static int send_manifest(mu_update_transfer_t *transfer)
{
    static const unsigned char seed[32] = {
        0x9d,0x61,0xb1,0x9d,0xef,0xfd,0x5a,0x60,0xba,0x84,0x4a,0xf4,0x92,0xec,0x2c,0xc4,
        0x44,0x49,0xc5,0x69,0x7b,0x32,0x69,0x19,0x70,0x3b,0xac,0x03,0x1c,0xae,0x7f,0x60
    };
    EVP_PKEY *key = EVP_PKEY_new_raw_private_key(EVP_PKEY_ED25519, NULL, seed, sizeof(seed));
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    unsigned char body[3072], encoded[4097], sig[64], signature[89];
    char json[4352];
    size_t n = fread(body, 1, sizeof(body), transfer->stream), length = sizeof(sig);
    int count;
    CHECK(n > 0 && feof(transfer->stream) && !ferror(transfer->stream));
    CHECK(key && ctx && EVP_DigestSignInit(ctx, NULL, NULL, NULL, key) == 1);
    CHECK(EVP_DigestSign(ctx, sig, &length, body, n) == 1 && length == sizeof(sig));
    EVP_MD_CTX_free(ctx);
    EVP_PKEY_free(key);
    if (enabled("bad-signature")) sig[0] ^= 1;
    CHECK(EVP_EncodeBlock(encoded, body, (int)n) > 0);
    CHECK(EVP_EncodeBlock(signature, sig, 64) == 88);
    count = snprintf(json, sizeof(json), "{\"payload\":\"%s\",\"signature\":\"%s\"}",
                     (const char *)encoded, (const char *)signature);
    CHECK(count > 0 && (size_t)count < sizeof(json));
    return transfer->sink(transfer->context, json, 9) &&
           transfer->sink(transfer->context, json + 9, (size_t)count - 9);
}

const char *mu_update_start(mu_update_transfer_t **out, const char *target, const char *version,
    long timeout_ms, mu_update_sink_fn sink, void *context, const volatile sig_atomic_t *stop)
{
    char file[128] = "payload.json", path[4096];
    FILE *log;
    mu_update_transfer_t *transfer;
    *out = NULL;
    if (version) {
        int n = snprintf(file, sizeof(file), "%s-mu-%s", version, target);
        CHECK(n > 0 && (size_t)n < sizeof(file));
    }
    fixture(path, "requests");
    log = fopen(path, "a");
    CHECK(log && fprintf(log, "%s %ld\n", file, timeout_ms) > 0 && fclose(log) == 0);
    fixture(path, file);
    transfer = calloc(1, sizeof(*transfer));
    CHECK(transfer != NULL);
    transfer->stream = fopen(path, "rb");
    if (!transfer->stream) {
        free(transfer);
        return "Missing fixture";
    }
    transfer->manifest = version == NULL;
    transfer->sink = sink;
    transfer->context = context;
    transfer->stop = stop;
    *out = transfer;
    return NULL;
}

const char *mu_update_poll(mu_update_transfer_t *transfer, int wait, int *done, uint64_t *retry_after)
{
    unsigned char block[32768];
    size_t size;
    *done = 0;
    *retry_after = 0;
    if (transfer->stop && *transfer->stop) return "Cancelled";
    if (transfer->manifest) {
        if (enabled("hold")) return wait ? "Unexpected blocking check" : NULL;
        if (enabled("limited")) {
            *retry_after = 7200;
            return "Rate limited";
        }
        if (!send_manifest(transfer)) return "Manifest rejected";
        *done = 1;
    } else {
        size = fread(block, 1, sizeof(block), transfer->stream);
        if (ferror(transfer->stream)) return "Read error";
        if (size && !transfer->sink(transfer->context, block, size)) return "Download rejected";
        *done = feof(transfer->stream) != 0;
    }
    return NULL;
}

void mu_update_close(mu_update_transfer_t *transfer)
{
    if (!transfer) return;
    CHECK(fclose(transfer->stream) == 0);
    free(transfer);
}
