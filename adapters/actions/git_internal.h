#ifndef MU_GIT_INTERNAL_H
#define MU_GIT_INTERNAL_H
#include "workspace.h"
#include "local_internal.h"
#include "shared/text.h"

#define MU_GIT_INVENTORY (4u*1024u*1024u)
#define MU_TRANSFER_BYTES 16384u
#define MU_GIT_ID 65u
typedef struct { char path[MU_WORKSPACE_PATH_CAP]; mu_workspace_id_t id; } place_t;
typedef struct {
    uint64_t timeout_ms;
    mu_environment_t *execution;
    mu_files_t *files;
    mu_workspace_id_t registry;
    int bound;
    char *data;
    size_t size;
} git_t;
typedef struct { int present, executable; char text[MU_TRANSFER_BYTES+1]; } content_t;

/* Every invocation is supervised in the verified directory. The byte
 * result borrows git_t to the next invocation and may contain NUL. */
const char *mu_git_run(git_t *g, const place_t *at, const mu_cancel_t *cancel, const char *const *args);
int mu_git_oid(const char *s);
const char *mu_git_head(git_t *g, const place_t *at, const mu_cancel_t *cancel, char *oid);
const char *mu_git_inventory(git_t *g, const place_t *at, const mu_cancel_t *cancel,
                             const char *oid, size_t *files, size_t *bytes);
const char *mu_git_status(git_t *g, const place_t *at, const mu_cancel_t *cancel, int ignored, mu_text_t *out);
const char *mu_git_blob(git_t *g, const place_t *at, const mu_cancel_t *cancel,
                        const char *oid, const char *path, content_t *out);
#endif
