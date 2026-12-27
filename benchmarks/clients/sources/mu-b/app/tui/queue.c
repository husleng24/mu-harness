#include "queue.h"
#include <string.h>
#include <wctype.h>

size_t mu_tui_plain_task(const char *text)
{
    mu_tui_editor_t validated;
    size_t i = 0;
    if (!mu_tui_editor_set(&validated, text)) return 0;
    while (i < validated.length && iswspace((wint_t)validated.text[i])) ++i;
    if (i == validated.length || validated.text[i] == L'/' || validated.text[i] == L'!') return 0;
    return validated.bytes;
}
const char *mu_tui_queue_add(mu_tui_queue_t *q, const char *text)
{
    size_t size;
    if (q->count != 0 && !q->armed) return "Follow-up queue paused; /queue take or /queue clear first. Input retained";
    if (q->count == MU_TUI_QUEUE_COUNT) return "Follow-up queue full; input retained";
    size = mu_tui_plain_task(text);
    if (!size) return "Queue accepts nonempty tasks, not slash/Shell commands; input retained";
    memcpy(q->entries[(q->first + q->count) % MU_TUI_QUEUE_COUNT], text, size + 1);
    ++q->count; q->armed = 1; return NULL;
}
size_t mu_tui_queue_count(const mu_tui_queue_t *q) { return q->count; }
int mu_tui_queue_armed(const mu_tui_queue_t *q) { return q->count != 0 && q->armed; }
const char *mu_tui_queue_get(const mu_tui_queue_t *q, size_t index)
{
    return index < q->count ? q->entries[(q->first + index) % MU_TUI_QUEUE_COUNT] : NULL;
}
int mu_tui_queue_take(mu_tui_queue_t *q, mu_tui_editor_t *e)
{
    if (q->count == 0 || !mu_tui_editor_set(e, q->entries[q->first])) return 0;
    memset(q->entries[q->first], 0, sizeof(q->entries[q->first]));
    q->first = (q->first + 1) % MU_TUI_QUEUE_COUNT;
    if (--q->count == 0) q->armed = 0;
    return 1;
}
void mu_tui_queue_pause(mu_tui_queue_t *q) { q->armed = 0; }
void mu_tui_queue_clear(mu_tui_queue_t *q) { memset(q, 0, sizeof(*q)); }
