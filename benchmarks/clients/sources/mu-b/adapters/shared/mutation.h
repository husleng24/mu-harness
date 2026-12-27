#ifndef MU_MUTATION_H
#define MU_MUTATION_H
#include "environment.h"
#include "local_limits.h"

/** Build an owned, bounded change preview before publication. Both UTF-8
 * images are non-NULL. Free on all paths; NULL means no mutation may start. */
char *mu_change_json(const char *path, const char *before, size_t before_size,
                     const char *after, size_t after_size);
/** Format an actual outcome into MU_LOCAL_OUTPUT_CAP bytes without allocation.
 * change is the prepared preview or NULL; feedback is a trusted JSON suffix.
 * Returns length, or -1 with empty text. Failure never implies rollback. */
int mu_write_receipt(char *text, mu_replacement_t result, const char *change, const char *feedback);
#endif
