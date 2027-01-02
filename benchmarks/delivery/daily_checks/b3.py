"""Check workbench key decoding without a display or a model."""
from pathlib import Path
import subprocess
import tempfile


PROBE = r'''
#include "tui/input.h"
#include <stdio.h>
#include <string.h>

static int split(const char *key, mu_tui_key_t kind)
{
    size_t n = strlen(key), at;
    for (at = 0; at <= n; ++at) {
        mu_tui_decoder_t d = {0};
        mu_tui_input_t e;
        const unsigned char *s = (const unsigned char *)key;
        if (!mu_tui_input_feed(&d, s, at)) return 0;
        if (at < n && (mu_tui_input_take(&d, 0, &e) || !mu_tui_input_feed(&d, s + at, n - at))) return 0;
        if (!mu_tui_input_take(&d, 0, &e) || e.kind != kind || (kind == MU_KEY_TEXT && e.text)) return 0;
        if (mu_tui_input_take(&d, 0, &e)) return 0;
    }
    return 1;
}

int main(void)
{
    const struct { const char *key; mu_tui_key_t kind; } cases[] = {
        {"\033[7~", MU_KEY_HOME}, {"\033[8~", MU_KEY_END},
        {"\033[1~", MU_KEY_HOME}, {"\033[4~", MU_KEY_END},
        {"\033[H", MU_KEY_HOME}, {"\033OF", MU_KEY_END},
        {"\033[78~", MU_KEY_TEXT}, {"\033[99~", MU_KEY_TEXT},
        {"\033[200~", MU_KEY_PASTE_BEGIN}, {"\033[201~", MU_KEY_PASTE_END}
    };
    const unsigned char batch[] = "\033[200~x\r\033[201~";
    const mu_tui_key_t frame[] = {MU_KEY_PASTE_BEGIN, MU_KEY_TEXT, MU_KEY_ENTER, MU_KEY_PASTE_END};
    mu_tui_decoder_t d = {0};
    mu_tui_input_t e;
    size_t i;
    int failed = 0;
    for (i = 0; i < sizeof(cases)/sizeof(cases[0]); ++i) {
        if (!split(cases[i].key, cases[i].kind)) {
            fprintf(stderr, "Unexpected decoding of ESC%s\n", cases[i].key + 1);
            failed = 1;
        }
    }
    if (!mu_tui_input_feed(&d, batch, sizeof(batch) - 1)) return 2;
    for (i = 0; i < sizeof(frame)/sizeof(frame[0]); ++i)
        if (!mu_tui_input_take(&d, 0, &e) || e.kind != frame[i] || (i == 1 && e.text != L'x')) return 2;
    if (mu_tui_input_take(&d, 0, &e)) return 2;
    return failed;
}
'''


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir='/tmp') as scratch:
        binary = Path(scratch) / 'keys'
        subprocess.run(['cc', '-std=c99', '-Iapp', 'app/tui/input.c', '-x', 'c', '-', '-o', binary],
                       input=PROBE, check=True, text=True, timeout=30)
        result = subprocess.run([binary], timeout=10)
        if result.returncode:
            raise SystemExit('B3 failed: key decoding' if result.returncode == 1 else 'B3 failed: paste framing')
        print('B3 passed: split navigation keys, unsupported sequences and bracketed paste')
