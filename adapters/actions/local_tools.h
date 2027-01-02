#ifndef MU_LOCAL_TOOLS_H
#define MU_LOCAL_TOOLS_H
#include "mu_adapter.h"
#include "workspace/content.h"
#include "shared/receipt.h"
#include "mcp/mcp.h"
#include "workspace/changes.h"
#include "context/skills.h"
#include "context/rules.h"

/** @file local_tools.h
 * @brief Linux and macOS file and foreground-process tools using the common Host contract.
 */
#define MU_READ_RANGE_CAP 24576u /**< Requested bytes and quoted text budget per read_file page. */
#define MU_LOCAL_VERSION_CAP (8u * 1024u * 1024u) /**< Bytes for task-local overwrite evidence, including records. */

/** Classify local requests without parsing arguments or granting permission. */
typedef enum {
    MU_LOCAL_MCP = -2, /**< One frozen external tool. Always requires authorization. */
    MU_LOCAL_UNAVAILABLE = -1, /**< Unknown or disabled in the supplied scope. */
    MU_LOCAL_READ, MU_LOCAL_WRITE, MU_LOCAL_EDIT, MU_LOCAL_PROCESS, MU_LOCAL_LOG,
    MU_LOCAL_START, MU_LOCAL_INPUT, MU_LOCAL_STOP, MU_LOCAL_FIND, MU_LOCAL_SEARCH,
    MU_LOCAL_EVIDENCE, MU_LOCAL_SKILL, MU_LOCAL_DELEGATE, MU_LOCAL_COUNT
} mu_local_operation_t;

/** Report a known built-in name, or the syntax of a namespaced MCP name,
 * without implying registration or authority.
 * @param[in] name Borrowed action name from a public record.
 * @return Operation for presentation or exact journal classification, or
 * MU_LOCAL_UNAVAILABLE. A name never proves an execution outcome.
 */
mu_local_operation_t mu_local_observed(mu_bytes_t name);

/** Task-local access to an already authorized observation, never a path or
 * executable. The descriptor must remain stable through tool close. */
typedef struct {
    void *context; /**< Caller-owned view state for one task. */
    /** Resolve only after Host authorization. Never execute an action or
     * reenter Host. Inputs are borrowed for this call. On MU_OK return the exact
     * historical bytes, at most MU_LOCAL_OUTPUT_CAP, valid until execute returns.
     * Any other result means the reference cannot be served.
     */
    mu_result_t (*read)(void *context, const mu_request_t *request,
                        size_t revision, size_t record, mu_bytes_t *output);
} mu_local_evidence_t;

/** Borrowed application queue for one synchronous batch at a time.
 * All callbacks run on the submitting thread. A scheduler on independent
 * threads owns the children; no callback may enter another Host. */
typedef struct {
    void *owner; /**< Stable, through tool close. */
    int (*validate)(void *, mu_bytes_t); /**< Copy validated arguments only, zero for valid. */
    const char *(*check)(void *); /**< Read-only application precondition, static rejection or NULL. */
    /** Copy request identity, wait for settlement, return an observation
     * with the same ownership and error semantics as tool execute. */
    int (*submit)(void *, const mu_request_t *, const mu_cancel_t *, mu_tool_output_t *);
} mu_delegation_t;

/** Bytes for the compact workspace object. A 255-byte validated directory
 * plus one 255-byte child and separator can expand up to sevenfold in an
 * ASCII-escaped diagnostic. The remaining space covers the fixed fields.
 * The full changed-path inventory stays with the controller. */
#define MU_LOCAL_SAMPLE_CAP 4096u
/** Optional trusted sampler for a native repository lease. Borrow exclusively
 * through close. Never enter Host or run a candidate action from this callback. */
typedef struct {
    void *context; /**< Borrowed guest connection. */
    /** After a structured Bash, write or edit result, before publication, return
     * a compact JSON object for this request (at most MU_LOCAL_SAMPLE_CAP bytes,
     * valid until execute returns). Include request, revision, version (digest
     * or null), before_equals_after (boolean or null) and version_error for
     * unknown versions. Attach as workspace in the original result. An empty
     * span signals a fatal transport failure and cannot undo any effects. */
    mu_bytes_t (*sample)(void *context, size_t request);
} mu_local_sampler_t;

/** Optional workspace operations, all off when zero-initialized. */
typedef struct {
    int write; /**< Permit requesting individual file changes. */
    int exec; /**< Permit requesting individual commands. */
    int search; /**< Consent to discover paths, scan file contents and send matches. */
    const mu_local_evidence_t *evidence; /**< Optional same-task read_evidence source. Zero-init and recompile. */
    mu_changes_t *changes; /**< Borrow through close. Local receipts grant no additional permission. */
    int project_skills; /**< Enable project .agents/skills metadata and on-demand content. */
    const char *skills_dir; /**< Optional user-authorized absolute skill directory. */
    mu_delegation_t *delegate; /**< Optional application-owned parent queue. */
    mu_mcp_t *mcp; /**< Borrow from discovery through tool close. Requires exec permission. */
    mu_jobs_t *jobs; /**< Borrow logs through close. A background-capable owner also enables job controls. Requires exec. */
    mu_receipt_t *receipt; /**< Optional caller-owned task counters, never credentials. */
    const mu_local_sampler_t *sampler; /**< Optional guest workspace observations. Recompile and zero-initialize. */
    const uint64_t *work_deadline_ms; /**< Optional isolated Bash deadline as in mu_env_config_t.
        Borrow through close. The trusted authorizer sets it before each admitted command. */
} mu_local_scope_t;

/** @param[in] name Exact tool name borrowed for this call.
 * @param[in] scope Task consent and available evidence source.
 * @return Required review after read consent: MU_LOCAL_READ for any
 * permitted read, the specific effect to prompt for, or MU_LOCAL_UNAVAILABLE
 * for disabled/unknown tools.
 */
mu_local_operation_t mu_local_request(mu_bytes_t name, mu_local_scope_t scope);

/** @param[in] name Exact tool name borrowed for this call.
 * @return 1 only for a known read operation of this adapter. Used for
 * journal classification after validation and authorization. The exact
 * name is borrowed for the call. This function grants no access.
 */
int mu_local_is_reader(mu_bytes_t name);

/** Project current MCP methods into MU_MCP_TOOLS caller slots. Spans borrow
 * the service until its next explicit start or close. */
size_t mu_mcp_specs(const mu_mcp_t *s, mu_tool_spec_t *out);
/** Reject unknown MCP proposals and invalid arguments without dispatch. */
int mu_mcp_validate(const mu_mcp_t *s, const mu_action_t *action);
/** Execute one approved MCP action; output borrows the MU_LOCAL_OUTPUT_CAP
 * byte buffer or a static diagnostic. Preserve the Host request identity. */
void mu_mcp_call(mu_mcp_t *s, const mu_request_t *request, const mu_cancel_t *cancel,
                 char *buffer, mu_tool_output_t *out);

/** Zero-initialize before configuring one task's ordered, borrowed declarations. */
typedef struct {
    const char *workspace; /**< Existing absolute directory, 1..1023 bytes; no links/dot components or trailing slash. */
    uint64_t process_timeout_ms; /**< With exec, 1..3600000 ms per command, excluding bounded cleanup. */
    const mu_workspace_id_t *expected; /**< Optional identity to require at open, borrowed through close. */
    mu_skills_t *catalog; /**< Required for enabled skill tools. Borrow through successful close. */
    int directory_rules; /**< With read consent, attach new AGENTS.md versions and guard writes and process cwd. */
    const char *root_rules; /**< If enabled, root text already sent or NULL for absent. Borrow through close. */
    mu_stage_t *stage; /**< Borrow the matching stage through close. Never supply publication authority here. */
    mu_env_t *env; /**< Exclusive per-Run borrow. Must match root, stage, flags, deadline and logs.
        With exec supply scope.jobs for these logs. NULL opens a private owner for standalone adapters. */
    mu_local_scope_t private_registered; /**< Selected grants and syntax. Written by mu_local_select only. */
    mu_tool_spec_t private_specs[MU_LOCAL_COUNT + MU_MCP_TOOLS]; /**< Written by mu_local_select only. */
    mu_runtime_t *runtime; /**< Optional exclusive Linux lease. No services or background execution. */
    int check_fd; /**< Exclusive check supervisor as in mu_env_config_t. Zero selects no supervisor. */
    mu_local_evidence_t private_history; /**< Reserved for the coding task's bound session. Leave zero in standalone use. */
    const mu_rule_view_t *rule_view; /**< Optional task-owned retention boundary, borrowed through close. */
} mu_local_selection_t;

/** Select the task's declarations after obtaining workspace read consent.
 * With no optional permissions this exposes only read_file.
 * Opening the adapter rejects a mismatched identity for every permission set.
 * Enabling write or exec registers both types of effects, so disabled
 * proposals can be denied. Search tools are registered only with consent.
 * read_evidence is registered only with a non-NULL evidence descriptor and
 * advertised only on requests with a nonempty summary. Its resolver still
 * validates unsolicited calls. It takes {source_revision,record}, both
 * positive integers. Success reports a lookup
 * only, not a new execution or the original observation's status.
 * Recheck scope in the authorization callback. A process timeout is needed
 * only when granting exec.
 *
 * With exec, the log owner retains the last two truncated foreground
 * executions. Without a borrowed owner this storage is private to the
 * adapter and expires at close. Every read_job page requires its own
 * MU_LOCAL_LOG approval. Only an explicitly background-capable owner
 * enables job controls. No grant authorizes an individual effect.
 * Check actual scope with mu_local_request in the Host callback.
 *
 * A repository lease requires both write and exec or neither. Foreground only, cwd ".",
 * no service, skills, external history or delegates. Only the coding task
 * can bind its own one-shot history. Standalone callers leave evidence NULL.
 * Only this selection
 * extends bash with optional evidence {job,stream,offset,length}. Approval
 * must cover the exact span as well as the program. The result records
 * sampled coverage and preparation, not proof of consumption or verification.
 * For native repository tasks only, an optional boolean test marks a proposed
 * self-check, with no effect on execution or success. A repository_settled
 * result reports the lease and process fact described in mu_execution_t.
 * It cannot certify unchanged files or the task outcome.
 * All native foreground command receipts include verification_scope=command_only.
 * Native repository Bash inherits PYTHONPYCACHEPREFIX=/scratch/pycache
 * from /usr/bin/env inside the lease. Programs can override or ignore it.
 *
 * With scope.write, a write_file with overwrite=true requires both Host
 * guard calls. The first checks for drift from any prior basis
 * of this path, if any, and pins the parent identity, target identity and
 * bytes (or absence). The second checks the same request and target after
 * approval. Failure denies dispatch. Execute compares again on its actual
 * replacement path. Neither check reserves the path against later writers.
 * An adapter wrapper must delegate guard with the correct private state.
 *
 * An initial review constrains later overwrites even if it did not lead
 * to execution. It never counts as a model observation. A direct read
 * records file metadata and the actual bytes returned. Inspected absence
 * requires continued absence. An applied write_file supplies its full
 * image. An exact edit carries forward a direct or known replacement basis
 * only if its actual preimage matched it. An earlier action in the same
 * model batch cannot supply a fresh basis for overwrite.
 *
 * After drift or an edit without a matching basis, replacing an existing
 * file requires direct reads covering the entire new version. Adjacent and
 * consistently overlapping ranges of one version join in either order.
 * Gaps restart coverage. A partial read cannot relax a known full image.
 * Retrieval of old observations does not refresh a file. Older versions
 * beyond MU_LOCAL_VERSION_CAP are retired in observation order. After that
 * an untracked overwrite also requires a complete read. One candidate
 * version, at most one file plus metadata, can be staged separately. All
 * review data is local to this owner and released by close. No new tool
 * fields or permission to send the inspected bytes are implied.
 *
 * find_paths takes {directory,pattern}. Directory is "." or a non-hidden
 * workspace-relative directory. Both discovery tools accept leading "./"
 * components within the 1023-byte directory limit and omit them from results.
 * A basename pattern uses * for any substring.
 * A leading double-star followed by slash enables recursion. Results are byte-sorted per directory,
 * depth first, with path and type. search_text takes {directory,query,file_pattern}.
 * It recursively searches for a case-sensitive single-line literal (1..256 UTF-8
 * bytes) in files matching the basename pattern (1..256 bytes, no slash, *
 * matches all). Only matching files consume the content budget. Directory and
 * entry limits always apply. Both recursive tools stop at directories
 * named node_modules. find_paths can match the directory itself. The
 * node_modules_pruned count reports these boundaries. Set directory to the
 * desired dependency subtree to search it.
 * Completeness refers to this scope only.
 * Matches include a one-based line, short snippet, absolute match_offset
 * and a UTF-8 safe offset/length range for read_file. Nearby hits can share
 * a range spanning multiple lines. Search checks at most
 * 512 KiB per file and 8 MiB per call. Dot entries, links and special files are
 * excluded. Check complete before claiming absence. Scan and result limits,
 * inaccessible paths and changes are reported separately. A close failure
 * discards matches and returns an error JSON object with cleanup_error set
 * to file_close or directory_close. Other scan errors are plain diagnostics.
 * See docs/tools.md.
 *
 * @par Direct file reads
 * Adapter calls are serialized per instance. Opening borrows the matching
 * environment or creates a private one. Validation never runs an operation.
 * read_file arguments are exactly path (relative UTF-8 string), offset (0..INT64_MAX),
 * and length (1..24576 bytes). Numeric arguments must be unsigned JSON integer
 * literals, not signed, fractional or exponent forms; no floating conversion
 * can silently round an offset. Workspace and relative paths are at most 1023
 * bytes. Reject dot components, symlinks, hardlinks, nonregular files, NUL/binary
 * or invalid UTF-8. The result reports path, offset, bytes, more and content.
 * With a native receipt, range_sha256 covers exactly the returned bytes,
 * excluding any lookahead and separately attached guidance.
 * Length is a ceiling. The page can be shorter to fit quoted content in a
 * model message or leave room for directory guidance. A split final code
 * point is left for the next read.
 * With directory rules, changes are included at any offset. When unchanged
 * guidance left the active input, read the affected target at offset zero
 * to refresh it. A partial request for the guidance file itself or a later
 * page does not refresh unchanged guidance.
 * Only when more is true it also reports next_offset, the first unread byte
 * (offset + bytes). One lookahead byte may be read to check the boundary
 * and more. Only the returned text is validated in full. Another read
 * requires independent authorization.
 * An executed read failure returns ERROR and a JSON object. Inspect code,
 * not the diagnostic text in error. Only read_offset includes size_bytes
 * (observed file size, after opening for read). read_nul identifies a NUL
 * in the inspected prefix. read_utf8 also covers starting inside a code
 * point or a nonempty range too short to return even the first code point.
 * read_directory identifies an inspected directory at the requested leaf.
 * It never enumerates entries. read_open does not establish absence.
 * Other codes are read_changed, read_cancelled, read_io,
 * read_close, read_resource and read_arguments. cleanup_error is none,
 * file_close or directory_close, independent of the primary error.
 * No bytes of the range are returned on failure. Host validation and
 * authorization failures do not execute this tool. Old records may contain
 * plain text or a close diagnostic without code.
 * Directory descriptors anchor traversal. Linux uses O_PATH and /proc/self/fd.
 * macOS inspects without following links, opens only regular files by volume
 * and file ID via /.vol and rechecks the binding. Unsupported volumes fail
 * without reopening the mutable name or reading a FIFO/device.
 * This is not a sandbox against the
 * same UID, privileged writers, directory relocation or malicious filesystems.
 * Cancellation is cooperative between syscalls, not preemption of blocked FS I/O.
 *
 * @par File changes
 * write_file accepts exactly {path,content,overwrite}; false requires absence,
 * true permits creation or replacement. apply_edits takes {path,edits}
 * with 1..8 {old_text,new_text} pairs. Each nonempty old_text must match
 * exactly once in the same original, counting overlapping occurrences.
 * Empty old strings and overlapping edit ranges are rejected. A matching
 * conflict reports the one-based edit_index and blocks the whole change.
 * An absent target in an opened parent reports target_missing without
 * edit_index. Only a clean pre-publication failure of these two kinds can
 * supply edit evidence to the owner for the matching request.
 * One approval and receipt cover a single replacement of this file.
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
 * Creation uses Linux renameat2(RENAME_NOREPLACE) or macOS
 * renameatx_np(RENAME_EXCL). Unsupported filesystems fail,
 * without a weaker fallback. Existing-target identity/timestamps are rechecked
 * before rename. Callers must serialize uncooperative writers: this is NOT an
 * atomic compare-and-swap and does not protect the final check/rename interval.
 * Mutation JSON reports applied, durability_confirmed, cleanup_pending, the primary
 * error, a separate cleanup_error, and change (path, byte counts, before/after
 * previews, preview_truncated). applied describes target replacement, not all
 * filesystem effects: true confirms replacement, false means no replacement by
 * this action, and null means EIO/interruption left the replacement outcome
 * uncertain. Never automatically retry an uncertain mutation. Error strings are
 * "none" on success. change describes prepared content, not proof of commit.
 * Native receipts include before_sha256 and after_sha256 in change, covering
 * each complete image. A null before_sha256 represents an absent preimage.
 * Only applied=true establishes a replacement. A digest is not a check result.
 * When a selected collection explicitly binds a public comparison through
 * mu_changes_select_feedback, a matching write or edit may also return
 * check_snapshot. Its after_request identifies this action. Its verdict is
 * pass or fail for a complete comparison, unknown for uncertain evidence,
 * unchecked for an applied change without a check. Never carry a verdict
 * forward to later edits. A successful no-op may recheck existing bytes.
 * Each preview carries at most 2048 UTF-8-complete bytes. If either file
 * exceeds that limit, both start near the first difference and may omit a
 * common tail. preview_offset is the shared byte offset (zero if absent).
 * A truncated preview cannot establish the full difference.
 * Failure/cancellation after replacement never claims unchanged or rolls back.
 * A failed temporary-file cleanup is retained for close; further mutations fail.
 *
 * @par Foreground commands and logs
 * Outside a Linux repository lease, bash accepts exactly {command,cwd}.
 * A nonempty script is passed as one
 * argument to /bin/bash --noprofile --norc -o pipefail -c -- SCRIPT.
 * cwd is "." or a relative workspace directory of at most 1023 bytes.
 * With check_fd, only the trusted supervisor may execute the approved command.
 * A checked=true result reports its cleanup confirmation, even on nonzero
 * exit. An absent confirmation does not settle possible effects. The local
 * launcher supplies only PATH=/usr/bin:/bin, LANG=C and LC_ALL=C. Linux uses close_range(2) before exec (Linux 5.9+ and
 * syscall permission required). macOS uses posix_spawn with a descriptor
 * allowlist. Unsupported launch mechanisms fail before running the program. This
 * prevents default environment/descriptor inheritance, NOT same-UID access to
 * other files, processes, credentials or the network; ordinary execution is NOT sandboxed.
 * A candidate selection instead requires a private flat root, restricts native
 * mutations to its output, and launches every script under the Darwin profile
 * with CPU, file size and descriptor limits. No fork, network or general
 * filesystem access. This does not enforce a memory quota. No fallback.
 *
 * Only when either stream is truncated, log_job identifies this execution
 * and its 65536-byte tail per stream. Retention is in execution order,
 * independent of reads and short commands. Forget, eviction or owner close
 * expires the handle. Retrieval never runs the command.
 * read_job takes {job,stream,offset,limit}. Choose stdout or stderr (only
 * stdout for a PTY), 1..4096 bytes. Offset is an unsigned byte position or
 * {from,find} to seek the first exact match at or after from in the retained
 * sample. The nonempty literal must fit limit and 256 UTF-8 bytes, no NUL.
 * Positions count raw bytes. A miss returns matched=false and an empty page
 * at end. Never infer absence outside the retained and captured range.
 * See mu_job_page_decode in jobs.h for historical page validation.
 * Process JSON reports started (a child was created, NOT proof of exec), launch_errno
 * when reported by the launcher, exit_code (direct child, null if unavailable), signal, timed_out,
 * cancelled, output_incomplete, stdout_truncated, stderr_truncated, stdout, stderr,
 * error and encoding="escaped-bytes". Before launch, cwd_unavailable reports a
 * missing, invalid or inaccessible directory during lookup. Setup failures
 * such as pipe exhaustion remain process_setup. No other directory is tried.
 * An error ending in "_close" records a
 * descriptor cleanup failure even alongside a launch_errno or a full stream
 * read. Printable ASCII and LF/CR/TAB are preserved,
 * backslashes doubled, other bytes rendered as \\xHH. Both streams are drained
 * concurrently after their capture limits. stdout and stderr retain the first
 * MU_PROCESS_CAPTURE_CAP bytes each. On a normal nonzero exit after complete
 * drainage, each truncated stream also has stdout_tail or stderr_tail with
 * separately escaped text (up to MU_PROCESS_FAILURE_TAIL_CAP original bytes)
 * and omitted_bytes between prefix and suffix, possibly zero. The prefix
 * truncation flag stays true even for a zero gap. Native repository tasks
 * also return this tail on confirmed, settled signals and timeouts. No tail
 * on cancellation or incomplete capture. Nonzero exits/signals/start failures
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
 * instance for explicit cleanup, never further execution. File access requires
 * procfs on Linux or volume-relative file ID lookup via /.vol on macOS.
 * @param[in,out] selection Non-NULL. Keep unchanged at a stable address through close.
 * @param[in] scope Frozen choices for one task.
 * @return Descriptor borrowing selection. No allocation or I/O.
 */
mu_tool_adapter_t mu_local_select(mu_local_selection_t *selection, mu_local_scope_t scope);
#endif
