#ifndef MU_LOCAL_INTERNAL_H
#define MU_LOCAL_INTERNAL_H
#include "local_tools.h"
#include <sys/types.h>

/* Private implementation boundary: the collection owns one file context and
 * an initially empty process owner, not nested adapter lifecycles. */
/* Named indices bind the static descriptions to routing without depending on
 * initializer order. These are collection-private, not a second adapter API. */
typedef enum {
    MU_LOCAL_READ, MU_LOCAL_WRITE, MU_LOCAL_EDIT, MU_LOCAL_PROCESS, MU_LOCAL_COUNT
} mu_local_operation_t;

/* Zero means success, except mu_files_directory returns an owned fd or -1.
 * Failed open leaves NULL. Failed close retains the owner for close only;
 * execution must never resume after a partial close. Outputs borrow the owner. */
typedef struct mu_files mu_files_t;
int mu_files_open(const char *workspace, mu_files_t **out);
int mu_files_close(mu_files_t *files);
int mu_files_validate(const mu_action_t *action, mu_local_operation_t operation);
int mu_files_execute(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                     const mu_cancel_t *cancel, mu_tool_output_t *out);
/* Return an owned directory fd, or -1. A single dot names the pinned root. */
int mu_files_directory(mu_files_t *files, const char *relative);
int mu_local_path(const char *path);

/* pid is -1 when no child is owned. Nonzero execute/close may retain a child;
 * close must be retried explicitly before freeing this caller-owned state. */
typedef struct {
    pid_t pid;
    uint64_t timeout_ms;
    char output[MU_LOCAL_OUTPUT_CAP];
} mu_process_t;
int mu_process_validate(const mu_action_t *action);
int mu_process_execute(mu_process_t *process, mu_files_t *files,
                       const mu_request_t *request, const mu_cancel_t *cancel,
                       mu_tool_output_t *out);
int mu_process_close(mu_process_t *process);
#endif
