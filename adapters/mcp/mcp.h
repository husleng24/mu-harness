#ifndef MU_MCP_H
#define MU_MCP_H
#include "mu_bytes.h"
#include "mu_cancel.h"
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
#define MU_MCP_VERSION "2026-07-28" /**< Supported stdio protocol revision. */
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
/** Frozen local RPC name, description and validated input schema. */
typedef struct {
    mu_bytes_t name; /**< Local service-qualified name for lookup and invocation. */
    mu_bytes_t description; /**< Untrusted descriptive text. */
    mu_bytes_t schema; /**< Complete JSON input schema. */
} mu_mcp_method_t;
/** Copy into an array of MU_MCP_TOOLS entries. Return the count; spans
 * borrow the service through its next explicit start or close. */
size_t mu_mcp_methods(const mu_mcp_t *s, mu_mcp_method_t *out);
/** Check a frozen local name. No dispatch or permission. */
int mu_mcp_has(const mu_mcp_t *s, mu_bytes_t name);
/** Nonzero only for a known name and arguments satisfying its complete
 * frozen schema. No I/O, retained borrows or authorization. */
int mu_mcp_accepts(const mu_mcp_t *s, mu_bytes_t name, mu_bytes_t arguments);
/** Poll for invalidation before review and dispatch. Diagnostics are static. */
const char *mu_mcp_guard(mu_mcp_t *s);
/** Response without private protocol metadata or caller request IDs. */
typedef struct {
    mu_bytes_t body; /**< Filtered protocol JSON, or a diagnostic on local/RPC failure. */
    int is_error; /**< Server returned a valid tool result marked isError. */
    int failed; /**< No validated tool result; effects may be unknown. */
} mu_mcp_result_t;
/** Invoke one separately approved method. Name, JSON arguments and cancellation
 * are borrowed for the synchronous call. Supply a disjoint writable buffer of
 * at least MU_LOCAL_OUTPUT_CAP bytes; smaller buffers reject before sending.
 * Result borrows buffer or static text, not NUL-terminated. No implicit retry. */
mu_mcp_result_t mu_mcp_invoke(mu_mcp_t *s, mu_bytes_t name, mu_bytes_t arguments,
    const mu_cancel_t *cancel, char *buffer, size_t capacity);
#endif
