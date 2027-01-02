#ifndef MU_RUNTIME_H
#define MU_RUNTIME_H
#include "mu_cancel.h"
#include "mu_workspace_id.h"

/** @file runtime.h
 * @brief Exclusive Linux build-machine lease. See docs/repository-runtime.md
 * for the required trusted deployment. No automatic provisioning or launch.
 */
typedef struct mu_runtime mu_runtime_t;
/** Admit separate private sibling workspace and scratch directories on a
 * dedicated bounded tmpfs, and a dedicated empty cgroup v2 leaf. The caller
 * provisions and exclusively owns these resources until successful close.
 * Requires an unprivileged dedicated identity with no_new_privs, trusted
 * /bin, /lib and /usr trees without private data or extra mounts, and no
 * other writers. tmpfs must be nodev,nosuid, at most 32 MiB and 2048 inodes;
 * directories must be owned by this user and mode 0700. The domain leaf
 * must have memory.max=268435456, memory.swap.max=0, pids.max=64,
 * cpu.max="100000 100000", migration and kill permissions. All paths absolute,
 * immutable and symlink-free. Copies paths and pins identities. With readonly
 * set, commands may write scratch but not workspace. Returns NULL on failure
 * with a static diagnostic in the required error slot; stop on NULL rather
 * than passing it to an ordinary environment. No unrestricted fallback.
 * A successful admission is not a successful namespace installation: every
 * command must independently pass the enforcing launcher. */
mu_runtime_t *mu_runtime_open(const char *workspace, const char *scratch, const char *group,
    int readonly, const char **error);
/** As mu_runtime_open with the explicit full-build limits (160 MiB,
 * 8192 inodes, memory.max=805306368, cpu.max="400000 100000").
 * Unchanged user, filesystem, swap, pids, and cleanup requirements. */
mu_runtime_t *mu_runtime_open_build(const char *workspace, const char *scratch, const char *group,
    int readonly, const char **error);
/** As mu_runtime_open_build, explicitly allowing development tools that
 * inspect their own process tree and use pseudo-terminals. Each command
 * gets procfs for its new PID namespace and a fresh minimal /dev with
 * private devpts. The roots of /proc and /dev are read-only. Requires
 * a disposable guest with no private kernel or device data. A launch
 * failure never falls back to another environment. */
mu_runtime_t *mu_runtime_open_development(const char *workspace, const char *scratch, const char *group,
    int readonly, const char **error);
/** Nonzero for a lease admitted under the full-build limits. NULL is false. */
int mu_runtime_build(const mu_runtime_t *runtime);
/** Nonzero for the original workspace binding and allowed native write flag.
 * No execution, installation or grant. Serialized with all other operations. */
int mu_runtime_matches(const mu_runtime_t *runtime, const char *workspace,
    const mu_workspace_id_t *identity, int write);
/** Check an existing absolute directory before placing private data there.
 * Nonzero only outside the lease filesystem and toolchain mounts. No files
 * created. Requires stable canonical paths, no aliases or extra mounts, as
 * for admission. This does not check ownership or grant read/write access. */
int mu_runtime_external(const mu_runtime_t *runtime, const char *directory);
/** Discard all contents of the writable lease's private scratch directory,
 * retaining its root. Call only after all environment borrows have ended,
 * under the same exclusive deployment conditions as admission. Rechecks the
 * lease and empty group before removal. Never follows links. cancel must
 * be non-NULL. A NULL requested callback disables cancellation.
 * Zero on success. On failure or cancellation
 * some entries may already be gone; close and discard the slot. */
int mu_runtime_discard_scratch(mu_runtime_t *runtime, const mu_cancel_t *cancel);
/** Release after the environment closes. NULL accepted. Nonzero retains the
 * owner for cleanup only. Deployment is responsible for teardown after crash. */
int mu_runtime_close(mu_runtime_t *runtime);
#endif
