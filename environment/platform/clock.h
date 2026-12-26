#ifndef MU_CLOCK_H
#define MU_CLOCK_H
#include <stdint.h>
/** Read monotonic milliseconds without allocation.
 * @return Clock value, or UINT64_MAX if unavailable/unrepresentable.
 */
uint64_t mu_posix_now_ms(void);
#endif
