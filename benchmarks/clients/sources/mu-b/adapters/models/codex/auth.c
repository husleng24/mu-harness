#include "auth.h"
#include "yyjson.h"

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Public client/protocol identifiers used by Codex and Pi, not a client secret.
 * No endpoint override: a login must not send a refresh token to another origin.
 */
#define CLIENT_ID "app_EMoamEEZ73f0CkXaXp7hrann"
#define ISSUER "https://auth.openai.com"
#define REDIRECT "http://localhost:1455/auth/callback"
#define DEVICE_REDIRECT ISSUER "/deviceauth/callback"
#define CODE_CAP 2048u
#define FORM_CAP (MU_AUTH_TOKEN_CAP * 3u + 4096u)

typedef struct {
    yyjson_doc *doc;
    void *memory;
    size_t capacity;
} json_t;

typedef struct {
    char response[MU_AUTH_JSON_CAP + 1u];
    char body[FORM_CAP];
    char code[CODE_CAP];
    char verifier[129];
    char state[65];
    char redirect[MU_AUTH_URL_CAP];
    mu_auth_credential_t credential;
} work_t;

static mu_auth_result_t json_open(json_t *json, char *text, size_t size)
{
    yyjson_alc allocator;
    *json = (json_t){0};
    if (size == 0 || size > MU_AUTH_JSON_CAP) return MU_AUTH_CAPACITY;
    json->capacity = yyjson_read_max_memory_usage(size, 0);
    if (json->capacity == 0) return MU_AUTH_CAPACITY;
    json->memory = malloc(json->capacity);
    if (json->memory == NULL) return MU_AUTH_MEMORY;
    if (!yyjson_alc_pool_init(&allocator, json->memory, json->capacity)) return MU_AUTH_MEMORY;
    json->doc = yyjson_read_opts(text, size, 0, &allocator, NULL);
    return json->doc != NULL && yyjson_is_obj(yyjson_doc_get_root(json->doc))
           ? MU_AUTH_OK : MU_AUTH_PROTOCOL;
}

static void json_close(json_t *json)
{
    if (json->doc != NULL) yyjson_doc_free(json->doc);
    if (json->memory != NULL) {
        OPENSSL_cleanse(json->memory, json->capacity);
        free(json->memory);
    }
}

/* Never let duplicate keys select different credentials in different parsers. */
static yyjson_val *field(yyjson_val *object, const char *name)
{
    yyjson_obj_iter iterator;
    yyjson_val *key, *found = NULL;
    if (!yyjson_obj_iter_init(object, &iterator)) return NULL;
    while ((key = yyjson_obj_iter_next(&iterator)) != NULL) {
        if (yyjson_equals_str(key, name)) {
            if (found != NULL) return NULL;
            found = yyjson_obj_iter_get_val(key);
        }
    }
    return found;
}

static int clean_string(const char *text, size_t capacity)
{
    size_t i;
    for (i = 0; i < capacity; ++i) {
        unsigned char ch = (unsigned char)text[i];
        if (ch == 0) return i != 0;
        if (ch < 32 || ch == 127) return 0;
    }
    return 0;
}

static int string_field(yyjson_val *object, const char *name, char *out, size_t capacity)
{
    yyjson_val *value = field(object, name);
    size_t length;
    const char *text;
    if (!yyjson_is_str(value)) return 0;
    length = yyjson_get_len(value);
    text = yyjson_get_str(value);
    if (length == 0 || length >= capacity || strlen(text) != length ||
        !clean_string(text, length + 1)) return 0;
    memcpy(out, text, length + 1);
    return 1;
}

static int unreserved(unsigned char ch)
{
    return (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
           (ch >= '0' && ch <= '9') || ch == '-' || ch == '_' || ch == '.' || ch == '~';
}

static int form_add(char *body, size_t capacity, const char *key, const char *value)
{
    static const char hex[] = "0123456789ABCDEF";
    size_t used = strlen(body), length = strlen(key), i;
    if (capacity - used <= length + 2) return 0;
    if (used != 0) body[used++] = '&';
    memcpy(body + used, key, length);
    used += length;
    body[used++] = '=';
    for (i = 0; value[i] != 0; ++i) {
        unsigned char ch = (unsigned char)value[i];
        size_t need = unreserved(ch) ? 1u : 3u;
        if (capacity - used <= need) return 0;
        if (need == 1) body[used++] = (char)ch;
        else {
            body[used++] = '%';
            body[used++] = hex[ch >> 4];
            body[used++] = hex[ch & 15];
        }
    }
    body[used] = 0;
    return 1;
}

static void base64url(const unsigned char *data, size_t length, char *out)
{
    size_t i;
    int size = EVP_EncodeBlock((unsigned char *)out, data, (int)length);
    for (i = 0; i < (size_t)size; ++i) {
        if (out[i] == '+') out[i] = '-';
        if (out[i] == '/') out[i] = '_';
        if (out[i] == '=') { out[i] = 0; break; }
    }
}

static mu_auth_result_t account_from_token(const char *token, char *account)
{
    const char *start = strchr(token, '.');
    const char *end;
    char *encoded;
    unsigned char *decoded;
    size_t length, padded, i, actual;
    int result;
    json_t json;
    mu_auth_result_t rc = MU_AUTH_PROTOCOL;
    if (start == NULL || start == token) return rc;
    end = strchr(++start, '.');
    if (end == NULL || end == start || end[1] == 0 || strchr(end + 1, '.') != NULL) return rc;
    length = (size_t)(end - start);
    if (length % 4 == 1) return rc;
    padded = (length + 3) / 4 * 4;
    encoded = malloc(padded + 1);
    decoded = malloc(padded + 1);
    if (encoded == NULL || decoded == NULL) { rc = MU_AUTH_MEMORY; goto done; }
    for (i = 0; i < length; ++i) {
        unsigned char ch = (unsigned char)start[i];
        if (!((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
              (ch >= '0' && ch <= '9') || ch == '-' || ch == '_')) goto done;
        encoded[i] = ch == '-' ? '+' : ch == '_' ? '/' : (char)ch;
    }
    for (; i < padded; ++i) encoded[i] = '=';
    encoded[padded] = 0;
    result = EVP_DecodeBlock(decoded, (const unsigned char *)encoded, (int)padded);
    if (result < 0) goto done;
    actual = (size_t)result - (padded - length);
    rc = json_open(&json, (char *)decoded, actual);
    if (rc == MU_AUTH_OK && !string_field(field(yyjson_doc_get_root(json.doc),
        "https://api.openai.com/auth"), "chatgpt_account_id", account, MU_AUTH_ACCOUNT_CAP))
        rc = MU_AUTH_PROTOCOL;
    json_close(&json);
done:
    if (encoded != NULL) { OPENSSL_cleanse(encoded, padded + 1); free(encoded); }
    if (decoded != NULL) { OPENSSL_cleanse(decoded, padded + 1); free(decoded); }
    return rc;
}

static int valid_io(const mu_auth_io_t *io)
{
    return io != NULL && io->now_ms != NULL && io->unix_seconds != NULL &&
           io->random != NULL && io->wait != NULL && io->device != NULL &&
           io->browser != NULL && io->post != NULL;
}

static mu_auth_result_t checkpoint(const mu_auth_io_t *io, uint64_t deadline)
{
    uint64_t now;
    if (io->cancelled != NULL && io->cancelled(io->context)) return MU_AUTH_CANCELLED;
    now = io->now_ms(io->context);
    if (now == UINT64_MAX) return MU_AUTH_IO;
    return now >= deadline ? MU_AUTH_TIMEOUT : MU_AUTH_OK;
}

static mu_auth_result_t post(const mu_auth_io_t *io, work_t *work, const char *url,
                             const char *type, uint64_t deadline, size_t *size, long *status)
{
    mu_auth_result_t rc = checkpoint(io, deadline);
    if (rc != MU_AUTH_OK) return rc;
    *size = 0;
    *status = 0;
    rc = io->post(io->context, url, type, work->body, deadline, work->response,
                  sizeof(work->response), size, status);
    if (rc != MU_AUTH_OK) return rc;
    if (*size > MU_AUTH_JSON_CAP || *status < 100 || *status > 599) return MU_AUTH_PROTOCOL;
    work->response[*size] = 0;
    return checkpoint(io, deadline);
}

static mu_auth_result_t token_result(const mu_auth_io_t *io, work_t *work, size_t size)
{
    json_t json;
    yyjson_val *root, *expires;
    uint64_t seconds = io->unix_seconds(io->context), duration;
    mu_auth_result_t rc = json_open(&json, work->response, size);
    if (rc != MU_AUTH_OK) goto done;
    root = yyjson_doc_get_root(json.doc);
    expires = field(root, "expires_in");
    if (!yyjson_is_uint(expires) || (duration = yyjson_get_uint(expires)) == 0 ||
        seconds == UINT64_MAX || duration >= UINT64_MAX - seconds ||
        !string_field(root, "access_token", work->credential.access, MU_AUTH_TOKEN_CAP) ||
        !string_field(root, "refresh_token", work->credential.refresh, MU_AUTH_TOKEN_CAP)) {
        rc = MU_AUTH_PROTOCOL;
        goto done;
    }
    work->credential.expires_at = seconds + duration;
    rc = account_from_token(work->credential.access, work->credential.account_id);
done:
    json_close(&json);
    return rc;
}

static mu_auth_result_t exchange(const mu_auth_io_t *io, work_t *work, const char *redirect,
                                 const char *refresh, uint64_t deadline)
{
    size_t size;
    long status;
    mu_auth_result_t rc;
    work->body[0] = 0;
    if (!form_add(work->body, sizeof(work->body), "grant_type",
                  refresh == NULL ? "authorization_code" : "refresh_token") ||
        !form_add(work->body, sizeof(work->body), "client_id", CLIENT_ID)) return MU_AUTH_CAPACITY;
    if (refresh != NULL) {
        if (!form_add(work->body, sizeof(work->body), "refresh_token", refresh)) return MU_AUTH_CAPACITY;
    } else if (!form_add(work->body, sizeof(work->body), "code", work->code) ||
               !form_add(work->body, sizeof(work->body), "code_verifier", work->verifier) ||
               !form_add(work->body, sizeof(work->body), "redirect_uri", redirect)) return MU_AUTH_CAPACITY;
    rc = post(io, work, ISSUER "/oauth/token", "application/x-www-form-urlencoded", deadline, &size, &status);
    if (rc != MU_AUTH_OK) return rc;
    if (status != 200) return MU_AUTH_HTTP;
    return token_result(io, work, size);
}

static int hex_value(char ch)
{
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

static int decode_part(const char *start, size_t length, char *out, size_t capacity)
{
    size_t i, used = 0;
    for (i = 0; i < length; ++i) {
        unsigned char ch = (unsigned char)start[i];
        if (ch == '%') {
            int a, b;
            if (length - i < 3 || (a = hex_value(start[i + 1])) < 0 ||
                (b = hex_value(start[i + 2])) < 0) return 0;
            ch = (unsigned char)(a * 16 + b);
            i += 2;
        } else if (ch == '+') ch = ' ';
        if (ch < 32 || ch == 127 || used + 1 >= capacity) return 0;
        out[used++] = (char)ch;
    }
    out[used] = 0;
    return 1;
}

static mu_auth_result_t parse_redirect(work_t *work)
{
    char state[65] = {0}, key[128], value[CODE_CAP];
    const char *part;
    int have_state = 0, have_code = 0, denied = 0;
    if (strncmp(work->redirect, REDIRECT "?", sizeof(REDIRECT)) != 0 ||
        strchr(work->redirect, '#') != NULL) return MU_AUTH_PROTOCOL;
    part = work->redirect + sizeof(REDIRECT);
    while (*part != 0) {
        const char *end = strchr(part, '&'), *equal;
        size_t length;
        if (end == NULL) end = part + strlen(part);
        length = (size_t)(end - part);
        equal = memchr(part, '=', length);
        if (equal == NULL || !decode_part(part, (size_t)(equal - part), key, sizeof(key)) ||
            !decode_part(equal + 1, (size_t)(end - equal - 1), value, sizeof(value))) return MU_AUTH_PROTOCOL;
        if (strcmp(key, "state") == 0) {
            if (have_state++ || strlen(value) >= sizeof(state)) return MU_AUTH_PROTOCOL;
            strcpy(state, value);
        } else if (strcmp(key, "code") == 0) {
            if (have_code++ || value[0] == 0) return MU_AUTH_PROTOCOL;
            strcpy(work->code, value);
        } else if (strcmp(key, "error") == 0) {
            if (denied++) return MU_AUTH_PROTOCOL;
        }
        if (*end == 0) break;
        part = end + 1;
    }
    /* Manual redirects require state too; a bare code loses the binding to the
     * pending login. Never exchange a code before this check, even on denial.
     */
    if (!have_state || strcmp(state, work->state) != 0) return MU_AUTH_PROTOCOL;
    if (denied) return have_code ? MU_AUTH_PROTOCOL : MU_AUTH_DENIED;
    return have_code ? MU_AUTH_OK : MU_AUTH_PROTOCOL;
}

static mu_auth_result_t browser_login(const mu_auth_io_t *io, work_t *work, uint64_t deadline)
{
    unsigned char bytes[32], digest[EVP_MAX_MD_SIZE];
    unsigned digest_size = 0;
    char challenge[45], url[MU_AUTH_URL_CAP];
    int count;
    mu_auth_result_t rc;
    if (io->random(io->context, bytes, sizeof(bytes)) != 0) return MU_AUTH_IO;
    base64url(bytes, sizeof(bytes), work->verifier);
    if (io->random(io->context, bytes, sizeof(bytes)) != 0) { OPENSSL_cleanse(bytes, sizeof(bytes)); return MU_AUTH_IO; }
    base64url(bytes, sizeof(bytes), work->state);
    OPENSSL_cleanse(bytes, sizeof(bytes));
    if (!EVP_Digest(work->verifier, strlen(work->verifier), digest, &digest_size, EVP_sha256(), NULL) ||
        digest_size != 32) return MU_AUTH_IO;
    base64url(digest, digest_size, challenge);
    count = snprintf(url, sizeof(url), ISSUER "/oauth/authorize?response_type=code&client_id=" CLIENT_ID
        "&redirect_uri=http%%3A%%2F%%2Flocalhost%%3A1455%%2Fauth%%2Fcallback"
        "&scope=openid%%20profile%%20email%%20offline_access&code_challenge=%s"
        "&code_challenge_method=S256&state=%s&id_token_add_organizations=true"
        "&codex_cli_simplified_flow=true&originator=mu-harness", challenge, work->state);
    if (count < 0 || (size_t)count >= sizeof(url)) return MU_AUTH_CAPACITY;
    rc = checkpoint(io, deadline);
    if (rc == MU_AUTH_OK) rc = io->browser(io->context, url, deadline, work->redirect, sizeof(work->redirect));
    if (rc != MU_AUTH_OK) return rc;
    if (memchr(work->redirect, 0, sizeof(work->redirect)) == NULL) return MU_AUTH_CAPACITY;
    rc = parse_redirect(work);
    if (rc != MU_AUTH_OK) return rc;
    return exchange(io, work, REDIRECT, NULL, deadline);
}

static int interval_value(yyjson_val *value, unsigned *interval)
{
    uint64_t seconds = 0;
    if (yyjson_is_uint(value)) seconds = yyjson_get_uint(value);
    else if (yyjson_is_str(value)) {
        const char *text = yyjson_get_str(value);
        size_t i, len = yyjson_get_len(value);
        if (len == 0) return 0;
        for (i = 0; i < len; ++i) {
            if (text[i] < '0' || text[i] > '9' || seconds > 900) return 0;
            seconds = seconds * 10 + (unsigned)(text[i] - '0');
        }
    } else return 0;
    if (seconds > 900) return 0;
    *interval = (unsigned)(seconds == 0 ? 1 : seconds) * 1000;
    return 1;
}

static mu_auth_result_t device_body(work_t *work, const char *device_id, const char *user_code)
{
    size_t size, capacity = yyjson_read_max_memory_usage(MU_AUTH_JSON_CAP, 0);
    void *memory = malloc(capacity);
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *text;
    mu_auth_result_t rc = MU_AUTH_MEMORY;
    if (memory == NULL) return rc;
    if (!yyjson_alc_pool_init(&allocator, memory, capacity)) goto done;
    doc = yyjson_mut_doc_new(&allocator);
    if (doc == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "device_auth_id", device_id) ||
        !yyjson_mut_obj_add_str(doc, root, "user_code", user_code)) goto done;
    text = yyjson_mut_write_opts(doc, 0, &allocator, &size, NULL);
    if (text == NULL) goto done;
    rc = MU_AUTH_CAPACITY;
    if (size >= sizeof(work->body)) goto done;
    memcpy(work->body, text, size + 1);
    rc = MU_AUTH_OK;
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    OPENSSL_cleanse(memory, capacity);
    free(memory);
    return rc;
}

static mu_auth_result_t device_login(const mu_auth_io_t *io, work_t *work, uint64_t deadline)
{
    json_t json;
    yyjson_val *root;
    char device_id[CODE_CAP], user_code[64];
    unsigned interval;
    size_t size;
    long status;
    mu_auth_result_t rc;
    strcpy(work->body, "{\"client_id\":\"" CLIENT_ID "\"}");
    rc = post(io, work, ISSUER "/api/accounts/deviceauth/usercode", "application/json", deadline, &size, &status);
    if (rc != MU_AUTH_OK) return rc;
    if (status != 200) return MU_AUTH_HTTP;
    rc = json_open(&json, work->response, size);
    root = rc == MU_AUTH_OK ? yyjson_doc_get_root(json.doc) : NULL;
    if (rc == MU_AUTH_OK && (!string_field(root, "device_auth_id", device_id, sizeof(device_id)) ||
        !string_field(root, "user_code", user_code, sizeof(user_code)) ||
        !interval_value(field(root, "interval"), &interval))) rc = MU_AUTH_PROTOCOL;
    json_close(&json);
    if (rc != MU_AUTH_OK) return rc;
    rc = io->device(io->context, ISSUER "/codex/device", user_code, deadline);
    if (rc != MU_AUTH_OK) return rc;
    for (;;) {
        uint64_t now;
        unsigned pause;
        rc = checkpoint(io, deadline);
        if (rc != MU_AUTH_OK) return rc;
        now = io->now_ms(io->context);
        if (now == UINT64_MAX) return MU_AUTH_IO;
        if (now >= deadline) return MU_AUTH_TIMEOUT;
        pause = deadline - now < interval ? (unsigned)(deadline - now) : interval;
        rc = io->wait(io->context, pause);
        if (rc != MU_AUTH_OK) return rc;
        /* No allocation or unbounded polling: interval is honored before each
         * poll, the overall monotonic deadline includes user interaction/I/O.
         */
        rc = device_body(work, device_id, user_code);
        if (rc != MU_AUTH_OK) return rc;
        rc = post(io, work, ISSUER "/api/accounts/deviceauth/token", "application/json", deadline, &size, &status);
        if (rc != MU_AUTH_OK) return rc;
        if (status == 403 || status == 404) continue;
        if (status != 200 && status != 400 && status != 429) return MU_AUTH_HTTP;
        rc = json_open(&json, work->response, size);
        if (rc != MU_AUTH_OK) { json_close(&json); return rc; }
        root = yyjson_doc_get_root(json.doc);
        if (status == 200) {
            if (!string_field(root, "authorization_code", work->code, sizeof(work->code)) ||
                !string_field(root, "code_verifier", work->verifier, sizeof(work->verifier))) rc = MU_AUTH_PROTOCOL;
            json_close(&json);
            if (rc != MU_AUTH_OK) return rc;
            if (strlen(work->verifier) < 43) return MU_AUTH_PROTOCOL;
            for (size = 0; work->verifier[size] != 0; ++size)
                if (!unreserved((unsigned char)work->verifier[size])) return MU_AUTH_PROTOCOL;
            return exchange(io, work, DEVICE_REDIRECT, NULL, deadline);
        } else {
            yyjson_val *error = field(root, "error");
            if (yyjson_is_obj(error)) error = field(error, "code");
            if (yyjson_equals_str(error, "slow_down")) {
                interval = interval > 895000 ? 900000 : interval + 5000;
            } else if (yyjson_equals_str(error, "access_denied")) rc = MU_AUTH_DENIED;
            else if (yyjson_equals_str(error, "expired_token")) rc = MU_AUTH_TIMEOUT;
            else if (!yyjson_equals_str(error, "deviceauth_authorization_pending")) rc = MU_AUTH_HTTP;
            json_close(&json);
            if (rc != MU_AUTH_OK) return rc;
        }
    }
}

static mu_auth_result_t run(const mu_auth_io_t *io, mu_auth_method_t method,
                            const mu_auth_credential_t *previous, mu_auth_credential_t *credential)
{
    work_t *work;
    mu_auth_result_t rc;
    uint64_t now, duration = previous == NULL ? MU_AUTH_LOGIN_MS : MU_AUTH_REFRESH_MS;
    if (!valid_io(io) || credential == NULL || (method != MU_AUTH_BROWSER && method != MU_AUTH_DEVICE)) return MU_AUTH_INVALID;
    if (previous != NULL && !clean_string(previous->refresh, sizeof(previous->refresh))) return MU_AUTH_INVALID;
    now = io->now_ms(io->context);
    if (now >= UINT64_MAX - duration) return MU_AUTH_IO;
    rc = checkpoint(io, now + duration);
    if (rc != MU_AUTH_OK) return rc;
    work = calloc(1, sizeof(*work));
    if (work == NULL) return MU_AUTH_MEMORY;
    if (previous != NULL) rc = exchange(io, work, NULL, previous->refresh, now + duration);
    else if (method == MU_AUTH_BROWSER) rc = browser_login(io, work, now + duration);
    else rc = device_login(io, work, now + duration);
    if (rc == MU_AUTH_OK) rc = checkpoint(io, now + duration);
    if (rc == MU_AUTH_OK) *credential = work->credential;
    OPENSSL_cleanse(work, sizeof(*work));
    free(work);
    return rc;
}

mu_auth_result_t mu_auth_login(const mu_auth_io_t *io, mu_auth_method_t method, mu_auth_credential_t *credential)
{
    return run(io, method, NULL, credential);
}

mu_auth_result_t mu_auth_refresh(const mu_auth_io_t *io, const mu_auth_credential_t *previous, mu_auth_credential_t *credential)
{
    if (previous == NULL) return MU_AUTH_INVALID;
    return run(io, MU_AUTH_DEVICE, previous, credential);
}

mu_auth_result_t mu_auth_decode(char *text, size_t size, mu_auth_credential_t *credential)
{
    json_t json;
    yyjson_val *root, *version, *expires;
    mu_auth_credential_t *next;
    mu_auth_result_t rc;
    if (text == NULL || credential == NULL) return MU_AUTH_INVALID;
    next = calloc(1, sizeof(*next));
    if (next == NULL) return MU_AUTH_MEMORY;
    rc = json_open(&json, text, size);
    if (rc != MU_AUTH_OK) goto done;
    root = yyjson_doc_get_root(json.doc);
    version = field(root, "version");
    expires = field(root, "expires_at");
    if (!yyjson_is_uint(version) || yyjson_get_uint(version) != 1 ||
        !yyjson_equals_str(field(root, "provider"), "openai-codex") ||
        !yyjson_is_uint(expires) || yyjson_get_uint(expires) == 0 || yyjson_get_uint(expires) == UINT64_MAX ||
        !string_field(root, "access_token", next->access, sizeof(next->access)) ||
        !string_field(root, "refresh_token", next->refresh, sizeof(next->refresh))) { rc = MU_AUTH_PROTOCOL; goto done; }
    next->expires_at = yyjson_get_uint(expires);
    rc = account_from_token(next->access, next->account_id);
    if (rc == MU_AUTH_OK) *credential = *next;
done:
    json_close(&json);
    OPENSSL_cleanse(next, sizeof(*next));
    free(next);
    return rc;
}

mu_auth_result_t mu_auth_encode(const mu_auth_credential_t *credential, char *text, size_t capacity, size_t *size)
{
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    void *memory;
    char *encoded, account[MU_AUTH_ACCOUNT_CAP];
    size_t length, memory_size = yyjson_read_max_memory_usage(MU_AUTH_JSON_CAP, 0);
    mu_auth_result_t rc;
    if (credential == NULL || text == NULL || size == NULL ||
        !clean_string(credential->access, sizeof(credential->access)) ||
        !clean_string(credential->refresh, sizeof(credential->refresh)) ||
        !clean_string(credential->account_id, sizeof(credential->account_id)) ||
        credential->expires_at == 0 || credential->expires_at == UINT64_MAX) return MU_AUTH_INVALID;
    rc = account_from_token(credential->access, account);
    if (rc != MU_AUTH_OK) return rc;
    if (strcmp(account, credential->account_id) != 0) return MU_AUTH_INVALID;
    memory = malloc(memory_size);
    if (memory == NULL) return MU_AUTH_MEMORY;
    rc = MU_AUTH_MEMORY;
    if (!yyjson_alc_pool_init(&allocator, memory, memory_size)) goto done;
    doc = yyjson_mut_doc_new(&allocator);
    if (doc == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_uint(doc, root, "version", 1) ||
        !yyjson_mut_obj_add_str(doc, root, "provider", "openai-codex") ||
        !yyjson_mut_obj_add_str(doc, root, "access_token", credential->access) ||
        !yyjson_mut_obj_add_str(doc, root, "refresh_token", credential->refresh) ||
        !yyjson_mut_obj_add_uint(doc, root, "expires_at", credential->expires_at)) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &length, NULL);
    if (encoded == NULL) goto done;
    rc = MU_AUTH_CAPACITY;
    if (length > MU_AUTH_JSON_CAP || length >= capacity) goto done;
    memcpy(text, encoded, length + 1);
    *size = length;
    rc = MU_AUTH_OK;
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    OPENSSL_cleanse(memory, memory_size);
    free(memory);
    return rc;
}

const char *mu_auth_message(mu_auth_result_t result)
{
    switch (result) {
    case MU_AUTH_OK: return "authentication operation completed";
    case MU_AUTH_INVALID: return "invalid authentication arguments";
    case MU_AUTH_MEMORY: return "authentication memory allocation failed";
    case MU_AUTH_CAPACITY: return "authentication data exceeds the local bound";
    case MU_AUTH_PROTOCOL: return "invalid authentication response or credential file";
    case MU_AUTH_HTTP: return "authentication HTTP request rejected (check account/device-login permissions)";
    case MU_AUTH_IO: return "authentication transport, clock, entropy or local I/O failed";
    case MU_AUTH_CANCELLED: return "authentication cancelled";
    case MU_AUTH_TIMEOUT: return "authentication timed out";
    case MU_AUTH_DENIED: return "authorization denied";
    case MU_AUTH_NOT_FOUND: return "no mu Codex credential stored";
    case MU_AUTH_UNSAFE: return "credential path, owner, type or permissions are unsafe";
    case MU_AUTH_BUSY: return "another mu authentication operation holds the credential lock";
    case MU_AUTH_DURABILITY: return "credential file changed, but directory sync failed; rollback is not guaranteed";
    case MU_AUTH_WINDOW: return "Enlarge the terminal for the full link or choose Device code";
    default: return "unknown authentication error";
    }
}
