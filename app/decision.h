#ifndef MU_DECISION_INTERNAL_H
#define MU_DECISION_INTERNAL_H

#include "mu_session.h"
#include "shared/json.h"

/* One snapshot per projection generation. All retained payloads are
 * copied into this fixed pool before Host may archive or move its records. */
struct mu_decision_snapshot {
    mu_json_writer_t writer;
    size_t model, revision;
    int historical;
    mu_bytes_t *references;
    const struct mu_decision_state *states;
    size_t state_count;
};

/* Session has validated the complete source, including any restored records.
 * On success, summary borrows snapshot until copied into the candidate slot.
 * Resource failures outside the JSON pool replace the caller's pool diagnostic. */
mu_session_error_t mu_decision_build(struct mu_decision_snapshot *snapshot,
    const mu_session_config_t *config, mu_memory_mode_t mode, const mu_context_t *source, size_t cut,
    mu_bytes_t *summary, mu_session_resource_t *resource);

#endif
