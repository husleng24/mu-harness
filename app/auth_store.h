#ifndef MU_AUTH_STORE_H
#define MU_AUTH_STORE_H
#include "models/codex/auth.h"

/** @file auth_store.h
 * @brief Private Linux credential storage; caller serializes operations per handle.
 */

/** Private credential-store handle. A successful open owns both descriptors and
 * an exclusive nonblocking lock until close. Do not copy or share live handles.
 */
typedef struct {
    int directory; /**< Owned directory descriptor, -1 after close. */
    int lock;      /**< Owned exclusive lock descriptor, -1 after close. */
} mu_auth_store_t;

/** Open an absolute, symlink-free path; create only its final directory (0700)
 * when create is nonzero. All ancestors must already exist. The final directory
 * must be owned by the current user and have mode 0700. Only mu's fixed filenames
 * are accessed. Failure leaves store unchanged; BUSY means another process owns
 * the lock. The lock file stays present after close to avoid inode-lock races.
 * Paths under a Git worktree marker (.git) are refused to avoid saving secrets
 * inside a checkout. Caller still must choose private storage, not other VCS roots.
 * @param[in] path Absolute directory path, no empty/dot/dot-dot components.
 * @param[in] create Nonzero permits creation of the final directory only.
 * @param[out] store Non-NULL destination, unchanged on error.
 * @return OK with owned descriptors, or explicit path/I/O/not-found/busy failure.
 */
mu_auth_result_t mu_auth_store_open(const char *path, int create, mu_auth_store_t *store);

/** Load codex.json under the lock. Require a regular, singly linked, owner-only
 * 0600 file <= MU_AUTH_JSON_CAP bytes. Output is unchanged on error; no I/O to
 * Pi/Codex stores and no network or refresh are performed.
 * @param[in] store Successfully opened, still locked handle.
 * @param[out] credential Non-NULL output, unchanged on error.
 * @return OK or an explicit not-found/unsafe/I/O/format/capacity/allocation error.
 */
mu_auth_result_t mu_auth_store_load(const mu_auth_store_t *store, mu_auth_credential_t *credential);

/** Atomically replace a validated target through an exclusive 0600 temporary
 * file, file fsync, rename, then directory fsync. An existing temporary file is
 * not overwritten. Errors before rename preserve the old target; DURABILITY
 * means rename happened but its persistence could not be confirmed. A refresh
 * may already have rotated server state even when this local write fails.
 * @param[in] store Successfully opened, still locked handle.
 * @param[in] credential Non-NULL valid credential, borrowed only for this operation.
 * @return OK or explicit failure; DURABILITY differs from an uncommitted write.
 */
mu_auth_result_t mu_auth_store_save(const mu_auth_store_t *store, const mu_auth_credential_t *credential);

/** Remove only mu's credential file. Missing is OK; unsafe targets are rejected.
 * DURABILITY means removal happened but directory fsync failed. This is local
 * logout, not revocation of the provider's grant or deletion of another app's login.
 * @param[in] store Successfully opened, still locked handle.
 * @return OK, UNSAFE, IO or DURABILITY. No new login is attempted.
 */
mu_auth_result_t mu_auth_store_logout(const mu_auth_store_t *store);

/** Close both owned descriptors once, invalidating the handle even on I/O error.
 * @param[in,out] store Non-NULL successfully opened, not yet closed handle.
 * @return OK or IO; never retry close on these descriptor numbers.
 */
mu_auth_result_t mu_auth_store_close(mu_auth_store_t *store);
#endif
