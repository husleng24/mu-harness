#ifndef MU_DECISION_LOCAL_H
#define MU_DECISION_LOCAL_H

#include "context.h"
#include "mu_decision.h"
#include "actions/local_tools.h"

/** @file decision_local.h
 * @brief One-shot, explicit binding of local observations and read_evidence.
 */

/** One task's bounded scratch for ranges and index into the borrowed task.
 * Keep the owner at a stable address. The descriptors refer back to it. */
typedef struct {
    mu_decision_memory_t memory; /**< Bind to the same single-task session. */
    mu_local_evidence_t evidence; /**< Bind to that task's local tools only. */
    const char *task; /**< Original task only, never a tool result or a workspace rule. */
    size_t names; /**< Number of unique names in the task. */
    unsigned short starts[(MU_CONTEXT_TASK_CAP + 1u) / 2u]; /**< Sorted byte offsets into task. */
    char key[1152]; /**< Private range identifier or mutation target. */
    char detail[256]; /**< Private metadata including optional inline text. */
    char range[MU_READ_RANGE_CAP + 64]; /**< One complete range with its size and continuation flag. */
    char lines[MU_READ_RANGE_CAP]; /**< Whole matching lines, a subset of one range. */
    mu_fact_source_t sources[MU_DIRECTORY_RULE_CAP]; /**< Distinct rule updates in one observation. */
    unsigned char source_text[MU_LOCAL_OUTPUT_CAP]; /**< Decoded names and bodies outlive the JSON parser. */
} mu_local_decision_t;

/** Bind both descriptors in an unused owner. No allocation, authorization or
 * I/O. Keep it live and exclusively assigned to this task through cleanup.
 * @param[out] owner Non-NULL, separate storage with a stable address.
 * @param[in] task Original NUL-terminated user task, immutable until cleanup.
 * May be NULL to omit identifier-based excerpts.
 * @return MU_OK or MU_INVALID_ARGUMENT for a null owner or a task exceeding
 * MU_CONTEXT_TASK_CAP. No binding is established on failure.
 */
mu_result_t mu_local_decision_init(mu_local_decision_t *owner, const char *task);

/** Construct the built-in reader for exactly this session descriptor.
 * No authority, snapshot or callback is imported. Borrow memory until close. */
mu_local_evidence_t mu_local_decision_reader(mu_decision_memory_t *memory);

#endif
