#define _XOPEN_SOURCE 700
#include "editor.h"
#include <limits.h>
#include <stdint.h>
#include <string.h>
#include <wctype.h>
#ifdef __APPLE__
#include <CoreFoundation/CFCharacterSet.h>
#endif

/* Width zero alone also admits bidi controls and format characters. Only
 * accept zero-width marks recognized by the locale, excluding joiners,
 * invisible marks and presentation selectors that can change cell width. */
static int mark(wchar_t ch)
{
    if (ch < 0x0300 || wcwidth(ch) != 0 || ch == 0x034f || ch == 0x20e3 ||
        (ch >= 0x17b4 && ch <= 0x17b5) || (ch >= 0x180b && ch <= 0x180f) ||
        (ch >= 0xfe00 && ch <= 0xfe0f) || (ch >= 0xe0100 && ch <= 0xe01ef)) return 0;
#ifdef __APPLE__
    /* Darwin's UTF-8 locale does not define the combining character class. */
    return CFCharacterSetIsLongCharacterMember(CFCharacterSetGetPredefined(kCFCharacterSetNonBase),
                                               (UTF32Char)ch);
#else
    wctype_t combining = wctype("combining");
    return combining && iswctype((wint_t)ch, combining);
#endif
}
static int supported(wchar_t ch, wchar_t previous)
{
    if (ch == L'\n' || ch == L'\t') return 1;
    if ((uint32_t)ch > 0x10ffffu || (ch >= 0xd800 && ch <= 0xdfff) || !iswprint((wint_t)ch)) return 0;
    return wcwidth(ch) > 0 || (!iswspace((wint_t)previous) && mark(ch));
}
static size_t scalar_bytes(wchar_t ch)
{
    char encoded[MB_LEN_MAX];
    mbstate_t state = {0};
    return wcrtomb(encoded, ch, &state);
}
int mu_tui_editor_insert(mu_tui_editor_t *e, const wchar_t *text, size_t count)
{
    size_t i, bytes = 0;
    wchar_t previous = e->cursor ? e->text[e->cursor - 1] : L'\n';
    if (count == 0) return 1;
    if (count > MU_CONTEXT_TASK_CAP - e->length) return 0;
    for (i = 0; i < count; ++i) {
        size_t n;
        if (!supported(text[i], previous)) return 0;
        n = scalar_bytes(text[i]);
        if (n == (size_t)-1 || n > MU_CONTEXT_TASK_CAP - bytes) return 0;
        previous = text[i];
        bytes += n;
    }
    if (bytes > MU_CONTEXT_TASK_CAP - e->bytes) return 0;
    memmove(e->text + e->cursor + count, e->text + e->cursor, (e->length - e->cursor + 1) * sizeof(wchar_t));
    memcpy(e->text + e->cursor, text, count * sizeof(wchar_t));
    e->length += count; e->cursor += count; e->bytes += bytes; e->vertical = 0; return 1;
}
static void erase(mu_tui_editor_t *e, size_t first, size_t last)
{
    size_t i;
    if (first == last) return;
    for (i = first; i < last; ++i) e->bytes -= scalar_bytes(e->text[i]);
    memmove(e->text + first, e->text + last, (e->length - last + 1) * sizeof(wchar_t));
    e->length -= last - first; e->cursor = first; e->vertical = 0;
}
/* All stored zero-width scalars are already validated, attached marks. */
static int suffix(wchar_t ch) { return ch >= 0x0300 && wcwidth(ch) == 0; }
size_t mu_tui_editor_next(const mu_tui_editor_t *e, size_t at)
{
    if (at < e->length) ++at;
    while (at < e->length && suffix(e->text[at])) ++at;
    return at;
}
static size_t previous(const mu_tui_editor_t *e)
{
    size_t at = e->cursor;
    if (at) --at;
    while (at && suffix(e->text[at])) --at;
    return at;
}
void mu_tui_editor_delete(mu_tui_editor_t *e, int back)
{
    if ((back && e->cursor == 0) || (!back && e->cursor == e->length)) return;
    erase(e, back ? previous(e) : e->cursor, back ? e->cursor : mu_tui_editor_next(e, e->cursor));
}
static size_t line_start(const mu_tui_editor_t *e, size_t at)
{
    while (at != 0 && e->text[at - 1] != L'\n') --at;
    return at;
}
static size_t line_end(const mu_tui_editor_t *e, size_t at)
{
    while (at < e->length && e->text[at] != L'\n') ++at;
    return at;
}
static size_t word_left(const mu_tui_editor_t *e)
{
    size_t at = e->cursor;
    while (at != 0 && iswspace((wint_t)e->text[at - 1])) --at;
    while (at != 0 && !iswspace((wint_t)e->text[at - 1])) --at;
    return at;
}
static size_t cells(wchar_t ch) { return ch == L'\t' ? 1u : (size_t)wcwidth(ch); }
static void vertical(mu_tui_editor_t *e, int up)
{
    size_t start = line_start(e, e->cursor), end = line_end(e, e->cursor), at, column = 0;
    if ((up && start == 0) || (!up && end == e->length)) return;
    if (!e->vertical) {
        for (at = start; at < e->cursor; ++at) column += cells(e->text[at]);
        e->preferred_column = column; e->vertical = 1;
    }
    if (up) { end = start - 1; start = line_start(e, end); }
    else { start = end + 1; end = line_end(e, start); }
    /* A short line or a target inside a wide scalar does not overwrite the
     * desired column. Later lines can therefore recover the original position. */
    column = 0;
    for (at = start; at < end && cells(e->text[at]) <= e->preferred_column - column; ++at)
        column += cells(e->text[at]);
    e->cursor = at;
}
int mu_tui_editor_key(mu_tui_editor_t *e, mu_tui_input_t key)
{
    size_t end;
    switch (key.kind) {
    case MU_KEY_UP: vertical(e, 1); return 1;
    case MU_KEY_DOWN: vertical(e, 0); return 1;
    case MU_KEY_LEFT: e->cursor = previous(e); break;
    case MU_KEY_RIGHT: e->cursor = mu_tui_editor_next(e, e->cursor); break;
    case MU_KEY_HOME: e->cursor = line_start(e, e->cursor); break;
    case MU_KEY_END: e->cursor = line_end(e, e->cursor); break;
    case MU_KEY_START: e->cursor = 0; break;
    case MU_KEY_FINISH: e->cursor = e->length; break;
    case MU_KEY_WORD_LEFT: e->cursor = word_left(e); break;
    case MU_KEY_WORD_RIGHT:
        while (e->cursor < e->length && !iswspace((wint_t)e->text[e->cursor])) ++e->cursor;
        while (e->cursor < e->length && iswspace((wint_t)e->text[e->cursor])) ++e->cursor;
        break;
    case MU_KEY_BACKSPACE: mu_tui_editor_delete(e, 1); return 1;
    case MU_KEY_DELETE: mu_tui_editor_delete(e, 0); return 1;
    case MU_KEY_TEXT:
        if (key.text == 21) *e = (mu_tui_editor_t){0};
        else if (key.text == 23) erase(e, word_left(e), e->cursor);
        else if (key.text == 11) {
            end = line_end(e, e->cursor);
            erase(e, e->cursor, end == e->cursor && end < e->length ? end + 1 : end);
        } else return mu_tui_editor_insert(e, &key.text, 1);
        return 1;
    default: return 0;
    }
    e->vertical = 0; return 1;
}
int mu_tui_editor_set(mu_tui_editor_t *e, const char *text)
{
    mu_tui_editor_t draft = {0};
    mbstate_t state = {0};
    size_t left = strlen(text);
    if (left > MU_CONTEXT_TASK_CAP) return 0;
    while (left) {
        wchar_t ch;
        size_t n = mbrtowc(&ch, text, left, &state);
        if (n == (size_t)-1 || n == (size_t)-2 || n == 0 || !mu_tui_editor_insert(&draft, &ch, 1)) return 0;
        text += n; left -= n;
    }
    *e = draft; return 1;
}
int mu_tui_editor_utf8(const mu_tui_editor_t *e, char *out)
{
    size_t i, used = 0;
    mbstate_t state = {0};
    for (i = 0; i < e->length; ++i) {
        char encoded[MB_LEN_MAX];
        size_t n = wcrtomb(encoded, e->text[i], &state);
        if (n == (size_t)-1 || n > MU_CONTEXT_TASK_CAP - used) return 0;
        memcpy(out + used, encoded, n); used += n;
    }
    out[used] = 0; return 1;
}
int mu_tui_text(wchar_t *out, size_t capacity, size_t *used, mu_bytes_t bytes)
{
    size_t pos = 0;
    if (*used >= capacity) return 0;
    while (pos < bytes.size) {
        mbstate_t state = {0};
        wchar_t ch, escaped[16];
        const wchar_t *text = &ch;
        size_t count = 1;
        size_t n = mbrtowc(&ch, (const char *)bytes.data + pos, bytes.size - pos, &state);
        if (n == (size_t)-1 || n == (size_t)-2 || n == 0) {
            int length = swprintf(escaped, 16, L"\\x%02x", (unsigned int)bytes.data[pos]);
            if (length <= 0) return 0;
            n = 1; text = escaped; count = (size_t)length;
        } else if (ch != L'\n' && (!iswprint((wint_t)ch) || wcwidth(ch) <= 0)) {
            int length = ch < 128 ? swprintf(escaped, 16, L"\\x%02x", (unsigned int)ch) :
                swprintf(escaped, 16, L"\\u%04lx", (unsigned long)(uint32_t)ch);
            if (length <= 0) return 0;
            text = escaped; count = (size_t)length;
        }
        if (*used >= capacity || count >= capacity - *used) return 0;
        memcpy(out + *used, text, count * sizeof(wchar_t)); *used += count; pos += n;
    }
    out[*used] = 0; return 1;
}
