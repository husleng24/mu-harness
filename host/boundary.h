#ifndef MU_HOST_BOUNDARY_H
#define MU_HOST_BOUNDARY_H

#include "mu_host.h"

/* Session-only preflight. NULL measures the active projection. A candidate
 * borrows the same live source and scratch space as mu_host_set_context,
 * only for this call. No selection, attempt or dispatch is committed. */
mu_result_t mu_host_measure(void *state, size_t size, const mu_host_context_t *candidate,
                            mu_model_measure_fn measure, mu_model_measurement_t *measurement);

#endif
