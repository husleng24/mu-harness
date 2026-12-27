#ifndef MU_CANCEL_H
#define MU_CANCEL_H

/** Cooperative cancellation, not a preemptive interrupt.
 * Signals only set the caller's flag; they never drive the host or kernel.
 */
typedef struct {
    /** Query cancellation; NULL disables it. Host and adapters may query multiple
     * times per request. Once nonzero, the result must remain nonzero until the
     * run ends. Querying must not reenter the host or mutate run configuration.
     * @param[in,out] context Caller-owned query state; validity is defined by this callback.
     * @return Zero to continue; nonzero to request cancellation.
     */
    int (*requested)(void *context);
    void *context; /**< Passed unchanged to requested; keep valid throughout the run. */
} mu_cancel_t;

#endif
