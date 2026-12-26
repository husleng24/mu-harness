#ifndef MU_MCP_H
#define MU_MCP_H
#include "mu_adapter.h"
#include "mu_workspace_id.h"
#include "shared/local_limits.h"
#include "shared/receipt.h"

#define MU_MCP_TOOLS 8u /**< Maximum advertised tools from a single service. */
typedef struct mu_mcp mu_mcp_t; /**< Local service, never launched implicitly. */

/** @file mcp.h
 * @brief One explicit local stdio service per task. Serialized ownership,
 * no credential inheritance, no implicit start and no automatic retries.
 */
#define MU_MCP_CONFIGURATION 16384u /**< Maximum argv configuration JSON bytes. */
#define MU_MCP_VERSION "2026-07-28"
/** Validate and copy the exact {name,argv,cwd} configuration without
 * launching the program. timeout_ms bounds the service lifetime and caps
 * each RPC (also subject to 10 seconds). A NULL owner sets *error. */
mu_mcp_t *mu_mcp_open(const char *workspace, const mu_workspace_id_t *id, const char *configuration,
                       uint64_t timeout_ms, const char **error);
/** Borrow the configured command (JSON) until successful close. */
const char *mu_mcp_command(const mu_mcp_t *s);
/** Render service, program, arguments and discovery diagnostics locally.
 * Omit command when displaying diagnostics only. Ignore buffer on failure. */
const char *mu_mcp_show(const mu_mcp_t *s, int command, char *buffer, size_t capacity);
/** Start after explicit confirmation only, outside any active Run.
 * Freezes a new tool list. Failures disable the list, never retry.
 * Static diagnostic or NULL. Cancellation and errors may have effects. */
const char *mu_mcp_start(mu_mcp_t *s, const mu_cancel_t *cancel);
/** Stop a running service and reap its group. Preserves frozen declarations.
 * Returns zero on success. Retain the owner on failure. NULL allowed. */
int mu_mcp_stop(mu_mcp_t *s);
/** Stop, then free. Same failure ownership as stop. */
int mu_mcp_close(mu_mcp_t *s);
/** Sample process status for the receipt, without arguments or responses.
 * Returns zero on success. Call before collecting job metadata. */
int mu_mcp_record(mu_mcp_t *s, mu_receipt_t *r);
/** Copy at most MU_MCP_TOOLS immutable specs. Borrows until the next
 * explicit start or close, neither permitted inside a Run. */
size_t mu_mcp_specs(const mu_mcp_t *s, mu_tool_spec_t *out);
/** Check a frozen local name. No dispatch or permission. */
int mu_mcp_has(const mu_mcp_t *s, mu_bytes_t name);
/** Nonzero if arguments fail the complete frozen schema. No I/O. */
int mu_mcp_validate(const mu_mcp_t *s, const mu_action_t *action);
/** Poll for invalidation before review and dispatch. Diagnostics are static. */
const char *mu_mcp_guard(mu_mcp_t *s);
/** Execute one confirmed operation. Results borrow buffer of
 * MU_LOCAL_OUTPUT_CAP bytes or static error text. A tool error, protocol
 * mismatch or timeout is an observation, never an implicit retry. */
void mu_mcp_call(mu_mcp_t *s, const mu_request_t *request, const mu_cancel_t *cancel,
                 char *buffer, mu_tool_output_t *out);
#endif
