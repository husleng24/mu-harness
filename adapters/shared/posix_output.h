#ifndef MU_POSIX_OUTPUT_H
#define MU_POSIX_OUTPUT_H
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
/** @file posix_output.h
 * @brief Deadline-bounded terminal/pipe output shared by CLI and authentication.
 */
/** Output result; partial writes are not rolled back. */
typedef enum {
    MU_POSIX_OK, /**< All bytes written and descriptor flags restored. */
    MU_POSIX_IO, /**< Clock, descriptor, write or flag-restoration failure. */
    MU_POSIX_TIMEOUT, /**< Deadline elapsed; output may be partial. */
    MU_POSIX_CANCELLED /**< Cancellation observed; output may be partial. */
} mu_posix_result_t;
/** Read monotonic milliseconds without allocation.
 * @return Clock value, or UINT64_MAX if unavailable/unrepresentable.
 */
uint64_t mu_posix_now_ms(void);
/** Write text using poll and nonblocking writes, then restore descriptor flags.
 * Caller serializes use of the stream and its shared open-file description and
 * handles SIGPIPE. Restoration failure overrides timeout/cancellation. No borrow
 * survives return; this does not undo bytes already written.
 * @param[in,out] output Non-NULL stream backed by a writable descriptor.
 * @param[in] text Non-NULL terminated text.
 * @param[in] deadline Absolute monotonic deadline in milliseconds.
 * @param[in] cancel Optional signal flag, valid until return; nonzero cancels.
 * @return Output result, including flush/restoration errors.
 */
mu_posix_result_t mu_posix_notice(FILE *output, const char *text, uint64_t deadline,
                                 const volatile sig_atomic_t *cancel);
#endif
