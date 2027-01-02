#ifndef MU_WORKSPACE_OPERATIONS_H
#define MU_WORKSPACE_OPERATIONS_H
#include "env.h"
#include <sys/types.h>
#include <sys/stat.h>

/* Negative states are non-owning. Never retry close on a reused number. */
enum { MU_FD_CLOSE_FAILED = -2, MU_FILE_CLOSE_FAILED = -3, MU_FILE_DIRECTORY = -4 };
typedef struct {
    char *data;
    size_t capacity, size;
    int overflow;
} mu_capture_t;
/* Local inventory requires exact stdout, not a truncated display. */
const char *mu_env_collect(mu_env_t *env, const char *const *argv,
                                   const mu_cancel_t *cancel, mu_capture_t *capture);
int mu_workspace_root(const char *workspace, const mu_workspace_id_t *expected, mu_workspace_id_t *opened);
/** Visit each directory before descending and each regular, single-link
 * file in a private tree. The callback borrows a root-relative path and
 * st_mode for the call only. Return zero to abort (including when a depth
 * or entry budget would be exceeded). Do not mutate the tree during a
 * visit. Return nonzero only after a complete walk with successful cleanup.
 * No exclusion rules. A NULL id accepts the current root identity. */
typedef int (*mu_workspace_visit_fn)(void *context, const char *path, mode_t mode);
int mu_workspace_visit(const char *root, const mu_workspace_id_t *id, mu_workspace_visit_fn visit, void *context);
/* A private copy must contain exactly the distinct listed files (0600,
 * single links) and their ancestors. No hidden-name or discovery exclusions.
 * Return nonzero on a complete match; count zero requires an empty tree. */
int mu_workspace_exact(const char *root, const mu_workspace_id_t *id, const char *const *paths, size_t count);
/* Conflicting ASCII paths have identical names, a file used as a
 * directory, or a common component with two case spellings. */
int mu_workspace_conflict(const char *a, const char *b);
/* Check an absent target under an identified source root. Inspect ancestor
 * names only, rejecting case aliases and inaccessible or linked parents. */
int mu_workspace_vacant(const char *root, const mu_workspace_id_t *id, const char *path, const mu_cancel_t *cancel);
/* Trusted copy only, unopened destination in an unrestricted private
 * bootstrap view. Exclusive creation; identical sync and cleanup facts as
 * mu_env_replace. Never expose to actions or use for export. */
#define MU_WORKSPACE_DEPENDENCY_CAP (1024u * 1024u)
mu_replacement_t mu_workspace_seed(mu_env_t *env, const char *path, const char *data, size_t size,
    const mu_cancel_t *cancel);
/* Create missing private ancestors during trusted bootstrap, never via a
 * restricted action view. Nonzero on success; failures can leave directories. */
int mu_workspace_parents(mu_env_t *env, const char *path);
int mu_workspace_directory(mu_env_t *env, const char *relative);
int mu_readable_file(int inspected);
int mu_local_inspect(int parent, const char *name);
int mu_local_path(const char *path);
int mu_local_same_file(const struct stat *a, const struct stat *b);
int mu_local_text(const unsigned char *bytes, size_t size);
static inline int mu_continuation(int c) { return ((unsigned char)c & 192u) == 128u; }
typedef enum { MU_TEXT_OK, MU_TEXT_SKIP, MU_TEXT_CANCELLED, MU_TEXT_ERROR, MU_TEXT_CLOSE_FAILED } mu_text_result_t;
mu_text_result_t mu_local_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error);
mu_text_result_t mu_binary_snapshot(int inspected, const struct stat *before, const mu_cancel_t *cancel,
    char *buffer, const char **error);
#endif
