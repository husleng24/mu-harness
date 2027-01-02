#ifndef MU_TARGET_H
#define MU_TARGET_H
#include "operations.h"

/* A single inspected preimage. Always finish, even after failed inspection.
 * The action layer may build an edit, reserve its receipt and check evidence
 * between inspection and publication. It never handles temporary files. */
typedef struct {
    char path[MU_WORKSPACE_PATH_CAP], *leaf;
    int parent, inspected, fd, exists;
    int missing; /* A required leaf was absent at inspection, before any publication. */
    struct stat before;
    char *old;
    size_t size;
    mu_replacement_t result;
} mu_target_t;
int mu_target_parent(mu_env_t *env, const char *name, char *path, char **leaf);
const char *mu_target_open(mu_env_t *env, mu_target_t *target, const char *path,
    int allow_create, int allow_replace, const mu_cancel_t *cancel);
const char *mu_target_publish(mu_env_t *env, mu_target_t *target,
    const char *next, size_t size, const mu_cancel_t *cancel);
mu_replacement_t mu_target_finish(mu_env_t *env, mu_target_t *target, const char *error);
#endif
