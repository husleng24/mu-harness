#include "tui/queue.h"
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); exit(1); } } while (0)
int main(void)
{
    mu_tui_queue_t *q = calloc(1, sizeof(*q)), *saved = malloc(sizeof(*saved));
    mu_tui_editor_t input = {0};
    char text[MU_CONTEXT_TASK_CAP + 2u], expected[32];
    size_t i, round;
    static const char *const invalid[] = {"", " \t\n", "  /quit", "\n!!command", "/quit", "!touch forbidden", "bad\033text", "\xff", "\xe2\x80\x8b"};
    CHECK(q != NULL && saved != NULL && setlocale(LC_ALL, "C.UTF-8") != NULL);
    CHECK(mu_tui_queue_count(q) == 0 && !mu_tui_queue_armed(q));
    CHECK(mu_tui_editor_set(&input, "keep"));
    CHECK(!mu_tui_queue_take(q, &input) && mu_tui_queue_get(q, 0) == NULL && wcscmp(input.text, L"keep") == 0);
    memcpy(saved, q, sizeof(*q));
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        CHECK(mu_tui_queue_add(q, invalid[i]) != NULL && memcmp(q, saved, sizeof(*q)) == 0);
    }
    memset(text, 'x', sizeof(text) - 1); text[sizeof(text) - 1] = 0;
    CHECK(mu_tui_queue_add(q, text) != NULL && memcmp(q, saved, sizeof(*q)) == 0);
    text[MU_CONTEXT_TASK_CAP] = 0;
    CHECK(mu_tui_queue_add(q, text) == NULL && mu_tui_queue_armed(q));
    CHECK(strlen(mu_tui_queue_get(q, 0)) == MU_CONTEXT_TASK_CAP);
    CHECK(mu_tui_queue_add(q, "\xe4\xbd\xa0\xe5\xa5\xbd\nsecond") == NULL);
    mu_tui_queue_pause(q); memcpy(saved, q, sizeof(*q));
    CHECK(!mu_tui_queue_armed(q) && mu_tui_queue_count(q) == 2);
    CHECK(mu_tui_queue_add(q, "no implicit resume") != NULL && memcmp(q, saved, sizeof(*q)) == 0);
    CHECK(mu_tui_queue_take(q, &input) && !mu_tui_queue_armed(q) && input.bytes == MU_CONTEXT_TASK_CAP);
    CHECK(strcmp(mu_tui_queue_get(q, 0), "\xe4\xbd\xa0\xe5\xa5\xbd\nsecond") == 0);
    CHECK(mu_tui_queue_take(q, &input) && !mu_tui_queue_armed(q));
    CHECK(wcscmp(input.text, L"\x4f60\x597d\nsecond") == 0 && input.cursor == input.length);
    for (round = 0; round < 40; ++round) {
        for (i = 0; i < MU_TUI_QUEUE_COUNT; ++i) {
            (void)snprintf(text, sizeof(text), "task %zu", round * MU_TUI_QUEUE_COUNT + i);
            CHECK(mu_tui_queue_add(q, text) == NULL);
        }
        memcpy(saved, q, sizeof(*q));
        CHECK(mu_tui_queue_add(q, "overflow") != NULL && memcmp(q, saved, sizeof(*q)) == 0);
        CHECK(mu_tui_queue_get(q, MU_TUI_QUEUE_COUNT) == NULL && mu_tui_queue_get(q, (size_t)-1) == NULL);
        for (i = 0; i < MU_TUI_QUEUE_COUNT; ++i) {
            (void)snprintf(expected, sizeof(expected), "task %zu", round * MU_TUI_QUEUE_COUNT + i);
            CHECK(strcmp(mu_tui_queue_get(q, 0), expected) == 0 && mu_tui_queue_take(q, &input));
            CHECK(mu_tui_editor_utf8(&input, text) && strcmp(text, expected) == 0);
        }
        CHECK(!mu_tui_queue_armed(q));
        /* Advance an odd number of slots to cover wraparound at every index. */
        CHECK(mu_tui_queue_add(q, "advance") == NULL && mu_tui_queue_take(q, &input));
    }
    CHECK(mu_tui_queue_add(q, "clear explicitly") == NULL);
    mu_tui_queue_clear(q); CHECK(mu_tui_queue_count(q) == 0 && !mu_tui_queue_armed(q));
    free(saved); free(q);
    puts("tui_queue: atomic bounds, UTF-8, FIFO wrap, pause and explicit recovery passed");
    return 0;
}
