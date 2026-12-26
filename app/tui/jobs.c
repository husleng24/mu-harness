#include "jobs.h"
#include "decimal.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>

const char *mu_tui_job_start(const mu_tui_setup_t *setup, const char *script, int pty)
{
    const char *argv[] = {"/bin/sh", "-c", "--", script};
    const char *error = "Cannot encode background command";
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root = yyjson_mut_obj(doc);
    char *json, id[MU_JOB_HANDLE];
    size_t size;
    if (root && yyjson_mut_obj_add_val(doc, root, "argv", yyjson_mut_arr_with_str(doc, argv, 4)) &&
        yyjson_mut_obj_add_str(doc, root, "cwd", ".") && yyjson_mut_obj_add_bool(doc, root, "pty", pty != 0)) {
        yyjson_mut_doc_set_root(doc, root);
        json = yyjson_mut_write(doc, 0, &size);
        if (json) error = mu_jobs_start(setup->options.scope.jobs,
            (mu_bytes_t){(const unsigned char *)json, size}, &(mu_cancel_t){0}, id);
        free(json);
    }
    yyjson_mut_doc_free(doc);
    return error;
}

static char *next(char *p)
{
    char *space = p ? strchr(p, ' ') : NULL;
    if (space) *space++ = 0;
    return space;
}

const char *mu_tui_jobs(mu_tui_shell_t *shell, const mu_tui_setup_t *setup,
                        char *args, char *buffer, size_t capacity)
{
    mu_jobs_t *jobs = setup->options.scope.jobs;
    char *id = next(args), *rest;
    const char *error = NULL;
    if (!jobs || (*args && strcmp(args, "read") && strcmp(args, "forget") && !mu_jobs_background(jobs)))
        return "Use /jobs enable before the first task with exec consent";
    if (!*args && !id) return mu_jobs_show(jobs, NULL, 0, 0, buffer, capacity);
    if (!id || !*id) return "Use /jobs start COMMAND or /jobs pty COMMAND. /jobs lists controls";
    if (!strcmp(args, "start") || !strcmp(args, "pty")) {
        char line[MU_CONTEXT_TASK_CAP + 1u];
        if (strlen(id) > sizeof(line) - 3) return "Command too long";
        strcpy(line, "!!");
        strcpy(line + 2, id);
        error = mu_tui_shell_offer(shell, setup, line, NULL);
        if (!error) shell->background = !strcmp(args, "pty") ? 2 : 1;
        return error;
    }
    rest = next(id);
    if (!strcmp(args, "read")) {
        size_t offset;
        char *value = next(rest);
        if (!rest || (strcmp(rest, "stdout") && strcmp(rest, "stderr")) || !mu_decimal(value, &offset))
            return "Use /jobs read ID stdout|stderr OFFSET";
        return mu_jobs_show(jobs, id, !strcmp(rest, "stderr"), offset, buffer, capacity);
    }
    if (!strcmp(args, "stop") && !rest) error = mu_jobs_stop(jobs, id);
    else if (!strcmp(args, "forget") && !rest) error = mu_jobs_forget(jobs, id);
    else if (!strcmp(args, "eof") && !rest) error = mu_jobs_input(jobs, id, (mu_bytes_t){0}, 1);
    else if (!strcmp(args, "input") && rest) {
        /* The command resides in the frontend's fixed encoder. Replace the
         * final NUL with LF for exactly one line, then restore it. */
        size_t n = strlen(rest);
        rest[n] = '\n';
        error = mu_jobs_input(jobs, id, (mu_bytes_t){(const unsigned char *)rest, n + 1}, 0);
        rest[n] = 0;
    } else return "Use /jobs for available controls";
    return error ? error : mu_jobs_show(jobs, NULL, 0, 0, buffer, capacity);
}
