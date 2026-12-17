#ifndef MU_RUN_H
#define MU_RUN_H
#include <signal.h>
/** @file run.h
 * @brief Linux CLI assembly; mu_session_run coordinates the common Host.
 */
#ifdef MU_WITH_STORE
/** Inspect a CLI task locally with explicit workspace read consent. No
 * provider configuration is needed. Returns 0, 1 for failure or 2 for usage. */
int mu_report_command(int argc, char **argv);
#define MU_RUN_STORE_OPTIONS "         [--store /private/directory [--handoff LATEST_RUN] [--save-snapshots] | --recall DIR KEY VERSION]\n"
#else
#define MU_RUN_STORE_OPTIONS ""
#endif
#define MU_RUN_OPTIONS \
    "         [--allow-search] [--allow-write] [--allow-exec [--jobs] [--mcp JSON]] [--command-timeout-ms N (default 120000)]\n" \
    "         --requests N [--steps N] [--max-tokens N (not Codex)] [--activity]\n" \
    "         [--agents [--parallel 2] [--worktrees DIR [--include PATH]]] [--plan] [--skills] [--skills-dir /personal/directory] [--skill [project:|user:]NAME]\n" \
    "         [--diff] [--track PATH] [--check ACTUAL REFERENCE]\n" \
    "         [--memory keep|window|summary|adaptive|decision] [--memory-trigger-groups N] [--memory-keep-groups N]\n" \
    MU_RUN_STORE_OPTIONS \
    "         [--reasoning-effort LEVEL] -- TASK\n"

/** Inspect a saved worktree batch. A selected transfer/removal requires
 * a fresh terminal confirmation. No model or task journal is opened.
 * Returns 0, 1 on error/denial, 2 for usage or 130 on cancellation. */
int mu_tree_command(int argc, char **argv, const volatile sig_atomic_t *cancel);

/** Run one explicitly configured task; read-only unless write/exec prompts are enabled.
 * @param[in] argc Number of arguments after the run subcommand.
 * @param[in] argv Readable vector, borrowed until return; referenced strings must
 * remain valid until process exit because incomplete cleanup may retain configuration.
 * @param[in] cancel Caller flag, valid until return; handlers only set it.
 * @return 0 for protocol completion, 130 for cancellation, 2 for usage error,
 * otherwise 1. Completion is not proof that the user's goal was met.
 * Caller initializes curl and signal policy first. Codex credentials come from
 * mu's private store; other services use their explicit MU_<SERVICE>_API_KEY
 * environment, plus optional MU_ANTHROPIC_WORKSPACE_ID for Anthropic.
 * --requests is required and limits main and auxiliary dispatches together.
 * Default memory is decision with two raw groups and task-local read_evidence.
 * Use --memory keep for the full history without the lookup tool.
 * Memory is volatile unless a store is explicitly selected; --recall is read-only.
 * --activity reports operation facts on stderr after the Host returns. A
 * reporting failure is visible even if the journal itself closed successfully.
 * --allow-search adds workspace path discovery and text search to --allow-read.
 * --allow-write/--allow-exec enable per-action foreground terminal confirmation,
 * not blanket authorization. Noninteractive actions are denied. Confirmation I/O
 * failure stops the run and returns 1. Process deadlines are caller options, not
 * model arguments; file and process execution are not a sandbox.
 * No automatic refresh/retry or provider/model substitution occurs. This is a
 * one-shot CLI entry, not a resumable session; failed adapter cleanup retains
 * its configuration until process exit. Retained tool owners get one final close
 * attempt without resuming actions. --allow-read includes reading/sending only
 * workspace-root AGENTS.md once at startup (up to 16384 NUL-free UTF-8 bytes).
 * Missing is normal; other file/encoding/cleanup failures stop before inference.
 * app/context.h frames task and rules as USER input, never trusted policy or
 * execution authority. No parent/nested discovery, include expansion or reload.
 * Startup provenance logs contain presence/source/size, not rule contents.
 */
int mu_run_command(int argc, char **argv, const volatile sig_atomic_t *cancel);
#endif
