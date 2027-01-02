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
struct mu_env {
    int root, pending_directory, write;
    int check_fd, check_failed;
    char pending_name[64];
    mu_stage_t *stage;
    mu_runtime_t *runtime;
    const uint64_t *work_deadline_ms;
    mu_process_t process;
    mu_jobs_t *logs;
};
/* Validated argv always has space for its NULL terminator. The launcher
 * copies pointers before prepending platform parameters. */
typedef struct {
    char *argv[MU_PROGRAM_ARGS + 80]; /**< Includes space for the checked launcher prefix. */
    int evidence; /**< Zero or a private descriptor above fd 4. */
    const char *cwd;
} mu_command_t;
const char *mu_runtime_prepare(mu_runtime_t *runtime, mu_command_t *command);
int mu_runtime_join(const mu_runtime_t *runtime);
int mu_runtime_settle(mu_env_t *env);
const char *mu_log_prepare(mu_jobs_t *jobs, const mu_log_span_t *source, mu_command_t *command,
    mu_disclosure_t *disclosure);
int mu_process_run(mu_env_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                   mu_execution_t *result);
int mu_process_close(mu_process_t *process);
/** Verify the connected private channel and set FD_CLOEXEC on the borrowed descriptor. */
int mu_check_prepare(int fd);
int mu_check_run(mu_env_t *env, const mu_command_t *command, const mu_cancel_t *cancel, mu_execution_t *result);
int mu_process_capture(mu_stream_t *capture, mu_process_t *process, int stream,
    const unsigned char *buffer, size_t count);
int mu_foreground(mu_env_t *env, mu_command_t *command, const mu_cancel_t *cancel,
                  mu_execution_t *result);
int mu_restricted_available(void);
int mu_restriction_init(mu_restriction_t *r, const char *root, const char *output);
int mu_restricted_command(const mu_restriction_t *r, char **argv, size_t capacity);
int mu_stage_command(const mu_stage_t *stage, char **argv, size_t capacity);
#endif
