#ifndef MU_DECIMAL_H
#define MU_DECIMAL_H
#include <stddef.h>
#include <stdint.h>
/** Parse a nonempty sequence of ASCII decimal digits into a size_t.
 * Reject missing input, whitespace, signs, suffixes and overflow without
 * changing the caller's output. Zero is a valid revision. */
static inline int mu_decimal(const char *p, size_t *out)
{
    size_t n = 0;
    if (!p || !*p) return 0;
    for (; *p; ++p) {
        if (*p < '0' || *p > '9' || n > (SIZE_MAX - (size_t)(*p - '0')) / 10) return 0;
        n = 10 * n + (size_t)(*p - '0');
    }
    *out = n;
    return 1;
}
#endif
