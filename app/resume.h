#ifndef MU_RESUME_H
#define MU_RESUME_H
#include "context.h"
#include "store/history.h"

/** @file resume.h
 * @brief Prepare one untrusted, bounded USER attachment from public history.
 * No native model state, tool calls, authorization or background submission.
 */
typedef struct {
    mu_history_info_t source; /**< Absolute head at selection, used to fence the next USER. */
    size_t first, last; /**< Inclusive selected turns. Both zero for original goal only. */
    size_t corrections; /**< Earlier steering retained in an automatic suffix. */
    size_t size; /**< Exact encoded bytes, excluding the trailing NUL. */
    char json[MU_CONTEXT_ATTACHMENT_CAP + 1u]; /**< Valid only on successful selection. */
} mu_resume_t;

/** Select an inclusive, one-based range; last zero means through the latest.
 * Both zero suggest all turns. On capacity try the complete suffix from the
 * latest published observation, then just the final turn. Both keep the
 * original goal and published steering. goal_only selects just the original task without tools.
 * Session zero selects the most recent accepted USER. Returned text is the
 * exact attachment to preview. USERs carry only task text. Prior tool results
 * can include directory rules, skill text and other untrusted historical data.
 * Caller owns the output, must discard it on error, recheck before dispatch,
 * and bind source.ref for transactional revision checking.
 * @return NULL on success or a static diagnostic. Serialized local I/O only.
 */
const char *mu_resume_select(mu_history_t *history, size_t session, size_t first, size_t last,
                             int goal_only, mu_resume_t *out);
/** Human-readable last confirmed stop. An interrupted turn has no finish. */
const char *mu_resume_outcome(const mu_history_info_t *info);
#endif
