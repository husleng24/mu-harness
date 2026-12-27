#include "input.h"
#include <string.h>

size_t mu_tui_input_room(const mu_tui_decoder_t *d)
{
    return sizeof(d->bytes) - d->used - (size_t)(d->escape_tail != 0);
}
int mu_tui_input_feed(mu_tui_decoder_t *d, const unsigned char *bytes, size_t size)
{
    if (size > mu_tui_input_room(d)) return 0;
    if (size == 0) return 1;
    /* An ESC timeout must not turn the rest of a slowly arriving paste marker
     * into ordinary text followed by executable Enter keys. */
    if (d->escape_tail) {
        if (bytes[0] == '[' || bytes[0] == 'O' || bytes[0] == ']') d->bytes[d->used++] = 27;
        d->escape_tail = 0;
    }
    memcpy(d->bytes + d->used, bytes, size); d->used += size;
    return 1;
}
int mu_tui_input_take(mu_tui_decoder_t *d, int force, mu_tui_input_t *event)
{
    static const struct { const char *sequence; mu_tui_key_t kind; } keys[] = {
        {"\033[A", MU_KEY_UP}, {"\033OA", MU_KEY_UP},
        {"\033[B", MU_KEY_DOWN}, {"\033OB", MU_KEY_DOWN},
        {"\033[C", MU_KEY_RIGHT}, {"\033OC", MU_KEY_RIGHT},
        {"\033[D", MU_KEY_LEFT}, {"\033OD", MU_KEY_LEFT},
        {"\033[H", MU_KEY_HOME}, {"\033OH", MU_KEY_HOME}, {"\033[1~", MU_KEY_HOME},
        {"\033[F", MU_KEY_END}, {"\033OF", MU_KEY_END}, {"\033[4~", MU_KEY_END},
        {"\033[3~", MU_KEY_DELETE}, {"\033[5~", MU_KEY_PAGE_UP}, {"\033[6~", MU_KEY_PAGE_DOWN},
        {"\033[1;5H", MU_KEY_START}, {"\033[1;5F", MU_KEY_FINISH},
        {"\033[1;5D", MU_KEY_WORD_LEFT}, {"\033[1;5C", MU_KEY_WORD_RIGHT},
        {"\033[200~", MU_KEY_PASTE_BEGIN}, {"\033[201~", MU_KEY_PASTE_END}
    };
    size_t n = 1, i;
    *event = (mu_tui_input_t){MU_KEY_NONE, 0};
    /* A terminal reply is atomic, including when late or unsolicited.
     * Never reinterpret its payload as keystrokes, paste or authorization. */
    if (d->osc_used || (d->used >= 2 && d->bytes[0] == 27 && d->bytes[1] == ']')) {
        i = d->osc_used ? 0 : 2;
        if (!d->osc_used) { d->osc[0] = 0; d->osc_used = 1; }
        while (i < d->used) {
            unsigned char c = d->bytes[i++];
            int escape = d->osc[d->osc_used - 1] == 27;
            if (escape && c == '\\') {
                d->osc[d->osc_used - 1] = 0;
                memmove(d->osc, d->osc + 1, d->osc_used - 1);
                d->osc_used = 0; event->kind = MU_KEY_OSC;
                break;
            }
            if (escape || (c != 27 && (c < 32 || c > 126)) || d->osc_used == sizeof(d->osc)) {
                event->kind = MU_KEY_ERROR; break;
            }
            d->osc[d->osc_used++] = (char)c;
        }
        memmove(d->bytes, d->bytes + i, d->used - i); d->used -= i;
        if (force && d->osc_used) event->kind = MU_KEY_ERROR;
        return event->kind != MU_KEY_NONE;
    }
    if (d->used == 0) return 0;
    event->kind = MU_KEY_TEXT;
    if (d->bytes[0] == 27) {
        if (d->used == 1) {
            if (!force) { event->kind = MU_KEY_NONE; return 0; }
            event->kind = MU_KEY_ESCAPE; d->escape_tail = 1;
        } else if (d->bytes[1] == '[' || d->bytes[1] == 'O') {
            for (n = 2; n < d->used; ++n) {
                if (d->bytes[n] >= 0x40 && d->bytes[n] <= 0x7e) break;
                if (d->bytes[n] < 0x20 || d->bytes[n] > 0x3f) { event->kind = MU_KEY_ERROR; break; }
            }
            if (n == d->used) {
                if (!force && d->used < sizeof(d->bytes)) { event->kind = MU_KEY_NONE; return 0; }
                event->kind = MU_KEY_ERROR;
            } else ++n;
            if (event->kind != MU_KEY_ERROR) {
                for (i = 0; i < sizeof(keys) / sizeof(keys[0]); ++i)
                    if (strlen(keys[i].sequence) == n && memcmp(d->bytes, keys[i].sequence, n) == 0) {
                        event->kind = keys[i].kind; break;
                    }
            }
        } else event->kind = MU_KEY_ESCAPE;
    } else {
        mbstate_t state = {0};
        n = mbrtowc(&event->text, (const char *)d->bytes, d->used, &state);
        if (n == (size_t)-2 && !force && d->used < sizeof(d->bytes)) { event->kind = MU_KEY_NONE; return 0; }
        if (n == (size_t)-1 || n == (size_t)-2 || n == 0 || n > 4 ||
            (unsigned long)event->text > 0x10fffful || (event->text >= 0xd800 && event->text <= 0xdfff)) event->kind = MU_KEY_ERROR;
        else if (event->text == 13) event->kind = MU_KEY_ENTER;
        else if (event->text == 127 || event->text == 8) event->kind = MU_KEY_BACKSPACE;
    }
    if (event->kind == MU_KEY_ERROR) { d->used = 0; return 1; }
    memmove(d->bytes, d->bytes + n, d->used - n); d->used -= n;
    return 1;
}
