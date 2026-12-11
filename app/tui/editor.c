#define _XOPEN_SOURCE 700
#include "editor.h"
#include <limits.h>
#include <stdint.h>
#include <string.h>
#include <wctype.h>

static size_t scalar_bytes(wchar_t ch)
{
    char encoded[MB_LEN_MAX];
    mbstate_t state = {0};
    if ((uint32_t)ch > 0x10ffffu || (ch >= 0xd800 && ch <= 0xdfff) ||
        (!iswprint((wint_t)ch) && ch != L'\n' && ch != L'\t') ||
        (wcwidth(ch) == 0 && ch != L'\n' && ch != L'\t')) return (size_t)-1;
    return wcrtomb(encoded, ch, &state);
}
int mu_tui_editor_insert(mu_tui_editor_t *e, const wchar_t *text, size_t count)
{
    size_t i, bytes = 0;
    if (count == 0) return 1;
    if (count > MU_CONTEXT_TASK_CAP - e->length) return 0;
    for (i = 0; i < count; ++i) {
        size_t n = scalar_bytes(text[i]);
        if (n == (size_t)-1 || n > MU_CONTEXT_TASK_CAP - bytes) return 0;
        bytes += n;
    }
    if (bytes > MU_CONTEXT_TASK_CAP - e->bytes) return 0;
    memmove(e->text + e->cursor + count, e->text + e->cursor, (e->length - e->cursor + 1) * sizeof(wchar_t));
    memcpy(e->text + e->cursor, text, count * sizeof(wchar_t));
    e->length += count; e->cursor += count; e->bytes += bytes; return 1;
}
void mu_tui_editor_delete(mu_tui_editor_t *e, int back)
{
    size_t at;
    if ((back && e->cursor == 0) || (!back && e->cursor == e->length)) return;
    at = back ? e->cursor - 1 : e->cursor;
    e->bytes -= scalar_bytes(e->text[at]);
    memmove(e->text + at, e->text + at + 1, (e->length - at) * sizeof(wchar_t));
    --e->length; if (back) --e->cursor;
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
