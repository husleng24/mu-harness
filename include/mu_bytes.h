#ifndef MU_BYTES_H
#define MU_BYTES_H
#include <stddef.h>
/** @file mu_bytes.h
 * @brief Borrowed byte spans shared by the kernel and independent protocols.
 */
/** A byte span, not necessarily NUL-terminated.
 * Ownership and lifetime are specified by the containing API.
 */
typedef struct {
    const unsigned char *data; /**< Readable bytes; NULL is allowed only for size 0. */
    size_t size;               /**< Byte count, without an implicit terminator. */
} mu_bytes_t;
#endif
