#ifndef MU_WORKSPACE_CONTENT_H
#define MU_WORKSPACE_CONTENT_H
#include "environment.h"
#include <sys/stat.h>

/** @file content.h
 * @brief Bounded file samples and exact text transforms, independent of actions.
 * Use the same POSIX stat ABI as the library (64-bit file offsets). Serialize
 * access to the environment. Inputs, outputs and cancellation are borrowed
 * for one call. Output storage must be disjoint from all inputs.
 */
typedef enum {
    MU_RANGE_OK, MU_RANGE_INVALID, MU_RANGE_CANCELLED, MU_RANGE_MISSING,
    MU_RANGE_OPEN, MU_RANGE_DIRECTORY, MU_RANGE_REOPEN, MU_RANGE_IO,
    MU_RANGE_CHANGED, MU_RANGE_OFFSET, MU_RANGE_CLOSE
} mu_range_status_t;

typedef struct {
    mu_range_status_t status; /**< Only OK supplies bytes. MISSING means path resolution returned ENOENT. */
    const char *cleanup_error; /**< NULL, or static file_close or directory_close. Never retry close. */
    struct stat file; /**< Rechecked readable identity and extent, only for OK or OFFSET. */
    size_t size; /**< Number of bytes returned; no terminator or implicit lookahead. */
} mu_file_range_t;

/** Sample up to capacity bytes at offset in a single-link regular file.
 * Use a safe relative path, offset <= INT64_MAX and capacity in 1..SSIZE_MAX.
 * OK covers exactly min(capacity, file.st_size - offset), including zero at
 * EOF. Beyond EOF returns OFFSET only after read access and identity checks.
 * Ignore buffer on error. This is not a lock or a guarantee about a later open. */
mu_file_range_t mu_environment_range(mu_environment_t *env, const char *path,
    uint64_t offset, const mu_cancel_t *cancel, unsigned char *buffer, size_t capacity);

/** Validate a NUL-free UTF-8 prefix of up to limit bytes. extent is the total
 * byte count from this position, at least limit. Supply one extra lookahead
 * byte if extent > limit. Return the complete byte count excluding a final
 * split scalar, or zero on malformed inspected bytes or no progress. */
size_t mu_text_prefix(const unsigned char *bytes, size_t limit, uint64_t extent);

#define MU_LOCAL_EDITS_CAP 8u /**< Maximum simultaneous replacements in one text image. */
typedef struct {
    const char *old_text; /**< Nonempty NUL-terminated UTF-8 match. */
    const char *new_text; /**< NUL-terminated UTF-8 replacement; empty deletes. */
} mu_text_edit_t;
typedef struct {
    const char *error; /**< Static diagnostic, NULL on success. */
    size_t size; /**< New byte count excluding NUL, zero on failure. */
    size_t conflict; /**< One-based input index for a matching conflict, otherwise zero. */
} mu_edit_result_t;

/** Match 1..MU_LOCAL_EDITS_CAP edits against the same immutable source bytes.
 * Each match must be unique (including overlapping occurrences); selected
 * ranges must be disjoint. Source, edits and result are NUL-free UTF-8 up to
 * MU_LOCAL_FILE_CAP bytes each. Capacity includes the result terminator.
 * Failure leaves output untouched. No file access or authorization: separately
 * install a reviewed result with mu_environment_replace if appropriate. */
mu_edit_result_t mu_edit_text(const char *source, size_t size, const mu_text_edit_t *edits,
    size_t count, const mu_cancel_t *cancel, char *output, size_t capacity);
#endif
