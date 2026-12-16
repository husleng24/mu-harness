#ifndef MU_DECISION_LOCAL_H
#define MU_DECISION_LOCAL_H

#include "mu_decision.h"
#include "tools/local_tools.h"
#include "tools/read_file.h"

/** @file decision_local.h
 * @brief One-shot, explicit binding of local observations and read_evidence.
 */

/** Bounded scratch for a workspace path, two byte indices and short result
 * metadata. All fields are owned by one caller, at a stable address. */
typedef struct {
    mu_decision_memory_t memory; /**< Bind to the same single-task session. */
    mu_local_evidence_t evidence; /**< Bind to that task's local tools only. */
    char key[1152]; /**< Private range identifier or mutation target. */
    char detail[256]; /**< Private metadata including optional inline text. */
    char range[MU_READ_RANGE_CAP + 64]; /**< One complete range with its size and continuation flag. */
} mu_local_decision_t;

/** Bind both descriptors in an unused owner. No allocation, authorization or
 * I/O. Keep it live and exclusively assigned to this task through cleanup.
 * @param[out] owner Non-NULL, separate storage with a stable address.
 */
void mu_local_decision_init(mu_local_decision_t *owner);

#endif
