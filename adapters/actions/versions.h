#ifndef MU_ACTION_VERSIONS_H
#define MU_ACTION_VERSIONS_H
#include "workspace/snapshot.h"
#include <stddef.h>

/** Compute the SHA-256 of exactly size readable bytes in lowercase hexadecimal.
 * Supply separate storage for 65 characters including the terminator.
 * Return zero on success. No I/O or retained borrows. Fails without native
 * digest support and leaves the output unchanged on error. */
int mu_file_digest(const void *bytes, size_t size, char digest[65]);

typedef enum {
    MU_VERSIONS_OK,
    MU_VERSIONS_ERROR,
    MU_VERSIONS_PATH_LIMIT /**< Distinct published paths exceed the review capacity. */
} mu_versions_result_t;

/** Recheck last published native replacements before resuming a task.
 * workspace is already authorized for reads and must match expected.
 * visit streams published observations matching native mutation proposals,
 * in execution order. emit receives borrowed public JSON facts about this
 * inspection only. current_bytes reports match, changed, missing, or unknown
 * for unavailable or legacy evidence. verification remains unknown.
 * Each callback returns zero on success. The workspace, expected identity and
 * cancellation descriptor must remain valid for this call. The path limit
 * applies across Runs and is checked before any emission. Discard the entire
 * handoff unless this returns MU_VERSIONS_OK. No snapshots are persisted.
 * A matching digest is not a test, proof of authorship, or permission. */
mu_versions_result_t mu_versions_review(const char *workspace, const mu_workspace_id_t *expected,
    const mu_cancel_t *cancel, int (*visit)(void *, int (*)(void *, const char *), void *), void *source,
    int (*emit)(void *, const char *), void *context);
#endif
