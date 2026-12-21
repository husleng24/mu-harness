#ifndef MU_EXPERIENCE_H
#define MU_EXPERIENCE_H

#include <stddef.h>

/** @file mu_experience.h
 * @brief Infer a candidate evidence path from accepted examples in one scope.
 *
 * A caller owns and zero-initializes one instance per workspace and convention.
 * Serialize access. Rebuild from eligible examples after any change or revocation.
 * No allocation, tool calls or file access. A match is never an authorization,
 * evidence of existence or proof that the proposed source is still correct.
 */
typedef enum {
    MU_EXPERIENCE_INSUFFICIENT, /**< Fewer than two distinct subjects. */
    MU_EXPERIENCE_MATCH,        /**< A single supported pattern fits all examples. */
    MU_EXPERIENCE_CONFLICT,     /**< Ambiguous, unsupported or contradictory examples. */
    MU_EXPERIENCE_INVALID,      /**< Invalid argument. */
    MU_EXPERIENCE_FULL          /**< Input or output would exceed the path bound. */
} mu_experience_result_t;

/** Caller storage. Fields are private to the implementation. */
typedef struct {
    char sample[1024]; /**< One path, with the same capacity as the local reader. */
    size_t start, length; /**< Location of the first example's subject. */
    mu_experience_result_t state; /**< Evidence accumulated so far. */
} mu_experience_t;

/** Add an accepted subject and relative path, borrowing both NUL-terminated
 * strings only for this call. Subject tokens contain ASCII letters, digits,
 * underscores or hyphens, up to 128 bytes (the knowledge key limit).
 * A path of at most 1023 bytes must contain the subject exactly once as a
 * whole identifier bounded by dots, slashes, underscores or path ends. Other
 * path tokens use the same alphabet. Repeated examples of one subject cannot
 * establish a rule.
 * @return Updated evidence status. Unsupported grammar or disagreement makes
 * CONFLICT permanent for this instance. INVALID (null or empty input) and
 * FULL do not modify it. Stop on either error, never learn from a partial set.
 */
mu_experience_result_t mu_experience_add(mu_experience_t *memory, const char *subject, const char *path);

/** Substitute one subject token using all evidence so far. Inputs are borrowed
 * for the call. The subject must meet the key grammar of mu_experience_add.
 * Output must not overlap inputs. Capacity is in bytes including the NUL.
 * @return MATCH writes one complete candidate. Otherwise output is unchanged.
 * INVALID indicates invalid pointers or subject. FULL includes a predicted
 * path over 1023 bytes even if the supplied buffer is larger.
 */
mu_experience_result_t mu_experience_predict(const mu_experience_t *memory, const char *subject,
                                              char *out, size_t capacity);
#endif
