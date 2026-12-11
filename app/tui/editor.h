#ifndef MU_TUI_EDITOR_H
#define MU_TUI_EDITOR_H
#include "context.h"
#include <wchar.h>
/** @file editor.h
 * @brief Bounded UTF-8/scalar editor; all calls use one initialized UTF-8 locale.
 */
/** Initialize to zero. Only cursor may be moved directly, within [0,length];
 * clear by zeroing the whole object. Other mutations go through this module. */
typedef struct {
    wchar_t text[MU_CONTEXT_TASK_CAP + 1u]; /**< NUL-terminated valid scalar sequence. */
    size_t length; /**< Number of scalars, excluding NUL. */
    size_t cursor; /**< Insertion position in scalars, not terminal columns. */
    size_t bytes; /**< Encoded UTF-8 bytes, excluding NUL. */
} mu_tui_editor_t;
/** Insert all scalars or leave the editor unchanged. Reject controls except LF/tab,
 * invalid Unicode and byte/scalar capacity excess. Input must not overlap e;
 * nonempty arrays must be valid. No grapheme-cluster guarantee. */
int mu_tui_editor_insert(mu_tui_editor_t *e, const wchar_t *text, size_t count);
/** Delete a scalar before (back!=0) or at the cursor; no-op at the boundary. */
void mu_tui_editor_delete(mu_tui_editor_t *e, int back);
/** Set from a complete UTF-8 string, or leave unchanged on error. */
int mu_tui_editor_set(mu_tui_editor_t *e, const char *text);
/** Encode into at least MU_CONTEXT_TASK_CAP+1 bytes; returns nonzero on success. */
int mu_tui_editor_utf8(const mu_tui_editor_t *e, char *out);
/** Append a safe display projection: escape invalid/control/zero-width bytes or
 * scalars, preserving printable Unicode and LF. Capacity/used are in wchar_t
 * elements, including room for NUL; out may be NULL only at zero capacity.
 * Input must be valid and separate; an empty span may have NULL data. False
 * means capacity exhaustion; a partial destination must not then be displayed
 * as complete. Nonzero success always leaves a NUL-terminated projection. */
int mu_tui_text(wchar_t *out, size_t capacity, size_t *used, mu_bytes_t bytes);
#endif
