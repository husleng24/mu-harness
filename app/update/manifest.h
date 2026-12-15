#ifndef MU_UPDATE_MANIFEST_H
#define MU_UPDATE_MANIFEST_H

#include <stddef.h>
#include <stdint.h>

/** @file manifest.h
 * @brief Verify a bounded, signed v1 update manifest without performing I/O.
 */
#define MU_UPDATE_MANIFEST_MAX (16u * 1024u) /**< Maximum envelope bytes. */
#define MU_UPDATE_ASSET_MAX (64u * 1024u * 1024u) /**< Maximum executable bytes. */

/** Self-contained metadata for one stable release. */
typedef struct {
    char version[33]; /**< NUL-terminated X.Y.Z, without the tag prefix. */
    uint64_t size; /**< Exact byte count, or zero if this target is absent. */
    unsigned char sha256[32]; /**< Binary digest, zeroed for an absent target. */
} mu_update_asset_t;

/** Compare two NUL-terminated X.Y.Z versions numerically.
 * Each component is an unsigned 32-bit decimal without leading zeroes.
 * @return -1, 0, 1 for less, equal, greater, or 2 for any invalid input.
 */
int mu_update_compare(const char *a, const char *b);

/** Verify an envelope of length bytes with a trusted raw Ed25519 public key.
 * The target is a built-in target name without "mu-". All inputs are borrowed
 * until return. The envelope need not be NUL-terminated. Every record must be
 * valid, including records for other targets. Concurrent calls are independent.
 * @return NULL on success, including a verified release with no matching
 * target (out->size == 0). Failure returns a static diagnostic and leaves
 * out unchanged. This checks neither release freshness nor executable bytes.
 */
const char *mu_update_manifest(const void *data, size_t length, const unsigned char key[32],
                               const char *target, mu_update_asset_t *out);

#endif
