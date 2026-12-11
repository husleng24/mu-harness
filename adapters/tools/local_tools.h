#ifndef MU_LOCAL_TOOLS_H
#define MU_LOCAL_TOOLS_H
#include "mu_adapter.h"
#include <stdint.h>

/** @file local_tools.h
 * @brief Linux file and foreground-process tools using the common Host contract.
 */
#define MU_LOCAL_OUTPUT_CAP 32768u /**< Maximum encoded observation bytes per action. */
#define MU_LOCAL_FILE_CAP 262144u /**< Maximum existing/resulting text-file bytes for mutation. */
#define MU_LOCAL_ARGUMENT_CAP 65536u /**< Maximum JSON argument bytes for write/edit/process. */
#define MU_PROCESS_CAPTURE_CAP 2048u /**< Captured prefix bytes per output stream; excess is drained. */

/** Caller-owned configuration, borrowed unchanged until successful adapter close. */
typedef struct {
    const char *workspace; /**< Existing absolute directory, 1..1023 bytes; no links/dot components or trailing slash. */
    uint64_t process_timeout_ms; /**< Per-command monotonic deadline, 1..3600000 milliseconds, excluding bounded cleanup. */
} mu_local_tools_config_t;

/** Construct read_file, write_file, edit_file and run_process without allocation or I/O.
 * Metadata is immutable static storage. open owns one workspace directory; execute
 * alone creates mutation/process effects, after Host authorization. validate only
 * parses arguments. All operations are synchronous and serialized per instance.
 * See read_file.h for the unchanged read contract.
 *
 * write_file accepts exactly {path,content,overwrite}; false requires absence,
 * true permits creation or replacement. edit_file accepts {path,old_text,new_text};
 * the nonempty old_text must match exactly once, counting overlapping matches.
 * Arguments are strict UTF-8 JSON, without duplicate keys or embedded NUL. Paths
 * are relative, at most 1023 bytes, with no empty/dot components or symlinks.
 * Mutations accept only bounded NUL-free UTF-8 regular single-link files. Existing
 * files must be owned and owner-writable by the effective UID, without extended
 * attributes or set-ID/sticky bits. Inherited temporary-file attributes, including
 * directory default ACLs, are rejected before writing content or widening mode.
 * Basic mode bits are preserved; new files are 0600. Parent directories must exist. Files exceeding MU_LOCAL_FILE_CAP fail
 * unchanged. No-op changes do not replace the inode.
 *
 * A complete same-directory temporary file is synchronized before replacement.
 * Creation uses Linux renameat2(RENAME_NOREPLACE); unsupported filesystems fail,
 * without a weaker fallback. Existing-target identity/timestamps are rechecked
 * before rename. Callers must serialize uncooperative writers: this is NOT an
 * atomic compare-and-swap and does not protect the final check/rename interval.
 * Mutation JSON reports applied, durability_confirmed, cleanup_pending, the primary
 * error, a separate cleanup_error, and change (path, byte counts, before/after
 * prefixes, preview_truncated). applied describes target replacement, not all
 * filesystem effects: true confirms replacement, false means no replacement by
 * this action, and null means EIO/interruption left the replacement outcome
 * uncertain. Never automatically retry an uncertain mutation. Error strings are
 * "none" on success. change describes prepared content, not proof of commit.
 * Prefixes are at most 2048 UTF-8-complete bytes each, not a patch or a workspace-wide diff.
 * Failure/cancellation after replacement never claims unchanged or rolls back.
 * A failed temporary-file cleanup is retained for close; further mutations fail.
 *
 * run_process accepts exactly {argv,cwd}; argv has 1..64 strings, the first is
 * nonempty and at most 1023 bytes; other arguments may be empty. cwd is "." or
 * a relative directory under the workspace, at most 1023 bytes. No implicit
 * shell, terminal input or background services. Programs without a slash are
 * searched only in /usr/bin then /bin. The environment is exactly PATH=/usr/bin:/bin,
 * LANG=C and LC_ALL=C; Linux close_range(2) closes other inherited descriptors
 * before exec. It requires Linux 5.9+ and syscall permission; unsupported/blocked
 * close_range fails without executing the program, not a descriptor-leaking fallback. This
 * prevents default environment/descriptor inheritance, NOT same-UID access to
 * other files, processes, credentials or the network; execution is NOT sandboxed.
 *
 * Process JSON reports started (a child was forked, NOT proof of exec), launch_errno
 * when reported by the launcher, exit_code (direct child, null if unavailable), signal, timed_out,
 * cancelled, output_incomplete, stdout_truncated, stderr_truncated, stdout, stderr
 * and encoding="escaped-bytes". Printable ASCII and LF/CR/TAB are preserved,
 * backslashes doubled, other bytes rendered as \\xHH. Both streams are drained
 * concurrently after their capture limits. Nonzero exits/signals/start failures
 * are ERROR observations, not adapter failures. Early argument/cancellation/result
 * allocation failures may instead return bounded plain-text diagnostics.
 * Timeout/cancel sends TERM, then
 * KILL after 200 ms; pipe/reap cleanup has a further 1000 ms budget. Remaining
 * same-group descendants receive a group KILL before the leader is reaped even
 * on normal exit; only the direct child is waited for. Escaped or privileged
 * descendants are not guaranteed controlled; held pipes are closed with an explicit
 * incomplete flag. A retained unreaped child makes execute fail and close retain
 * the owner until explicit cleanup succeeds; callers must not reap these children.
 *
 * Filesystem calls are cooperatively cancellable between calls, not preemptible.
 * Deadlines are not hard real-time guarantees and do not bound child memory/CPU,
 * file writes or descendant count; separate OS isolation is the caller's policy.
 * No callbacks retain request views, retry actions or change authorization. Output
 * borrows follow mu_tool_output_t. Failed close retains the configuration and
 * instance for explicit cleanup, never further execution. Linux procfs is required.
 * @param[in] configuration Borrowed configuration, including workspace; NULL is rejected by open.
 * @return Descriptor with required callbacks; invalid configuration fails in open.
 */
mu_tool_adapter_t mu_local_tools(const mu_local_tools_config_t *configuration);
#endif
