#ifndef MU_WORKSPACE_H
#define MU_WORKSPACE_H
#include "local_tools.h"
/** @file workspace.h
 * @brief Bounded workspace reads on Linux and macOS without an agent/tool request.
 */
#define MU_WORKSPACE_MATCH_LIMIT 128u /**< Maximum matches in one discovery result. */
#define MU_WORKSPACE_PATH_CAP 1024u /**< Path bytes including the terminating NUL. */
/** A single directory listing. Do not move the owner while using its entries. */
typedef struct {
    size_t count; /**< Number of available entries, possibly zero. */
    int partial; /**< Scan or result limits, or entries that could not be inspected. */
    const char *entries[MU_WORKSPACE_MATCH_LIMIT]; /**< Borrow storage until the next call. */
    char storage[MU_LOCAL_OUTPUT_CAP]; /**< NUL-terminated relative UTF-8 paths, unsafe for raw terminal output. */
} mu_workspace_paths_t;
/** List literal prefix matches in byte order of the original directory names.
 * Prefix is a relative UTF-8 path fragment, possibly empty or ending with /.
 * Asterisk is literal. Directory results end with /. Uses find_paths metadata
 * checks and scan budget. No file contents, hidden paths, links or special
 * files are read. If supplied, expected must match the opened root directory.
 * All other arguments are non-NULL, disjoint and borrowed for this call.
 * @param[in] workspace Authorized absolute root.
 * @param[in] expected Optional required root identity.
 * @param[in] prefix Relative directory and final name prefix.
 * @param[in] cancel Cooperative cancellation descriptor.
 * @param[out] paths Owns the returned entries until reuse.
 * @return NULL on success (check partial), otherwise a static diagnostic
 * with zero entries. Cancellation discards all matches.
 */
const char *mu_workspace_complete(const char *workspace, const mu_workspace_id_t *expected, const char *prefix,
    const mu_cancel_t *cancel, mu_workspace_paths_t *paths);
/** Full-read outcome; only a missing path is optional, not a missing workspace. */
typedef enum {
    MU_WORKSPACE_OK, /**< Complete snapshot, including an empty file. */
    MU_WORKSPACE_MISSING, /**< Path absent within a valid workspace; no text published. */
    MU_WORKSPACE_ERROR, /**< Invalid configuration, file/type/size/text/I/O or cleanup failure. */
    MU_WORKSPACE_CANCELLED /**< Cooperative cancellation with successful resource cleanup. */
} mu_workspace_result_t;
/** Read a whole text file using the file tools' directory and inode checks.
 * Caller must already authorize this read; this function does not grant access
 * or schedule Host/kernel events. Workspace is an existing absolute directory
 * other than /; paths are at most 1023 bytes with no empty/dot/link components.
 * Only regular single-link files are read, using O_PATH and /proc/self/fd
 * on Linux or volume and file ID via /.vol on macOS. Unsupported volumes fail.
 * No FIFO/device is activated for reading. Read size and
 * identity/timestamps are checked; no partial or invalid text is published.
 * A snapshot is not a lock/CAS. Callers must coordinate directory moves and
 * writers; this is not protection against same-UID attackers or malicious FS.
 * Cancellation is polled between reads, not a preemption of blocking syscalls.
 * All descriptors are consumed before return, including close errors;
 * cleanup failure takes precedence over missing/cancelled outcomes.
 * @param[in] workspace Borrowed directory string, valid only for this call.
 * @param[in] expected Optional borrowed identity to verify before opening path.
 * @param[in] path Borrowed workspace-relative path, valid only for this call.
 * @param[in] cancel Non-NULL cancellation descriptor; requested may be NULL.
 * @param[out] buffer Non-NULL writable capacity bytes, disjoint from inputs and output slots.
 * Contents are unspecified on failure. Success appends NUL after the text.
 * @param[in] capacity Positive buffer size including terminator; never truncates.
 * @param[out] size Non-NULL text byte count; zero except on success.
 * @param[out] opened Optional identity of the directory actually used. Valid
 * only on OK or MISSING. Disjoint from inputs and other outputs.
 * @param[out] error Non-NULL static diagnostic slot, NULL on OK/MISSING; no content.
 * @return Explicit outcome; no allocation or retained resources/borrows.
 * Independent calls may run concurrently with disjoint outputs and suitably
 * synchronized cancellation contexts; do not race modifications to input strings.
 */
mu_workspace_result_t mu_workspace_read_text(const char *workspace, const mu_workspace_id_t *expected,
    const char *path, const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size,
    mu_workspace_id_t *opened, const char **error);
/** Same boundary, cancellation and buffer contract as mu_workspace_read_text
 * but accepts arbitrary bytes. The additional terminator is not part of size.
 * Use the explicit byte count, never strlen, on the returned snapshot.
 * @param[in] workspace Authorized absolute root.
 * @param[in] expected Optional required root identity.
 * @param[in] path Relative file to read.
 * @param[in] cancel Cooperative cancellation descriptor.
 * @param[out] buffer Borrowed storage for the complete snapshot and final NUL.
 * @param[in] capacity Available bytes including the extra terminator.
 * @param[out] size Snapshot bytes on success, zero otherwise.
 * @param[out] opened Optional root identity on OK or MISSING.
 * @param[out] error Static diagnostic on error, NULL on OK or MISSING.
 * @return Explicit read or cleanup outcome. No retained descriptor.
 */
mu_workspace_result_t mu_workspace_read_bytes(const char *workspace, const mu_workspace_id_t *expected,
    const char *path, const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size,
    mu_workspace_id_t *opened, const char **error);
#endif
