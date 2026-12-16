#include "tui/input.h"
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); exit(1); } } while (0)

static void split(const char *bytes, mu_tui_key_t kind, wchar_t text)
{
    size_t n = strlen(bytes), at;
    for (at = 0; at <= n; ++at) {
        mu_tui_decoder_t d = {0};
        mu_tui_input_t e;
        CHECK(mu_tui_input_feed(&d, (const unsigned char *)bytes, at));
        if (at < n) {
            CHECK(!mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_NONE);
            CHECK(mu_tui_input_feed(&d, (const unsigned char *)bytes + at, n - at));
        }
        CHECK(mu_tui_input_take(&d, 0, &e));
        CHECK(e.kind == kind && (kind != MU_KEY_TEXT || e.text == text));
        CHECK(mu_tui_input_room(&d) == 64);
        CHECK(!mu_tui_input_take(&d, 0, &e));
    }
}
int main(void)
{
    mu_tui_decoder_t d = {0}, saved;
    mu_tui_input_t e;
    unsigned char overlong[65];
    unsigned int byte;
    CHECK(setlocale(LC_ALL, "C.UTF-8") != NULL);
    split("\033]5522;type=read:status=OK\033\\", MU_KEY_OSC, 0);
    split("\033[200~", MU_KEY_PASTE_BEGIN, 0); split("\033[201~", MU_KEY_PASTE_END, 0);
    split("\033[A", MU_KEY_UP, 0); split("\033OB", MU_KEY_DOWN, 0);
    split("\033OA", MU_KEY_UP, 0); split("\033[B", MU_KEY_DOWN, 0);
    split("\033[C", MU_KEY_RIGHT, 0); split("\033OD", MU_KEY_LEFT, 0);
    split("\033[H", MU_KEY_HOME, 0); split("\033OF", MU_KEY_END, 0);
    split("\033[3~", MU_KEY_DELETE, 0); split("\033[5~", MU_KEY_PAGE_UP, 0);
    split("\033[6~", MU_KEY_PAGE_DOWN, 0); split("\033[99~", MU_KEY_TEXT, 0);
    split("\033[1;5C", MU_KEY_WORD_RIGHT, 0); split("\033[1;5D", MU_KEY_WORD_LEFT, 0);
    split("\033[1;5H", MU_KEY_START, 0); split("\033[1;5F", MU_KEY_FINISH, 0);
    split("\xe4\xbd\xa0", MU_KEY_TEXT, L'\x4f60');
    split("\xf0\x9f\x98\x80", MU_KEY_TEXT, L'\x1f600');
    split("\r", MU_KEY_ENTER, 0); split("\n", MU_KEY_TEXT, L'\n');
    split("\177", MU_KEY_BACKSPACE, 0);
    CHECK(mu_tui_input_feed(&d, NULL, 0));
    CHECK(mu_tui_input_feed(&d, (const unsigned char *)"\033", 1));
    CHECK(mu_tui_input_take(&d, 1, &e) && e.kind == MU_KEY_ESCAPE);
    CHECK(mu_tui_input_feed(&d, (const unsigned char *)"[200~x\r\033[201~", 13));
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_PASTE_BEGIN);
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_TEXT && e.text == L'x');
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_ENTER);
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_PASTE_END);
    CHECK(!mu_tui_input_take(&d, 0, &e));
    CHECK(mu_tui_input_feed(&d, (const unsigned char *)"\033[20", 4));
    CHECK(mu_tui_input_take(&d, 1, &e) && e.kind == MU_KEY_ERROR);
    memset(&d, 0, sizeof(d)); memset(overlong, '1', sizeof(overlong));
    saved = d;
    CHECK(!mu_tui_input_feed(&d, overlong, sizeof(overlong)) && memcmp(&d, &saved, sizeof(d)) == 0);
    overlong[0] = 27; overlong[1] = '[';
    CHECK(mu_tui_input_feed(&d, overlong, 64));
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_ERROR);
    /* Every isolated byte terminates under a forced deadline without reading
     * past the input object; invalid UTF-8 cannot expose a trailing command. */
    for (byte = 0; byte <= 255; ++byte) {
        unsigned char one = (unsigned char)byte;
        memset(&d, 0, sizeof(d));
        CHECK(mu_tui_input_feed(&d, &one, 1));
        CHECK(mu_tui_input_take(&d, 1, &e));
        CHECK(d.used == 0 && (byte < 128 || e.kind == MU_KEY_ERROR));
    }
    memset(&d, 0, sizeof(d));
    CHECK(mu_tui_input_feed(&d, (const unsigned char *)"\xc2\r", 2));
    CHECK(mu_tui_input_take(&d, 0, &e) && e.kind == MU_KEY_ERROR && d.used == 0);
    {
        static const char *const invalid[] = {"\xc0\x80", "\xed\xa0\x80", "\xf4\x90\x80\x80", "\xf8\x88\x80\x80\x80"};
        size_t i;
        for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
            memset(&d, 0, sizeof(d));
            CHECK(mu_tui_input_feed(&d, (const unsigned char *)invalid[i], strlen(invalid[i])));
            CHECK(mu_tui_input_take(&d, 1, &e) && e.kind == MU_KEY_ERROR);
        }
    }
    puts("tui_input: bounded split VT/UTF-8, paste framing, timeout and malformed streams passed");
    return 0;
}
