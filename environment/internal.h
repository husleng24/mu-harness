#ifndef MU_ENV_INTERNAL_H
#define MU_ENV_INTERNAL_H
#include "workspace/operations.h"

typedef struct mu_job mu_job_t;
typedef struct {
    pid_t pid;
    uint64_t timeout_ms;
    mu_job_t *job;
    int interactive, pty;
    mu_capture_t *capture;
} mu_process_t;
typedef struct {
    char read_rule[MU_WORKSPACE_PATH_CAP + 5], write_rule[MU_WORKSPACE_PATH_CAP + 4];
} mu_restriction_t;
struct mu_environment {
    int root, pending_directory, write;
    char pending_name[64];
    mu_stage_t *stage;
    mu_process_t process;
    mu_jobs_t *logs;
};
/* Validated argv always has space for its NULL terminator. The launcher
 * copies pointers before prepending platform parameters. */
typedef struct {
    char *argv[MU_PROGRAM_ARGS + 1];
    const char *cwd;
} mu_command_t;
int mu_program_valid(const char *cwd, const char *const *argv, size_t *bytes);
int mu_process_run(mu_environment_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                   mu_execution_t *result);
int mu_process_close(mu_process_t *process);
int mu_foreground(mu_environment_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                  mu_execution_t *result);
int mu_restricted_available(void);
int mu_restriction_init(mu_restriction_t *r, const char *root, const char *output);
int mu_restricted_command(const mu_restriction_t *r, char **argv, size_t capacity);
int mu_workspace_root(const char *workspace, const mu_workspace_id_t *expected, mu_workspace_id_t *opened);
int mu_stage_command(const mu_stage_t *stage, char **argv, size_t capacity);
#endif
