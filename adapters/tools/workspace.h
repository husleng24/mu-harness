#ifndef MU_WORKSPACE_H
#define MU_WORKSPACE_H
#include "mu_adapter.h"
/** @file workspace.h
 * @brief Bounded Linux workspace text snapshots, without an agent/tool request.
 */
/** Full-read outcome; only a missing path is optional, not a missing workspace. */
typedef enum {
    MU_WORKSPACE_OK, /**< Complete NUL-free UTF-8 snapshot, including an empty file. */
    MU_WORKSPACE_MISSING, /**< Path absent within a valid workspace; no text published. */
    MU_WORKSPACE_ERROR, /**< Invalid configuration, file/type/size/text/I/O or cleanup failure. */
    MU_WORKSPACE_CANCELLED /**< Cooperative cancellation with successful resource cleanup. */
} mu_workspace_result_t;
/** Read a whole text file using the file tools' directory and inode checks.
 * Caller must already authorize this read; this function does not grant access
 * or schedule Host/kernel events. Workspace is an existing absolute directory
 * other than /; paths are at most 1023 bytes with no empty/dot/link components.
 * Only regular single-link files are reopened, through /proc/self/fd, after
 * O_PATH inspection. No FIFO/device is activated for reading. Read size and
 * identity/timestamps are checked; no partial or invalid text is published.
 * A snapshot is not a lock/CAS. Callers must coordinate directory moves and
 * writers; this is not protection against same-UID attackers or malicious FS.
 * Cancellation is polled between reads, not a preemption of blocking syscalls.
 * All descriptors are consumed before return, including Linux close errors;
 * cleanup failure takes precedence over missing/cancelled outcomes.
 * @param[in] workspace Borrowed directory string, valid only for this call.
 * @param[in] path Borrowed workspace-relative path, valid only for this call.
 * @param[in] cancel Non-NULL cancellation descriptor; requested may be NULL.
 * @param[out] buffer Non-NULL writable capacity bytes, disjoint from inputs and output slots.
 * Contents are unspecified on failure. Success appends NUL after the text.
 * @param[in] capacity Positive buffer size including terminator; never truncates.
 * @param[out] size Non-NULL text byte count; zero except on success.
 * @param[out] error Non-NULL static diagnostic slot, NULL on OK/MISSING; no content.
 * @return Explicit outcome; no allocation or retained resources/borrows.
 * Independent calls may run concurrently with disjoint outputs and suitably
 * synchronized cancellation contexts; do not race modifications to input strings.
 */
mu_workspace_result_t mu_workspace_read_text(const char *workspace, const char *path,
    const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size, const char **error);
#endif
