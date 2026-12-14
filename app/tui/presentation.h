#ifndef MU_TUI_PRESENTATION_H
#define MU_TUI_PRESENTATION_H
#include "mu_adapter.h"
#include <wchar.h>
/** @file presentation.h
 * @brief Read-only tool record projection; never execution or authorization.
 */
/** Display policy only; neither stored facts nor permission grants change. */
typedef enum {
    MU_TUI_TOOLS_COMPACT, /**< Text previews: at most 480 scalars and six logical lines. */
    MU_TUI_TOOLS_FULL, /**< Complete text fields; tool-side capture limits still apply. */
    MU_TUI_TOOLS_RAW /**< Complete original arguments/output, safely escaped. */
} mu_tui_tool_view_t;
/** The source determines whether a diff or a pointer to separate review is appropriate. */
typedef enum {
    MU_TUI_COMMITTED, /**< Full view compares stored previews of an applied change. */
    MU_TUI_REVIEWING, /**< Proposal with complete arguments already in the separate review block. */
    MU_TUI_DIAGNOSTIC /**< Uncommitted result, keep its fields separate. */
} mu_tui_tool_source_t;
/** Append an ACTION or OBSERVATION record. Compact names recognized actions
 * and summarizes normal outcomes. Full and raw include record identifiers.
 * Output capacity/used are wchar_t elements including space for NUL, as for
 * mu_tui_text(). Inputs must be valid, separate, and remain immutable during the
 * call. Payloads must fit MU_TASK_BYTES. Unknown/non-JSON observations remain
 * available as complete raw text, including when parsing cannot allocate.
 * Summaries explicitly flag folded text and preserve ranges, status, errors,
 * truncation and cleanup facts. Unexpected metadata remains visible. No tool
 * status is inferred from a payload. Full expands the stored text fields.
 * Escaped-bytes strings are not decoded a second time. Allocation is bounded by
 * payload size; no state, I/O or borrows survive the call. Zero means failure;
 * the partial destination must not be displayed. Success is NUL-terminated.
 * A preview diff is local to one observation and may be incomplete. Never
 * use this projection as authorization evidence. */
int mu_tui_tool_present(wchar_t *out, size_t capacity, size_t *used,
    const mu_record_t *record, mu_tui_tool_view_t mode, mu_tui_tool_source_t source);
/** Append a user process report without model roles, IDs or folding.
 * Use raw mode for original JSON. Same buffer and failure contract as above. */
int mu_tui_shell_present(wchar_t *out, size_t capacity, size_t *used,
    mu_bytes_t report, mu_tui_tool_view_t mode);
#endif
