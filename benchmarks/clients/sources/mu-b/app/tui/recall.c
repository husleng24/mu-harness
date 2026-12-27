#include "recall.h"
#include <string.h>

int mu_tui_recall_browsing(const mu_tui_recall_t *r) { return r->position != 0; }
void mu_tui_recall_end(mu_tui_recall_t *r)
{
    r->position = 0; r->draft = (mu_tui_editor_t){0};
}
int mu_tui_recall_record(mu_tui_recall_t *r, const mu_tui_editor_t *e)
{
    char text[MU_CONTEXT_TASK_CAP + 1u];
    if (e->length == 0 || !mu_tui_editor_utf8(e, text)) return 0;
    memcpy(r->entries[r->next], text, e->bytes + 1);
    r->next = (r->next + 1) % MU_TUI_RECALL_COUNT;
    if (r->count < MU_TUI_RECALL_COUNT) ++r->count;
    mu_tui_recall_end(r); return 1;
}
int mu_tui_recall_move(mu_tui_recall_t *r, mu_tui_editor_t *e, int older)
{
    size_t position;
    if ((older && r->position == r->count) || (!older && r->position == 0)) return 0;
    position = older ? r->position + 1 : r->position - 1;
    if (r->position == 0) r->draft = *e;
    if (position == 0) *e = r->draft;
    else if (!mu_tui_editor_set(e, r->entries[(r->next + MU_TUI_RECALL_COUNT - position) % MU_TUI_RECALL_COUNT])) return 0;
    r->position = position; return 1;
}
