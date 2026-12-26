#ifndef MU_LOCAL_INTERNAL_H
#define MU_LOCAL_INTERNAL_H
#include "local_tools.h"
#include <sys/stat.h>
#include <sys/types.h>

#include "workspace/operations.h"

/* Allocate review storage before acquiring any private root. Bind once,
 * exclusively borrowing the environment. Closing never releases that borrow's owner. */
typedef struct mu_files mu_files_t;
mu_files_t *mu_files_create(void);
void mu_files_bind(mu_files_t *files, mu_environment_t *env, int write, const char *only_output);
void mu_files_close(mu_files_t *files);
int mu_files_validate(const mu_files_t *files, const mu_action_t *action, mu_local_operation_t operation);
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
/* Bytes of unchanged context on either side of a match or a large-file edit.
 * Both operations work on already validated UTF-8 and move cuts inward. */
#define MU_SNIPPET_CONTEXT 64u
int mu_discovery_validate(mu_local_operation_t op, const mu_action_t *action);
int mu_discovery_execute(mu_environment_t *env, mu_local_operation_t op, const mu_request_t *request,
    const mu_cancel_t *cancel, char output[MU_LOCAL_OUTPUT_CAP], mu_tool_output_t *out);

int mu_process_validate(int restricted, const mu_action_t *action);
int mu_process_execute(mu_environment_t *env, const mu_request_t *request,
    const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *out);
#endif
