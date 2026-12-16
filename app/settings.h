#ifndef MU_SETTINGS_H
#define MU_SETTINGS_H
#include <stddef.h>
/** @file settings.h
 * @brief Bounded, user-owned interactive defaults; never credentials or grants.
 */
#define MU_SETTINGS_BYTES 1024u /**< Maximum JSON file bytes. */
#define MU_SETTINGS_PATH 4096u /**< Maximum directory path including NUL. */
/** Owned selections; copying this structure does not leave borrowed pointers. */
typedef struct {
    char provider[32]; /**< Nonempty printable ASCII word, at most 31 bytes. */
    char model[128]; /**< Printable ASCII word; empty only before selection. */
    size_t requests; /**< Positive per-session HTTP limit, at most 128. */
    size_t steps; /**< Positive kernel request limit, at most 128. */
    char effort[8]; /**< Native catalog level for this pair; empty means omit. */
} mu_settings_t;
/** Check an ID without accessing external state; empty strings are invalid.
 * @param text Non-NULL terminated text.
 * @param capacity Destination capacity including NUL.
 * @return Nonzero for a printable ASCII word fitting the capacity.
 */
int mu_settings_word(const char *text, size_t capacity);
/** Resolve MU_CONFIG_DIR, otherwise HOME/.mu, without filesystem I/O.
 * @return NULL on success, or a static diagnostic; output unchanged on error.
 */
const char *mu_settings_directory(char path[MU_SETTINGS_PATH]);
/** Explicitly create only the last directory component if missing, then
 * verify ownership and privacy through no-follow traversal. Reject checkout
 * parents before creation. No settings are loaded or changed. Returns NULL
 * or a static diagnostic. */
const char *mu_settings_ensure_history_directory(const char *directory);
/** Read settings.json using no-follow directory traversal and bounded strict JSON.
 * The final directory must be owned by this UID with mode 0700; the file must be
 * a single-link, same-UID regular file with mode 0600. No directories or locks
 * are created. Missing path/file succeeds with present=0 and unchanged values.
 * Missing optional limits inherit the caller's initialized defaults. Missing
 * effort always means the provider default, never a previous selection. Other
 * errors leave settings unchanged, never silently substituting defaults.
 * @param directory Absolute path, no dot components, trailing slash or symlinks.
 * @param settings Non-NULL initialized defaults, replaced on successful load.
 * @param present Non-NULL output, set to 1 only after successful complete load.
 * @return NULL on success, otherwise a static content-free diagnostic.
 */
const char *mu_settings_load(const char *directory, mu_settings_t *settings, int *present);
/** Explicitly replace settings.json; serialized with a nonblocking directory lock.
 * Validates nonempty IDs and limits; may create only the final 0700 directory.
 * Uses a 0600 exclusive .settings.tmp, file fsync, rename and directory fsync.
 * Existing unsafe targets and stale temporaries are not followed or removed.
 * An error after replacement/close may leave changed data or a temporary file;
 * the diagnostic does not promise rollback. No implicit retry or credentials.
 * @return NULL on success, otherwise a static diagnostic. Calls are synchronous;
 * filesystem calls cannot be preempted. Same-UID hostile writers are not isolated.
 */
const char *mu_settings_save(const char *directory, const mu_settings_t *settings);
#endif
