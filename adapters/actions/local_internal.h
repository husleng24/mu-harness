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
void mu_files_bind(mu_files_t *files, mu_env_t *env, int write, const char *only_output, int native);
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
                     const mu_cancel_t *cancel, mu_tool_output_t *out, const mu_local_scope_t *scope);
int mu_discovery_validate(mu_local_operation_t op, const mu_action_t *action);
int mu_discovery_execute(mu_env_t *env, mu_local_operation_t op, const mu_request_t *request,
    const mu_cancel_t *cancel, char output[MU_LOCAL_OUTPUT_CAP], mu_tool_output_t *out);

#define MU_SAMPLE_FIELD ",\"workspace\":"
#define MU_SAMPLE_RESERVE (sizeof(MU_SAMPLE_FIELD) - 1u + MU_LOCAL_SAMPLE_CAP)
typedef struct { int repository, native, sampled; } mu_bash_profile_t;
int mu_process_validate(int restricted, mu_bash_profile_t profile, const mu_action_t *action);
int mu_process_execute(mu_env_t *env, const mu_request_t *request,
    const mu_cancel_t *cancel, mu_bash_profile_t profile, char *buffer, mu_tool_output_t *out, mu_execution_t *facts);
#endif
