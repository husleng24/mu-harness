#ifndef MU_MUTATION_H
#define MU_MUTATION_H
#include "env.h"
#include "local_limits.h"

/** Build an owned, bounded change preview before publication. Both UTF-8
 * images are non-NULL. When after_digest is supplied, include both SHA-256
 * digests. A NULL before_digest denotes a previously absent path.
 * Reserve extra bytes for trusted receipt fields before allowing effects.
 * Free on all paths; NULL means no mutation may start. */
char *mu_change_json(const char *path, const char *before, size_t before_size,
                     const char *after, size_t after_size,
                     const char *before_digest, const char *after_digest, size_t reserved);
/** Format an actual outcome into MU_LOCAL_OUTPUT_CAP bytes without allocation.
 * change is the prepared preview or NULL; feedback is a trusted JSON suffix.
 * Returns length, or -1 with empty text. Failure never implies rollback. */
int mu_write_receipt(char *text, mu_replacement_t result, const char *change, const char *feedback);
#endif
