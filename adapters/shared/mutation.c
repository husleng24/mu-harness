#include "mutation.h"
#include "json.h"
#include "workspace/operations.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WRITE_POOL 131072u
#define PREVIEW_CAP 2048u

static size_t preview_size(const char *s, size_t size)
{
    size_t n = size > PREVIEW_CAP ? PREVIEW_CAP : size;
    while (n && n < size && mu_continuation(s[n])) --n;
    return n;
}

/* All fallible result allocation/encoding precedes mutation. After rename only
 * bounded scalar facts and this pre-encoded change object are concatenated. */
char *mu_change_json(const char *path, const char *before, size_t before_size,
                     const char *after, size_t after_size,
                     const char *before_digest, const char *after_digest, size_t reserved)
{
    void *memory = malloc(WRITE_POOL);
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *encoded, *copy = NULL;
    size_t n, a, b, start = 0, tail = 0;
    /* Fit small files whole. For larger ones, trim only shared bytes, so a
     * late change cannot disappear behind two identical file prefixes. */
    if (before_size > PREVIEW_CAP || after_size > PREVIEW_CAP) {
        size_t shorter = before_size < after_size ? before_size : after_size;
        while (start < shorter && before[start] == after[start]) ++start;
        while (tail < shorter - start && before[before_size - 1 - tail] == after[after_size - 1 - tail]) ++tail;
        /* The retained margin exceeds a UTF-8 scalar. Adjustments stay
         * inside the common bytes and therefore apply to both versions. */
        start = start > MU_SNIPPET_CONTEXT ? start - MU_SNIPPET_CONTEXT : 0;
        tail = tail > MU_SNIPPET_CONTEXT ? tail - MU_SNIPPET_CONTEXT : 0;
        while (start && mu_continuation(before[start])) ++start;
        while (tail && mu_continuation(before[before_size - tail])) ++tail;
    }
    a = preview_size(before + start, before_size - start - tail);
    b = preview_size(after + start, after_size - start - tail);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, WRITE_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "path", path) ||
        !yyjson_mut_obj_add_uint(doc, root, "before_bytes", before_size) ||
        !yyjson_mut_obj_add_uint(doc, root, "after_bytes", after_size) ||
        (after_digest && (!(before_digest ? yyjson_mut_obj_add_str(doc, root, "before_sha256", before_digest)
                                           : yyjson_mut_obj_add_null(doc, root, "before_sha256")) ||
                          !yyjson_mut_obj_add_str(doc, root, "after_sha256", after_digest))) ||
        (start && !yyjson_mut_obj_add_uint(doc, root, "preview_offset", start)) ||
        !yyjson_mut_obj_add_strn(doc, root, "before_preview", before + start, a) ||
        !yyjson_mut_obj_add_strn(doc, root, "after_preview", after + start, b) ||
        !yyjson_mut_obj_add_bool(doc, root, "preview_truncated", a < before_size || b < after_size)) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &n, NULL);
    /* Reserve the envelope before any replacement. Fixed error names,
     * booleans and the optional verdict with a 64-bit request fit together. */
    if (encoded == NULL || reserved > MU_LOCAL_OUTPUT_CAP - 256u ||
        n > MU_LOCAL_OUTPUT_CAP - 256u - reserved) goto done;
    copy = malloc(n + 1);
    if (copy != NULL) memcpy(copy, encoded, n + 1);
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    return copy;
}

int mu_write_receipt(char *text, mu_replacement_t result, const char *change, const char *feedback)
{
    int n = snprintf(text, MU_LOCAL_OUTPUT_CAP,
        "{\"applied\":%s,\"durability_confirmed\":%s,\"cleanup_pending\":%s,\"error\":\"%s\",\"cleanup_error\":\"%s\",\"change\":%s%s}",
        result.applied < 0 ? "null" : result.applied ? "true" : "false", result.durable ? "true" : "false",
        result.pending ? "true" : "false", result.error ? result.error : "none",
        result.cleanup_error ? result.cleanup_error : "none", change ? change : "null", feedback);
    if (n < 0 || (size_t)n >= MU_LOCAL_OUTPUT_CAP) { *text = 0; return -1; }
    return n;
}
