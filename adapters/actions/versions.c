#include "versions.h"
#include "shared/json.h"
#include "shared/local_limits.h"
#include "workspace/operations.h"
#include "workspace/changes.h"
#include <stdlib.h>
#include <string.h>
#ifdef MU_NATIVE_DIGEST
#include <openssl/evp.h>
#endif

int mu_file_digest(const void *bytes, size_t size, char digest[65])
{
#ifdef MU_NATIVE_DIGEST
    unsigned char hash[EVP_MAX_MD_SIZE];
    unsigned int length;
    size_t i;
    const char *hex = "0123456789abcdef";
    if (!EVP_Digest(bytes, size, hash, &length, EVP_sha256(), NULL) || length != 32) return 1;
    for (i = 0; i < length; ++i) {
        digest[2 * i] = hex[hash[i] >> 4];
        digest[2 * i + 1] = hex[hash[i] & 15];
    }
    digest[64] = 0;
    return 0;
#else
    (void)bytes; (void)size; (void)digest;
    return 1;
#endif
}

/* The journal may span many Runs. Keep only the latest published replacement
 * for each path. A no-op, a denied write or a failed match cannot replace it. */
typedef struct {
    char path[MU_WORKSPACE_PATH_CAP];
    char digest[65];
    uint64_t run, request;
} replacement_t;

typedef struct {
    replacement_t latest[MU_CHANGE_PATHS];
    size_t count;
    int path_limit;
} replacements_t;

static int collect(void *context, const char *row)
{
    replacements_t *set = context;
    mu_json_t journal = {0}, observation = {0};
    yyjson_val *record, *root, *change;
    const char *body, *digest, *path;
    size_t i;
    int failed = 1;
    if (!mu_json_read(&journal, row, strlen(row), 6u * MU_LOCAL_OUTPUT_CAP + 1024u)) goto done;
    record = yyjson_doc_get_root(journal.doc);
    body = mu_json_string(yyjson_obj_get(record, "body"));
    if (!mu_json_object(record) || !body) goto done;
    if (body[0] != '{') {
        /* Validation and guard diagnostics can be plain text. */
        failed = !yyjson_equals_str(yyjson_obj_get(record, "status"), "error");
        goto done;
    }
    if (!mu_json_read(&observation, body, strlen(body), MU_LOCAL_OUTPUT_CAP)) goto done;
    root = yyjson_doc_get_root(observation.doc);
    if (!mu_json_object(root)) goto done;
    if (!yyjson_is_true(yyjson_obj_get(root, "applied"))) {
        failed = 0;
        goto done;
    }
    change = yyjson_obj_get(root, "change");
    digest = mu_json_string(yyjson_obj_get(change, "after_sha256"));
    path = mu_json_string(yyjson_obj_get(change, "path"));
    if (!mu_json_object(change) || !path || !mu_local_path(path) || strlen(path) >= MU_WORKSPACE_PATH_CAP) goto done;
    /* A legacy handoff can have a published replacement but no digest.
     * Keep its identity without treating a preview as the file version. */
    if (!yyjson_obj_get(change, "after_sha256")) digest = "";
    else if (!digest || strlen(digest) != 64 || strspn(digest, "0123456789abcdef") != 64) goto done;
    for (i = 0; i < set->count; ++i) if (!strcmp(path, set->latest[i].path)) break;
    if (i == MU_CHANGE_PATHS) {
        set->path_limit = 1;
        goto done;
    }
    if (i == set->count) ++set->count;
    strcpy(set->latest[i].path, path);
    strcpy(set->latest[i].digest, digest);
    set->latest[i].run = yyjson_get_uint(yyjson_obj_get(record, "run"));
    set->latest[i].request = yyjson_get_uint(yyjson_obj_get(record, "request"));
    failed = !set->latest[i].run || !set->latest[i].request;
done:
    mu_json_close(&observation);
    mu_json_close(&journal);
    return failed;
}

static int emit_version(const replacement_t *saved, const char *state,
                        int (*emit)(void *, const char *), void *context)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *item;
    char *encoded = NULL;
    int failed = 1;
    if (doc && (item = yyjson_mut_obj(doc)) &&
        yyjson_mut_obj_add_str(doc, item, "kind", "file_version") &&
        yyjson_mut_obj_add_str(doc, item, "path", saved->path) &&
        yyjson_mut_obj_add_uint(doc, item, "run", saved->run) &&
        yyjson_mut_obj_add_uint(doc, item, "request", saved->request) &&
        (*saved->digest ? yyjson_mut_obj_add_str(doc, item, "after_sha256", saved->digest) :
                          yyjson_mut_obj_add_null(doc, item, "after_sha256")) &&
        yyjson_mut_obj_add_str(doc, item, "current_bytes", state) &&
        yyjson_mut_obj_add_str(doc, item, "verification", "unknown")) {
        encoded = yyjson_mut_val_write(item, 0, NULL);
        if (encoded) failed = emit(context, encoded);
    }
    free(encoded);
    yyjson_mut_doc_free(doc);
    return failed;
}

mu_versions_result_t mu_versions_review(const char *workspace, const mu_workspace_id_t *expected,
    const mu_cancel_t *cancel, int (*visit)(void *, int (*)(void *, const char *), void *), void *source,
    int (*emit)(void *, const char *), void *context)
{
    replacements_t *set;
    char *buffer = NULL;
    size_t i;
    mu_versions_result_t review = MU_VERSIONS_ERROR;
    if (!workspace || !expected || !cancel || !visit || !emit) return MU_VERSIONS_ERROR;
    set = calloc(1, sizeof(*set));
    if (!set) return MU_VERSIONS_ERROR;
    if (visit(source, collect, set)) {
        if (set->path_limit) review = MU_VERSIONS_PATH_LIMIT;
        goto done;
    }
    if (set->count && !(buffer = malloc(MU_LOCAL_FILE_CAP + 1u))) goto done;
    for (i = 0; i < set->count; ++i) {
        const replacement_t *saved = &set->latest[i];
        const char *error, *state = "unknown";
        char digest[65];
        size_t size;
        mu_workspace_result_t result = MU_WORKSPACE_ERROR;
        if (*saved->digest) result = mu_workspace_read_bytes(workspace, expected, saved->path,
            cancel, buffer, MU_LOCAL_FILE_CAP + 1u, &size, NULL, &error);
        if (result == MU_WORKSPACE_CANCELLED || (cancel->requested && cancel->requested(cancel->context))) goto done;
        if (result == MU_WORKSPACE_MISSING) state = "missing";
        else if (result == MU_WORKSPACE_OK) {
            if (mu_file_digest(buffer, size, digest)) goto done;
            state = !strcmp(digest, saved->digest) ? "match" : "changed";
        }
        if (emit_version(saved, state, emit, context)) goto done;
    }
    review = MU_VERSIONS_OK;
done:
    free(buffer);
    free(set);
    return review;
}
