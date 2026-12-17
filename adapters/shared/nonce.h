#ifndef MU_NONCE_H
#define MU_NONCE_H
#include <stdint.h>
#include <unistd.h>
#ifndef __APPLE__
#include <sys/random.h>
#endif

/** Obtain a short opaque local identifier. Zero means no value was
 * produced. Callers still check their own live namespace for collisions. */
static inline int mu_nonce(uint64_t *value)
{
#ifdef __APPLE__
    return getentropy(value, sizeof(*value)) == 0;
#else
    return getrandom(value, sizeof(*value), GRND_NONBLOCK) == (ssize_t)sizeof(*value);
#endif
}
#endif
