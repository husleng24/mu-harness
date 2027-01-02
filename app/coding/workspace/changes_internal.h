#ifndef MU_CHANGES_INTERNAL_H
#define MU_CHANGES_INTERNAL_H
#include "changes.h"
#include "workspace/operations.h"

/* Charge both the baseline and all live comparison inputs. Reserve before
 * file replacement, including when an old tip must remain on abort. */
#define PATHS MU_CHANGE_PATHS
#define CHECKS 16u
#define BYTE_LIMIT (8u * 1024u * 1024u)
typedef struct { char *data; size_t size; } image_t;
typedef struct {
    char path[MU_WORKSPACE_PATH_CAP];
    image_t base, tip;
    size_t version, count, request, run;
    int selected, drift, uncertain, durable, cleanup;
} file_t;
typedef struct {
    file_t *actual, *reference;
    image_t sample;
    size_t tested;
    mu_check_t result;
    int uncertain;
} check_t;
struct mu_changes {
    char workspace[MU_WORKSPACE_PATH_CAP];
    mu_workspace_id_t id;
    size_t used, count, checks, clock, run;
    struct { size_t run, request, epoch; int returned, code; } command;
    file_t files[PATHS];
    check_t tests[CHECKS];
    const file_t *feedback_actual, *feedback_reference;
    file_t *pending;
    image_t next;
    int untracked, gap;
    char git_base[MU_PROCESS_CAPTURE_CAP * 4u + 1u], git_last[MU_PROCESS_CAPTURE_CAP * 4u + 1u];
    int git_gap;
};

int mu_changes_copy(mu_changes_t *s, image_t *dst, const char *data, size_t size);
#endif
