#include "manifest.h"
#include "shared/json.h"
#include <openssl/evp.h>
#include <string.h>

static int parse_version(const char *text, uint32_t parts[3])
{
    size_t i;
    if (!text) return 0;
    for (i = 0; i < 3; ++i) {
        uint32_t n = 0;
        if (*text < '0' || *text > '9') return 0;
        if (*text == '0' && text[1] >= '0' && text[1] <= '9') return 0;
        do {
            uint32_t digit = (uint32_t)(*text++ - '0');
            if (n > (UINT32_MAX - digit) / 10u) return 0;
            n = n * 10u + digit;
        } while (*text >= '0' && *text <= '9');
        parts[i] = n;
        if (i < 2 && *text++ != '.') return 0;
    }
    return *text == '\0';
}

int mu_update_compare(const char *a, const char *b)
{
    uint32_t left[3], right[3];
    size_t i;
    if (!parse_version(a, left) || !parse_version(b, right)) return 2;
    for (i = 0; i < 3; ++i) {
        if (left[i] < right[i]) return -1;
        if (left[i] > right[i]) return 1;
    }
    return 0;
}

/* DecodeBlock writes whole triples, including bytes represented by padding.
 * Round-trip to reject whitespace, alternate alphabets and nonzero pad bits. */
static size_t base64(yyjson_val *value, unsigned char *out, size_t capacity)
{
    const char *text = mu_json_string(value);
    size_t length = yyjson_get_len(value), bytes;
    unsigned char encoded[MU_UPDATE_MANIFEST_MAX + 1];
    if (!text || !length || length > MU_UPDATE_MANIFEST_MAX || length % 4 != 0) return 0;
    bytes = length / 4 * 3;
    if (bytes > capacity || EVP_DecodeBlock(out, (const unsigned char *)text, (int)length) != (int)bytes)
        return 0;
    if (text[length - 1] == '=') --bytes;
    if (text[length - 2] == '=') --bytes;
    if (EVP_EncodeBlock(encoded, out, (int)bytes) != (int)length || memcmp(encoded, text, length)) return 0;
    return bytes;
}

static int verified(const unsigned char key[32], const unsigned char signature[64],
                    const unsigned char *payload, size_t size)
{
    EVP_PKEY *public_key = EVP_PKEY_new_raw_public_key(EVP_PKEY_ED25519, NULL, key, 32);
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    int ok = public_key && ctx && EVP_DigestVerifyInit(ctx, NULL, NULL, NULL, public_key) == 1 &&
             EVP_DigestVerify(ctx, signature, 64, payload, size) == 1;
    EVP_MD_CTX_free(ctx);
    EVP_PKEY_free(public_key);
    return ok;
}

static int digest(const char *text, unsigned char out[32])
{
    static const char hex[] = "0123456789abcdef";
    size_t i;
    if (!text || strlen(text) != 64) return 0;
    for (i = 0; i < 32; ++i) {
        const char *high = strchr(hex, text[2 * i]);
        const char *low = strchr(hex, text[2 * i + 1]);
        if (!high || !low) return 0;
        out[i] = (unsigned char)((high - hex) * 16 + (low - hex));
    }
    return 1;
}

static int release(yyjson_val *root, const char *target, mu_update_asset_t *out)
{
    static const char *const names[] = {"mu-linux-x86_64-gnu-full-v1", "mu-macos-universal2-full-v1"};
    int seen[sizeof(names) / sizeof(names[0])] = {0};
    mu_update_asset_t result = {0};
    uint32_t parts[3];
    const char *project, *channel, *tag;
    yyjson_val *schema, *assets, *item;
    size_t i, count;

    /* Unique keys, exact counts and all required fields rule out extensions
     * that a v1 client might otherwise silently interpret incorrectly. */
    if (!mu_json_object(root) || yyjson_obj_size(root) != 5) return 0;
    schema = yyjson_obj_get(root, "schema");
    project = mu_json_string(yyjson_obj_get(root, "project"));
    channel = mu_json_string(yyjson_obj_get(root, "channel"));
    tag = mu_json_string(yyjson_obj_get(root, "tag"));
    assets = yyjson_obj_get(root, "assets");
    if (!yyjson_is_uint(schema) || yyjson_get_uint(schema) != 1 ||
        !project || strcmp(project, "husleng24/mu-harness") || !channel || strcmp(channel, "stable") ||
        !tag || *tag != 'v' || !parse_version(tag + 1, parts) || !yyjson_arr_size(assets)) return 0;
    /* Three uint32 components have at most 30 digits and two dots. */
    memcpy(result.version, tag + 1, strlen(tag + 1) + 1);
    yyjson_arr_foreach(assets, i, count, item) {
        const char *name;
        yyjson_val *size;
        unsigned char hash[32];
        size_t j;
        if (!mu_json_object(item) || yyjson_obj_size(item) != 3) return 0;
        name = mu_json_string(yyjson_obj_get(item, "name"));
        size = yyjson_obj_get(item, "size");
        if (!name || !yyjson_is_uint(size) || !yyjson_get_uint(size) ||
            yyjson_get_uint(size) > MU_UPDATE_ASSET_MAX ||
            !digest(mu_json_string(yyjson_obj_get(item, "sha256")), hash)) return 0;
        for (j = 0; j < sizeof(names) / sizeof(names[0]); ++j)
            if (!strcmp(name, names[j])) break;
        if (j == sizeof(names) / sizeof(names[0]) || seen[j]) return 0;
        seen[j] = 1;
        if (!strcmp(name + 3, target)) {
            result.size = yyjson_get_uint(size);
            memcpy(result.sha256, hash, sizeof(hash));
        }
    }
    *out = result;
    return 1;
}

const char *mu_update_manifest(const void *data, size_t length, const unsigned char key[32],
                               const char *target, mu_update_asset_t *out)
{
    mu_json_t json = {0};
    yyjson_val *root;
    unsigned char signature[66], payload[MU_UPDATE_MANIFEST_MAX / 4 * 3];
    size_t size;
    const char *error = "Invalid update manifest envelope";
    if (!key || !target || !*target || !out) return "Invalid update manifest arguments";
    if (!mu_json_read(&json, data, length, MU_UPDATE_MANIFEST_MAX)) goto done;
    root = yyjson_doc_get_root(json.doc);
    if (!mu_json_object(root) || yyjson_obj_size(root) != 2) goto done;
    size = base64(yyjson_obj_get(root, "payload"), payload, sizeof(payload));
    if (!size || base64(yyjson_obj_get(root, "signature"), signature, sizeof(signature)) != 64) goto done;
    mu_json_close(&json);

    /* Authenticate the original bytes before interpreting any release data. */
    error = "Update manifest signature verification failed";
    if (!verified(key, signature, payload, size)) goto done;
    error = "Invalid signed update manifest";
    if (mu_json_read(&json, payload, size, sizeof(payload)) &&
        release(yyjson_doc_get_root(json.doc), target, out)) error = NULL;
done:
    mu_json_close(&json);
    return error;
}
