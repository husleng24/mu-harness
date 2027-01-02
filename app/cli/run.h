#ifndef MU_RUN_H
#define MU_RUN_H
#include <signal.h>
/** @file run.h
 * @brief Linux CLI assembly; mu_session_run coordinates the common Host.
 */
#ifdef MU_WITH_STORE
/** Inspect a CLI task locally with explicit workspace read consent. No
 * provider configuration is needed.
 * @param[in] argc Number of arguments following the report subcommand.
 * @param[in] argv Borrowed store path, workspace, read consent and optional path.
 * @return Zero on display, 1 for failure or 2 for usage.
 */
int mu_report_command(int argc, char **argv);
#ifdef __linux__
#define MU_RUN_CHECK_OPTION " [--check-fd N]"
#else
#define MU_RUN_CHECK_OPTION ""
#endif
/** Store and handoff options compiled into this CLI. */
#define MU_RUN_STORE_OPTIONS "         [--store /private/directory [--handoff LATEST_RUN] [--save-snapshots]" MU_RUN_CHECK_OPTION " | --recall DIR KEY VERSION]\n"
#else
/** No storage options in this build. */
#define MU_RUN_STORE_OPTIONS ""
#endif
/** Usage lines shared by global help and run argument diagnostics. */
#define MU_RUN_OPTIONS \
    "         [--allow-search] [--allow-write] [--allow-exec [--jobs] [--mcp JSON]] [--command-timeout-ms N (default 120000)]\n" \
    "         --requests N [--steps N] [--max-tokens N (not Codex)] [--activity]\n" \
    "         [--agents [--parallel 2] [--worktrees DIR [--include PATH]]] [--plan] [--skills] [--skills-dir /personal/directory] [--skill [project:|user:]NAME]\n" \
    "         [--diff] [--track PATH] [--check ACTUAL REFERENCE [--check-feedback]]\n" \
    "         [--isolated-output NAME [--deliver-new /separate/directory LOCAL_REFERENCE]]\n" \
    "         [--memory keep|window|summary|adaptive|decision|checkpoint|capacity|native] [--memory-trigger-groups N] [--memory-keep-groups N]\n" \
    MU_RUN_STORE_OPTIONS \
    "         [--reasoning-effort LEVEL] -- TASK\n"

/** Shared constraints for one-shot verification and memory options. */
#define MU_RUN_HELP \
    "--allow-write enables write_file and apply_edits. --allow-exec enables Bash with pipefail and the last two truncated logs (64 KiB per stream). Review each change, script and read_job page separately.\n" \
    "--check-feedback requires --allow-write. Share only snapshot verdicts after approved edits of ACTUAL.\n" \
    "--isolated-output requires macOS, --allow-exec and a private flat 0700 stage. Blocks fork and network; no memory cap.\n" \
    "--deliver-new also needs --allow-write, a local exact match and fresh confirmation. Never overwrites.\n" \
    "Default memory is decision with 2 recent groups and read_evidence. Set --memory-keep-groups N (N >= 1) without a trigger.\n" \
    "Capacity (Chat only) uses the same keep count and checkpoints on local request overflow.\n" \
    "Native (DeepSeek Flash only) measures the window and preserves complete groups. Storage requires --store.\n" \
    "Use --memory keep for full history. Window and summary require trigger > keep >= 0.\n" \
    "Checkpoint and adaptive require trigger > keep >= 1. Checkpoint appends turns between historical snapshots.\n" \
    "Adaptive requests a same-model summary only when the full progress text exceeds 8192 bytes.\n"

/** Inspect a saved worktree batch. A selected transfer/removal requires
 * a fresh terminal confirmation. No model or task journal is opened.
 * @param[in] argc Number of arguments following the tree subcommand.
 * @param[in] argv Directory, workspace, access flags and optional operation.
 * @param[in] cancel Sticky signal flag borrowed through cleanup.
 * @return Zero on success, 1 on error or denial, 2 for usage or 130 on cancellation.
 */
int mu_tree_command(int argc, char **argv, const volatile sig_atomic_t *cancel);

/** Run one explicitly configured task; read-only unless write/exec prompts are enabled.
 * @param[in] argc Number of arguments after the run subcommand.
 * @param[in] argv Readable vector, borrowed until return; referenced strings must
 * remain valid until process exit because incomplete cleanup may retain configuration.
 * @param[in] cancel Caller flag, valid until return; handlers only set it.
 * @return 0 for protocol completion with requested reports and checks successful,
 * 130 for cancellation, 2 for usage error,
 * otherwise 1. Completion is not proof that the user's goal was met.
 * Caller initializes curl and signal policy first. Codex credentials come from
 * mu's private store; other services use their explicit MU_<SERVICE>_API_KEY
 * environment, plus optional MU_ANTHROPIC_WORKSPACE_ID for Anthropic.
 * --requests is required and limits main, summary and child dispatches together.
 * Default memory is decision with two raw groups and task-local read_evidence.
 * Use --memory keep for the full history without the lookup tool.
 * Memory is volatile unless a store is explicitly selected; --recall is read-only.
 * --check performs a local final comparison. With --check-feedback and
 * --allow-write the model may also receive the snapshot verdict after an
 * approved file mutation of ACTUAL. Do not use private answers.
 * --activity reports operation facts on stderr after the Host returns. A
 * reporting failure is visible even if the journal itself closed successfully.
 * --allow-search adds workspace path discovery and text search to --allow-read.
 * --allow-write/--allow-exec enable per-action foreground terminal confirmation,
 * not blanket authorization. Noninteractive actions are denied. Confirmation I/O
 * failure stops the run and returns 1. Process deadlines are caller options, not
 * model arguments; ordinary file and process execution are not a sandbox.
 * --isolated-output selects the restricted one-shot candidate.h boundary,
 * never unrestricted fallback. --deliver-new opts into reading a local oracle
 * and publishing one reviewed new file. Requires a passing final comparison;
 * an interrupted or failed publication may still have had effects.
 * No automatic refresh/retry or provider/model substitution occurs. This is a
 * one-shot CLI entry, not a resumable session; failed adapter cleanup retains
 * its configuration until process exit. Retained tool owners get one final close
 * attempt without resuming actions. --allow-read covers the initial root
 * AGENTS.md (up to 16384 NUL-free UTF-8 bytes) and directory rules returned
 * by read_file. Missing root rules are normal. Other startup rule errors
 * stop before inference. Rules grant no authority. Their contents may be
 * sent to the model and saved with explicitly enabled history.
 */
int mu_run_command(int argc, char **argv, const volatile sig_atomic_t *cancel);
#endif
