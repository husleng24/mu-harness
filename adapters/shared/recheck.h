#ifndef MU_RECHECK_H
#define MU_RECHECK_H
#include "mu_decision.h"

/* Shared time rule for independently established input epochs. The caller
 * handles unknown input and later interrupted attempts before consulting it. */
static inline mu_evidence_kind_t mu_recheck_kind(size_t input, size_t last, int known, int same)
{
    if (last < input) return MU_EVIDENCE_UNCHECKED;
    if (!known) return MU_EVIDENCE_UNKNOWN;
    return same ? MU_EVIDENCE_RESULT : MU_EVIDENCE_CHANGED;
}
#endif
