#ifndef MU_JSON_H
#define MU_JSON_H
#include <stddef.h>
#include "yyjson.h"
/** @file json.h
 * @brief Private bounded JSON helpers for protocol and file-tool data.
 */
/** Owned mutable document and its fixed pool. Do not copy a live writer. */
typedef struct {
    void *memory; /**< Owned pool, or NULL. */
    yyjson_alc allocator; /**< Bounds document creation and serialization. */
    yyjson_mut_doc *doc; /**< Mutable document borrowing the pool. */
} mu_json_writer_t;
/** Open an empty writer with a fixed pool of the requested byte size. Close
 * it even on failure. Values and encoded strings expire together at close.
 * @param[out] writer Empty, stationary owner of the new pool.
 * @param[in] bytes Total bytes for document creation and encoding.
 * @return Nonzero on success, zero for capacity/allocation failure.
 */
int mu_json_writer_open(mu_json_writer_t *writer, size_t bytes);
/** Free a complete or partially initialized writer and reset it to empty.
 * @param[in,out] writer Exclusive owner, including after a failed open.
 */
void mu_json_writer_close(mu_json_writer_t *writer);
/** Serialize a value in the writer's pool and copy the complete string out.
 * @param[in,out] writer Open writer providing bounded scratch space.
 * @param[in] value Borrowed JSON value.
 * @param[out] out Separate destination; unchanged on failure.
 * @param[in] capacity Destination bytes including the NUL terminator.
 * @return Nonzero on success, zero on encoding or capacity failure.
 */
int mu_json_write(mu_json_writer_t *writer, yyjson_mut_val *value, char *out, size_t capacity);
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
