#ifndef MU_JSON_H
#define MU_JSON_H
#include <stddef.h>
#include "yyjson.h"
/** @file json.h
 * @brief Private bounded JSON helpers for protocol and file-tool data.
 */
/** Owned reader and its fixed pool; initialize to zero before use. */
typedef struct {
    void *memory; /**< Owned pool, or NULL. */
    yyjson_doc *doc; /**< Parsed document borrowing the pool. */
} mu_json_t;
/** Parse strict JSON without modifying input. No implicit allocator growth.
 * @param[out] json Empty owner; remains closeable on failure.
 * @param[in] text Readable input, not necessarily terminated.
 * @param[in] size Input bytes.
 * @param[in] limit Maximum permitted input bytes.
 * @return Nonzero on success; zero on invalid data, capacity or allocation failure.
 */
int mu_json_read(mu_json_t *json, const void *text, size_t size, size_t limit);
/** Release a document/pool once, including partial initialization.
 * @param[in,out] json Owner; reset to empty.
 */
void mu_json_close(mu_json_t *json);
/** Validate a small protocol object with at most 64 unique keys.
 * Bounds duplicate-key comparisons; does not recursively validate its values.
 * @param[in] value Object to inspect; NULL is invalid.
 * @return Nonzero only for an object with unique keys and no embedded key NUL.
 */
int mu_json_object(yyjson_val *value);
/** Get a string without embedded NUL; lifetime follows its document.
 * @param[in] value String value; NULL is invalid.
 * @return Borrowed terminated string, or NULL. Empty strings are permitted.
 */
const char *mu_json_string(yyjson_val *value);
/** Validate a bounded JSON value tree, including opaque argument/schema objects.
 * Rejects duplicate/NUL keys, embedded string NUL and nesting beyond 64 values.
 * Each object may contain at most 64 keys; arrays remain input-byte bounded.
 * @param[in] value Parsed non-NULL value; no mutation or retained borrow.
 * @return Nonzero for a valid tree; zero for invalid or excessive structure.
 */
int mu_json_tree(yyjson_val *value);
#endif
