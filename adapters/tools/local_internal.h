#ifndef MU_LOCAL_INTERNAL_H
#define MU_LOCAL_INTERNAL_H
#include "local_tools.h"
#include <sys/stat.h>
#include <sys/types.h>

/* Private implementation boundary: the collection owns one file context and
 * an initially empty process owner, not nested adapter lifecycles. */
/* Negative states are non-owning. Keep a failed close distinct from a
 * lookup failure without ever retrying close on a possibly reused number. */
enum { MU_FD_CLOSE_FAILED = -2, MU_FILE_CLOSE_FAILED = -3, MU_FILE_DIRECTORY = -4 };
/* Zero means success, except mu_files_directory returns an owned fd or a negative value.
 * Failed open leaves NULL. Failed close retains the owner for close only;
 * execution must never resume after a partial close. Outputs borrow the owner. */
typedef struct mu_files mu_files_t;
int mu_files_open(const char *workspace, const mu_workspace_id_t *expected, mu_files_t **out);
int mu_files_close(mu_files_t *files);
int mu_files_validate(const mu_files_t *files, const mu_action_t *action, mu_local_operation_t operation);
/* Track read evidence only for writable collections. Every model
 * overwrite requires both guards, regardless of the available evidence. */
void mu_files_track_versions(mu_files_t *files, const char *only_output);
const char *mu_files_review(mu_files_t *files, const mu_request_t *request, const mu_cancel_t *cancel);
/* Reserve space for new directory guidance before staging any returned
 * bytes as evidence. Never reopen the path to fit a smaller page. */
int mu_files_read(mu_files_t *files, const mu_request_t *request, const mu_cancel_t *cancel,
                  size_t guidance_bytes, mu_tool_output_t *out);
/* Publish a staged range only if directory guidance did not replace it
 * with an error. An observed absence never supplies file content. */
void mu_files_finish_read(mu_files_t *files, mu_action_status_t status);
int mu_files_execute(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                     const mu_cancel_t *cancel, mu_tool_output_t *out, mu_changes_t *changes);
/* Locally approved text transfer. NULL expected requires an absent target.
 * On success or execution failure, the standard write receipt borrows files. */
typedef struct { const char *path, *expected, *replacement; } mu_install_t;
int mu_files_install(mu_files_t *files, const mu_install_t *install, const mu_cancel_t *cancel,
                     mu_tool_output_t *out, mu_changes_t *changes);
/* Copy preimages before replacement; no allocation may be needed to settle it. */
int mu_changes_enter(mu_changes_t *changes);
void mu_changes_command(mu_changes_t *changes, size_t request, const mu_tool_output_t *out);
int mu_changes_prepare(mu_changes_t *changes, const char *path, const char *old, size_t old_size,
                       const char *next, size_t new_size);
void mu_changes_finish(mu_changes_t *changes, size_t request, int applied, int durable, int cleanup);
/* After finish, return a static snapshot verdict only for the selected
 * public output. NULL leaves the observation unchanged. Never retry a write. */
const char *mu_changes_feedback(mu_changes_t *changes, const char *path, int applied, int failed,
                                const mu_cancel_t *cancel);
/* Return an owned fd, -1 on lookup failure or MU_FD_CLOSE_FAILED on cleanup
 * failure. A single dot names the pinned root. Preserve openat errno on
 * lookup failure so the launcher can distinguish path and resource errors. */
int mu_files_directory(mu_files_t *files, const char *relative);
/* Inspect the final component without opening special files for reading.
 * Only an absent component yields ENOENT. Verify the type of a returned fd.
 * Darwin rejects a directory before opening it with MU_FILE_DIRECTORY.
 * MU_FILE_CLOSE_FAILED reports a cleanup failure after inspection. */
int mu_local_inspect(int parent, const char *name);
int mu_local_path(const char *path);
int mu_local_same_file(const struct stat *a, const struct stat *b);
int mu_local_text(const unsigned char *bytes, size_t size);
/* Bytes of unchanged context on either side of a match or a large-file edit.
 * Both operations work on already validated UTF-8 and move cuts inward. */
#define MU_SNIPPET_CONTEXT 64u
static inline int mu_continuation(int c) { return ((unsigned char)c & 192u) == 128u; }
/* Complete text snapshot of an inspected single-link regular file. Caller
 * owns inspected and supplies st_size+1 bytes. Only inaccessible/non-text
 * files can be skipped; changes, read and cleanup failures stop the scan. */
typedef enum { MU_TEXT_OK, MU_TEXT_SKIP, MU_TEXT_CANCELLED, MU_TEXT_ERROR, MU_TEXT_CLOSE_FAILED } mu_text_result_t;
mu_text_result_t mu_local_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error);
int mu_discovery_validate(mu_local_operation_t op, const mu_action_t *action);
int mu_discovery_execute(mu_files_t *files, mu_local_operation_t op, const mu_request_t *request,
    const mu_cancel_t *cancel, char output[MU_LOCAL_OUTPUT_CAP], mu_tool_output_t *out);

/* pid is -1 when no child is owned. Nonzero execute/close may retain a child;
 * close must be retried explicitly before freeing this caller-owned state. */
typedef struct mu_job mu_job_t;
typedef struct {
    pid_t pid;
    uint64_t timeout_ms;
    mu_job_t *job;
    mu_candidate_t *candidate;
    int interactive, pty;
    struct mu_capture *capture;
    char output[MU_LOCAL_OUTPUT_CAP];
} mu_process_t;
/* An exact, bounded stdout borrow for local Git plumbing. No shell, PTY,
 * or model request. Overflow drains both pipes but fails the operation. */
typedef struct mu_capture {
    char *data;
    size_t capacity, size;
    int overflow;
} mu_capture_t;
const char *mu_process_collect(mu_process_t *process, mu_files_t *files, const char *const *argv,
                               const mu_cancel_t *cancel, mu_capture_t *capture);
/* Bind the candidate to exactly one workspace. Recheck its immutable inputs
 * at action boundaries. The launcher may only prepend trusted arguments. */
int mu_candidate_matches(const mu_candidate_t *candidate, const char *workspace, const mu_workspace_id_t *id);
int mu_candidate_command(const mu_candidate_t *candidate, char **argv, size_t capacity);
int mu_process_validate(const mu_process_t *process, const mu_action_t *action);
int mu_process_execute(mu_process_t *process, mu_files_t *files,
                       const mu_request_t *request, const mu_cancel_t *cancel,
                       mu_tool_output_t *out);
int mu_process_close(mu_process_t *process);
#endif
