#ifndef MU_UPDATE_INSTALL_H
#define MU_UPDATE_INSTALL_H

#include "manifest.h"
#include <signal.h>
#include <sys/stat.h>

/** @file install.h
 * @brief Bounded, synchronous installation of a verified official release.
 */

/** One process-owned installation attempt. Do not copy, share or reenter.
 * Only path, changed and error are for callers. All survive close.
 */
typedef struct {
    char path[4096]; /**< Unescaped absolute target path, or empty if unavailable. */
    int changed; /**< 0 before replacement, 1 after replacement, -1 if uncertain. */
    const char *error; /**< First failure, including a rejected download chunk. */
    int directory, locked, writer, pending;
    struct stat temporary;
    mu_update_asset_t asset;
    uint64_t written;
    void *digest;
    const char *cleanup;
} mu_update_install_t;

/** Check that this running official image is the managed user copy.
 * Pass lock=0 for read-only inspection or 1 for a nonblocking exclusive lock.
 * The caller enforces build eligibility. Initialize by calling this once on an
 * idle owner. Always call close even on failure. Diagnostics are static,
 * with NULL denoting success throughout this interface.
 */
const char *mu_update_install_open(mu_update_install_t *install, int lock);

/** After locking, verifying the newer release and obtaining explicit consent,
 * copy the selected metadata and exclusively stage a new file in the same
 * directory. Any error ends this attempt. The old file remains untouched.
 */
const char *mu_update_install_begin(mu_update_install_t *install, const mu_update_asset_t *asset);

/** Transfer sink. Context is the open owner after begin. Consume borrowed
 * bytes in order and return 1, or record a terminal failure and return 0.
 */
int mu_update_install_write(void *context, const void *data, size_t length);

/** After a complete successful transfer, verify and probe the staged image,
 * replace once and check the result. target is the built-in release name
 * without "mu-". stop is a borrowed non-NULL cancellation flag. Cancellation
 * ceases to prevent replacement at rename. Check changed even on failure.
 * The caller must own child reaping and exclude concurrent external writers.
 */
const char *mu_update_install_commit(mu_update_install_t *install, const char *target,
                                     const volatile sig_atomic_t *stop);

/** Release resources, remove only this attempt's staged file and unlock.
 * Return cleanup failures separately. Never roll back or retry a replacement.
 */
const char *mu_update_install_close(mu_update_install_t *install);

#endif
