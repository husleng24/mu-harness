#include "tui/editor.h"
#include "tui/recall.h"
#include "tui/presentation.h"
#include "tui/view.h"
#include "task.h"
#include <locale.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); exit(1); } } while (0)
static unsigned fail_allocation;
void *__real_malloc(size_t size);
void *__wrap_malloc(size_t size);
void *__wrap_malloc(size_t size)
{
    if (fail_allocation != 0 && --fail_allocation == 0) return NULL;
    return __real_malloc(size);
}
static mu_bytes_t bytes(const char *text) { return (mu_bytes_t){(const unsigned char *)text, strlen(text)}; }
static void key(mu_tui_editor_t *e, mu_tui_key_t kind) { CHECK(mu_tui_editor_key(e, (mu_tui_input_t){kind, 0})); }
static void control(mu_tui_editor_t *e, wchar_t ch) { CHECK(mu_tui_editor_key(e, (mu_tui_input_t){MU_KEY_TEXT, ch})); }
static void editing(void)
{
    mu_tui_editor_t e = {0}, saved;
    CHECK(mu_tui_editor_set(&e, "abcd\nx\n1234"));
    key(&e, MU_KEY_UP); CHECK(e.cursor == 6);
    key(&e, MU_KEY_UP); CHECK(e.cursor == 4);
    key(&e, MU_KEY_DOWN); CHECK(e.cursor == 6);
    key(&e, MU_KEY_DOWN); CHECK(e.cursor == 11);
    key(&e, MU_KEY_UP); key(&e, MU_KEY_LEFT); key(&e, MU_KEY_DOWN); CHECK(e.cursor == 7);
    key(&e, MU_KEY_END); CHECK(e.cursor == 11);
    key(&e, MU_KEY_HOME); CHECK(e.cursor == 7);
    key(&e, MU_KEY_START); CHECK(e.cursor == 0);
    key(&e, MU_KEY_FINISH); CHECK(e.cursor == 11);
    CHECK(mu_tui_editor_set(&e, "abcd\nx"));
    key(&e, MU_KEY_START); key(&e, MU_KEY_END); key(&e, MU_KEY_DOWN);
    memcpy(&saved, &e, sizeof(e));
    key(&e, MU_KEY_DELETE); CHECK(memcmp(&saved, &e, sizeof(e)) == 0);
    control(&e, 11); CHECK(memcmp(&saved, &e, sizeof(e)) == 0);
    key(&e, MU_KEY_UP); CHECK(e.cursor == 4);
    CHECK(mu_tui_editor_set(&e, "A\xe4\xbd\xa0" "B\nxx"));
    key(&e, MU_KEY_UP); CHECK(e.cursor == 1);
    memcpy(&saved, &e, sizeof(e));
    CHECK(!mu_tui_editor_key(&e, (mu_tui_input_t){MU_KEY_TEXT, L'\x200b'}));
    CHECK(memcmp(&saved, &e, sizeof(e)) == 0);
    CHECK(!mu_tui_editor_key(&e, (mu_tui_input_t){MU_KEY_ENTER, 0}));
    CHECK(memcmp(&saved, &e, sizeof(e)) == 0);
    key(&e, MU_KEY_DOWN); CHECK(e.cursor == 6);
    CHECK(mu_tui_editor_set(&e, "A\tB\nx\n123"));
    key(&e, MU_KEY_UP); key(&e, MU_KEY_UP); CHECK(e.cursor == 3);
    CHECK(mu_tui_editor_set(&e, "one two\nthree"));
    key(&e, MU_KEY_WORD_LEFT); CHECK(e.cursor == 8);
    key(&e, MU_KEY_WORD_LEFT); CHECK(e.cursor == 4);
    key(&e, MU_KEY_WORD_RIGHT); CHECK(e.cursor == 8);
    key(&e, MU_KEY_FINISH); control(&e, 23); CHECK(wcscmp(e.text, L"one two\n") == 0 && e.bytes == 8);
    control(&e, 23); CHECK(wcscmp(e.text, L"one ") == 0 && e.bytes == 4);
    CHECK(mu_tui_editor_set(&e, "abc\ndef\n"));
    key(&e, MU_KEY_START); key(&e, MU_KEY_RIGHT); control(&e, 11);
    CHECK(wcscmp(e.text, L"a\ndef\n") == 0 && e.cursor == 1 && e.bytes == 6);
    control(&e, 11); CHECK(wcscmp(e.text, L"adef\n") == 0 && e.bytes == 5);
    key(&e, MU_KEY_FINISH); key(&e, MU_KEY_UP); CHECK(e.cursor == 0);
    key(&e, MU_KEY_DOWN); CHECK(e.cursor == 5);
    control(&e, 21); CHECK(e.length == 0 && e.bytes == 0 && e.cursor == 0);
    key(&e, MU_KEY_UP); key(&e, MU_KEY_DOWN); control(&e, 11); control(&e, 23);
    CHECK(e.length == 0 && e.bytes == 0 && e.cursor == 0);
}
static void combining(void)
{
    mu_tui_editor_t e = {0}, saved;
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
    const char text[] = "a\xcc\x88\xcc\x81\xe3\x81\x8b\xe3\x82\x99\nx\nyyy";
    CHECK(mu_tui_editor_set(&e, text) && e.length == 11 && e.bytes == sizeof(text) - 1);
    CHECK(mu_tui_editor_utf8(&e, encoded) && !strcmp(encoded, text));
    key(&e, MU_KEY_UP); CHECK(e.cursor == 7);
    key(&e, MU_KEY_UP); CHECK(e.cursor == 5);
    key(&e, MU_KEY_LEFT); CHECK(e.cursor == 3);
    key(&e, MU_KEY_LEFT); CHECK(e.cursor == 0);
    key(&e, MU_KEY_RIGHT); CHECK(e.cursor == 3);
    key(&e, MU_KEY_DOWN); CHECK(e.cursor == 7);
    key(&e, MU_KEY_UP); CHECK(e.cursor == 3);
    control(&e, L'\n');
    CHECK(e.cursor == 4 && e.text[4] == L'\u304b');
    key(&e, MU_KEY_BACKSPACE); key(&e, MU_KEY_DELETE);
    CHECK(e.cursor == 3 && e.text[3] == L'\n' && e.bytes == sizeof(text) - 7);
    key(&e, MU_KEY_BACKSPACE); CHECK(e.cursor == 0 && e.bytes == 6);
    CHECK(!mu_tui_editor_insert(&e, L"\u0301", 1));
    CHECK(mu_tui_editor_set(&e, "a b"));
    control(&e, L'\u0301'); control(&e, 23);
    CHECK(e.cursor == 2 && !wcscmp(e.text, L"a "));
    saved = e;
    CHECK(!mu_tui_editor_insert(&e, L"\u0301", 1));
    CHECK(!mu_tui_editor_insert(&e, L"b\t\u0301", 3));
    CHECK(!mu_tui_editor_insert(&e, L"b\n\u0301", 3));
    CHECK(!mu_tui_editor_insert(&e, L"b\u200d", 2));
    CHECK(!mu_tui_editor_insert(&e, L"b\u202e", 2));
    CHECK(!mu_tui_editor_insert(&e, L"b\ufe0f", 2));
    CHECK(!mu_tui_editor_insert(&e, L"b\u034f", 2));
    CHECK(!memcmp(&e, &saved, sizeof(e)));
}
static void editing_sequences(void)
{
    static const mu_tui_input_t keys[] = {
        {MU_KEY_TEXT, L'a'}, {MU_KEY_TEXT, L' '}, {MU_KEY_TEXT, L'\n'},
        {MU_KEY_TEXT, L'\x4f60'}, {MU_KEY_TEXT, L'\t'}, {MU_KEY_TEXT, L'\x1f600'},
        {MU_KEY_UP, 0}, {MU_KEY_DOWN, 0}, {MU_KEY_LEFT, 0}, {MU_KEY_RIGHT, 0},
        {MU_KEY_HOME, 0}, {MU_KEY_END, 0}, {MU_KEY_START, 0}, {MU_KEY_FINISH, 0},
        {MU_KEY_WORD_LEFT, 0}, {MU_KEY_WORD_RIGHT, 0}, {MU_KEY_BACKSPACE, 0},
        {MU_KEY_DELETE, 0}, {MU_KEY_TEXT, 23}, {MU_KEY_TEXT, 11},
        {MU_KEY_TEXT, L'\x200b'}, {MU_KEY_ENTER, 0}, {MU_KEY_PASTE_BEGIN, 0},
        {MU_KEY_TEXT, L'\u0301'}, {MU_KEY_TEXT, L'\u3099'}
    };
    mu_tui_editor_t e = {0}, saved;
    uint32_t state = 9317;
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
    size_t i;
    for (i = 0; i < 10000; ++i) {
        state = state * UINT32_C(1664525) + UINT32_C(1013904223);
        memcpy(&saved, &e, sizeof(e));
        if (!mu_tui_editor_key(&e, keys[state % (sizeof(keys) / sizeof(keys[0]))])) CHECK(memcmp(&e, &saved, sizeof(e)) == 0);
        CHECK(e.cursor <= e.length && e.length <= MU_CONTEXT_TASK_CAP && e.bytes <= MU_CONTEXT_TASK_CAP);
        CHECK(e.text[e.cursor] != L'\u0301' && e.text[e.cursor] != L'\u3099');
        CHECK(e.length == wcslen(e.text) && mu_tui_editor_utf8(&e, encoded) && e.bytes == strlen(encoded));
    }
}
static void recall(void)
{
    mu_tui_recall_t *r = calloc(1, sizeof(*r)), *saved = malloc(sizeof(*saved));
    mu_tui_editor_t e = {0}, draft;
    char text[MU_CONTEXT_TASK_CAP + 1u];
    size_t i;
    CHECK(r != NULL && saved != NULL);
    CHECK(!mu_tui_recall_move(r, &e, 1));
    CHECK(!mu_tui_recall_record(r, &e));
    for (i = 0; i < 20; ++i) {
        (void)snprintf(text, sizeof(text), "input %zu", i);
        CHECK(mu_tui_editor_set(&e, text) && mu_tui_recall_record(r, &e));
    }
    CHECK(mu_tui_editor_set(&e, "unsent\ndraft")); key(&e, MU_KEY_LEFT);
    memcpy(&draft, &e, sizeof(e));
    for (i = 0; i < MU_TUI_RECALL_COUNT; ++i) {
        CHECK(mu_tui_recall_move(r, &e, 1) && mu_tui_editor_utf8(&e, text));
        CHECK(strtoul(text + 6, NULL, 10) == 19 - i);
    }
    memcpy(saved, r, sizeof(*r));
    CHECK(!mu_tui_recall_move(r, &e, 1) && memcmp(saved, r, sizeof(*r)) == 0);
    control(&e, L'!');
    for (i = 0; i < MU_TUI_RECALL_COUNT; ++i) CHECK(mu_tui_recall_move(r, &e, 0));
    CHECK(memcmp(&e, &draft, sizeof(e)) == 0);
    CHECK(!mu_tui_recall_move(r, &e, 0));
    CHECK(mu_tui_recall_move(r, &e, 1)); mu_tui_recall_end(r);
    CHECK(mu_tui_editor_set(&e, "new draft") && mu_tui_recall_move(r, &e, 1) && mu_tui_recall_move(r, &e, 0));
    CHECK(wcscmp(e.text, L"new draft") == 0);
    memset(text, 'x', MU_CONTEXT_TASK_CAP); text[MU_CONTEXT_TASK_CAP] = 0;
    CHECK(mu_tui_editor_set(&e, text) && mu_tui_recall_record(r, &e));
    control(&e, 21); CHECK(mu_tui_recall_move(r, &e, 1) && e.bytes == MU_CONTEXT_TASK_CAP);
    CHECK(!mu_tui_editor_insert(&e, L"x", 1));
    free(saved); free(r);
}
static size_t present(wchar_t *out, size_t cap, const mu_record_t *r, mu_tui_tool_view_t mode)
{
    size_t used = 0;
    CHECK(mu_tui_tool_present(out, cap, &used, r, mode, MU_TUI_COMMITTED));
    CHECK(wcslen(out) == used && wcschr(out, L'\033') == NULL);
    return used;
}
static void presentation(void)
{
    wchar_t out[8192], short_output[8192];
    mu_record_t r = {0}, saved;
    size_t used, n;
    const char *read = "{\"path\":\"file\",\"offset\":5,\"bytes\":20,\"more\":true,\"content\":\"a\\nb\\nc\\nd\\ne\\nf\\nLAST_FACT\\n\\u001b[31m\\u202e\"}";
    const char *process = "{\"started\":true,\"exit_code\":0,\"signal\":null,\"launch_errno\":0,\"timed_out\":true,\"cancelled\":true,\"output_incomplete\":true,\"stdout_truncated\":true,\"stderr_truncated\":true,\"encoding\":\"escaped-bytes\",\"stdout\":\"\\\\x1b[31m\\nOUTPUT\",\"stderr\":\"ERROR\",\"error\":\"cleanup\",\"future_fact\":false}";
    const char *mutation = "{\"applied\":null,\"durability_confirmed\":false,\"cleanup_pending\":true,\"error\":\"rename\",\"cleanup_error\":\"unlink\",\"change\":{\"path\":\"file\",\"before_bytes\":99,\"after_bytes\":100,\"preview_truncated\":true,\"before_preview\":\"BEFORE\",\"after_preview\":\"AFTER\"}}";
    r.kind = MU_RECORD_OBSERVATION; r.run_id = 7; r.request_id = 2;
    r.data.observation.status = MU_ACTION_ERROR; r.data.observation.output = bytes(read); saved = r;
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"ERROR   \"file\"   20 bytes at 5   more available") == out);
    CHECK(wcsstr(out, L"display folded") && !wcsstr(out, L"LAST_FACT"));
    n = present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"[observation turn=7 request=2 ERROR]") != NULL);
    CHECK(wcsstr(out, L"\"more\":true") && wcsstr(out, L"\"offset\":5") && wcsstr(out, L"\"bytes\":20"));
    CHECK(wcsstr(out, L"  | LAST_FACT\n") && wcsstr(out, L"\\x1b[31m\\u202e"));
    CHECK(!wcsstr(out, L"display folded"));
    CHECK(memcmp(&saved, &r, sizeof(r)) == 0);
    CHECK(present(short_output, n + 1, &r, MU_TUI_TOOLS_FULL) == n);
    CHECK(wcscmp(short_output, out) == 0);
    short_output[n] = L'!'; used = 0;
    CHECK(!mu_tui_tool_present(short_output, n, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_COMMITTED) && short_output[n] == L'!');
    used = 0; CHECK(!mu_tui_tool_present(NULL, 0, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_COMMITTED));
    present(out, 8192, &r, MU_TUI_TOOLS_RAW);
    CHECK(wcsstr(out, L"LAST_FACT\\n\\u001b") && !wcsstr(out, L"display folded"));
    r.data.observation.output = bytes("{\"path\":\"file\",\"offset\":5,\"bytes\":3,\"more\":true,"
        "\"content\":\"abc\",\"next_offset\":8}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"3 bytes at 5   more available at 8\n") && wcsstr(out, L"abc"));
    r.data.observation.output = bytes("{\"path\":\"file\",\"offset\":5,\"bytes\":3,\"more\":true,"
        "\"content\":\"abc\",\"next_offset\":7}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"\"next_offset\":7") && !wcsstr(out, L"more available"));
    r.data.observation.output = bytes(process);
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"ERROR   ") == out && wcsstr(out, L"\"exit_code\":0") && wcsstr(out, L"\"signal\":null"));
    CHECK(wcsstr(out, L"\"timed_out\":true") && wcsstr(out, L"\"cancelled\":true"));
    CHECK(wcsstr(out, L"\"output_incomplete\":true") && wcsstr(out, L"\"stdout_truncated\":true") && wcsstr(out, L"\"stderr_truncated\":true"));
    CHECK(wcsstr(out, L"\"encoding\":\"escaped-bytes\"") && wcsstr(out, L"  | \\x1b[31m\n"));
    CHECK(wcsstr(out, L"\"future_fact\":false") && wcsstr(out, L"\"error\":\"cleanup\""));
    fail_allocation = 1;
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(fail_allocation == 0 && wcsstr(out, L"raw payload") && wcsstr(out, L"\"future_fact\":false"));
    CHECK(!wcsstr(out, L"display folded"));
    fail_allocation = 2; used = 0;
    CHECK(!mu_tui_tool_present(out, 8192, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_COMMITTED) && fail_allocation == 0);
    r.data.observation.output = bytes("{\"started\":true,\"exit_code\":0,\"signal\":0,\"launch_errno\":0,\"timed_out\":true,"
        "\"cancelled\":true,\"output_incomplete\":true,\"stdout_truncated\":true,\"stderr_truncated\":true,"
        "\"encoding\":\"escaped-bytes\",\"stdout\":\"\\\\x1b[31m\",\"stderr\":\"FAIL\",\"error\":\"cleanup\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"ERROR   exit 0   signal 0") == out && wcsstr(out, L"timed out") && wcsstr(out, L"cancelled"));
    CHECK(wcsstr(out, L"output incomplete") && wcsstr(out, L"stdout truncated") && wcsstr(out, L"stderr truncated"));
    CHECK(wcsstr(out, L"cleanup") && wcsstr(out, L"  | \\x1b[31m\n") && wcsstr(out, L"  | FAIL\n"));
    r.data.observation.output = bytes("{\"started\":true,\"exit_code\":7,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":false,\"stderr_truncated\":false,"
        "\"encoding\":\"utf-8\",\"stdout\":\"中文 μ \\\\x41\\n\\u202e\",\"stderr\":\"失败\",\"error\":\"process_exit\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"ERROR   exit 7") == out && wcsstr(out, L"(utf-8)"));
    CHECK(wcsstr(out, L"  | 中文 μ \\x41\n") && wcsstr(out, L"\\u202e") && wcsstr(out, L"  | 失败\n"));
    CHECK(!wcsstr(out, L"中文 μ A") && !wcsstr(out, L"escaped-bytes"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"\"encoding\":\"utf-8\"") && wcsstr(out, L"中文 μ \\x41"));
    r.data.observation.output = bytes("{\"started\":true,\"exit_code\":0,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":true,\"stderr_truncated\":false,"
        "\"encoding\":\"utf-8\",\"stdout\":\"中文\",\"stderr\":\"\",\"error\":\"none\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"\"stdout_truncated\":true") && !wcsstr(out, L"captured"));
    r.data.observation.output = bytes("{\"started\":true,\"exit_code\":3,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":false,\"stderr_truncated\":true,"
        "\"encoding\":\"escaped-bytes\",\"stdout\":\"\",\"stderr\":{\"head\":\"begin\",\"omitted_bytes\":90,\"tail\":\"end\"},"
        "\"error\":\"process_exit\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"exit 3") && wcsstr(out, L"stderr truncated") && wcsstr(out, L"90 bytes omitted"));
    CHECK(wcsstr(out, L"  | begin\n") && wcsstr(out, L"  | end\n") && !wcsstr(out, L"display folded"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"\"omitted_bytes\":90") && wcsstr(out, L"\"tail\":\"end\""));
    r.data.observation.output = bytes("{\"started\":true,\"exit_code\":3,\"signal\":0,\"launch_errno\":0,\"timed_out\":false,"
        "\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":true,\"stderr_truncated\":true,"
        "\"encoding\":\"escaped-bytes\",\"stdout\":\"opening\",\"stderr\":\"checking\","
        "\"stdout_tail\":{\"omitted_bytes\":0,\"text\":\"finished\"},"
        "\"stderr_tail\":{\"omitted_bytes\":72,\"text\":\"FAILED\"},\"log_job\":\"0123456789abcdef\",\"error\":\"process_exit\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"exit 3") && wcsstr(out, L"stdout truncated") && wcsstr(out, L"stderr truncated"));
    CHECK(wcsstr(out, L"log \"0123456789abcdef\""));
    CHECK(wcsstr(out, L"  | opening\n") && wcsstr(out, L"  | finished\n") && wcsstr(out, L"72 bytes omitted"));
    CHECK(wcsstr(out, L"  | checking\n") && wcsstr(out, L"  | FAILED\n"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"\"omitted_bytes\":72") && wcsstr(out, L"\"text\":\"FAILED\""));
    {
        char log[2048];
        int length = snprintf(log, sizeof(log), "{\"started\":true,\"exit_code\":2,\"signal\":0,\"launch_errno\":0,"
            "\"timed_out\":false,\"cancelled\":false,\"output_incomplete\":false,\"stdout_truncated\":false,"
            "\"stderr_truncated\":true,\"encoding\":\"escaped-bytes\",\"stdout\":\"\","
            "\"stderr\":{\"head\":\"\",\"omitted_bytes\":500,\"tail\":\"%01000dFINAL_ERROR\"},\"error\":\"process_exit\"}", 0);
        CHECK(length > 0 && (size_t)length < sizeof(log));
        r.data.observation.output = bytes(log); present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
        CHECK(wcsstr(out, L"500 bytes omitted") && wcsstr(out, L"display folded") && wcsstr(out, L"FINAL_ERROR"));
    }
    r.data.observation.output = bytes("{\"applied\":true,\"durability_confirmed\":true,\"cleanup_pending\":false,"
        "\"error\":\"none\",\"cleanup_error\":\"none\",\"change\":{\"path\":\"file\",\"before_bytes\":99,\"after_bytes\":100,"
        "\"preview_truncated\":true,\"before_preview\":\"BEFORE\",\"after_preview\":\"AFTER\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"ERROR   Applied") == out && wcsstr(out, L"99 → 100 bytes") && wcsstr(out, L"durable, cleanup complete"));
    CHECK(wcsstr(out, L"Preview truncated") && wcsstr(out, L"display folded") && !wcsstr(out, L"AFTER"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"BEFORE") && wcsstr(out, L"AFTER"));
    CHECK(wcsstr(out, L"Preview diff (truncated)") && wcsstr(out, L"- BEFORE\n") && wcsstr(out, L"+ AFTER\n"));
    r.data.observation.output = bytes("{\"applied\":true,\"durability_confirmed\":false,\"cleanup_pending\":false,"
        "\"error\":\"directory_sync\",\"cleanup_error\":\"none\",\"change\":{\"path\":\"file\",\"before_bytes\":12,\"after_bytes\":12,"
        "\"preview_truncated\":false,\"before_preview\":\"a\\nx\\n共同\\nz\",\"after_preview\":\"a\\ny\\n共同\\nz\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"directory_sync") && wcsstr(out, L"\"durability_confirmed\":false"));
    CHECK(wcsstr(out, L"  a\n- x\n+ y\n  共同\n  z\n") && wcsstr(out, L"No final LF"));
    n = wcslen(out);
    CHECK(present(short_output, n + 1, &r, MU_TUI_TOOLS_FULL) == n && !wcscmp(out, short_output));
    used = 0; short_output[n] = L'!';
    CHECK(!mu_tui_tool_present(short_output, n, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_COMMITTED));
    CHECK(short_output[n] == L'!');
    used = 0;
    CHECK(mu_tui_tool_present(out, 8192, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_DIAGNOSTIC));
    CHECK(wcsstr(out, L"  | 共同\n") && wcsstr(out, L"directory_sync") && !wcsstr(out, L"Preview diff"));
    present(out, 8192, &r, MU_TUI_TOOLS_RAW);
    CHECK(!wcsstr(out, L"Preview diff") && wcsstr(out, L"a\\nx\\n共同\\nz"));
    r.data.observation.output = bytes("{\"applied\":true,\"change\":{\"path\":\"file\",\"before_bytes\":9000,\"after_bytes\":9001,"
        "\"preview_truncated\":true,\"before_preview\":\"x\\u001b[2J\",\"after_preview\":\"x\\u001b[2J\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"No difference in stored previews") && wcsstr(out, L"\\x1b[2J") && !wcschr(out, L'\033'));
    r.data.observation.output = bytes("{\"applied\":true,\"change\":{\"path\":\"file\",\"before_bytes\":1,\"after_bytes\":9001,"
        "\"preview_truncated\":true,\"before_preview\":\"x\",\"after_preview\":\"y\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"- x\n\\ No final LF\n+ y\n\\ Preview ends here\n"));
    r.data.observation.output = bytes("{\"applied\":true,\"change\":{\"path\":\"file\",\"before_bytes\":5003,\"after_bytes\":5004,"
        "\"preview_offset\":5000,\"preview_truncated\":true,\"before_preview\":\"old\",\"after_preview\":\"new\\n\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"\"preview_offset\":5000") && wcsstr(out, L"Preview diff (truncated)"));
    CHECK(wcsstr(out, L"- old\n\\ No final LF\n+ new\n") && !wcsstr(out, L"Preview ends here"));
    r.data.observation.output = bytes("{\"applied\":true,\"change\":{\"path\":\"file\",\"before_bytes\":3,\"after_bytes\":4,"
        "\"preview_offset\":5000,\"preview_truncated\":true,\"before_preview\":\"old\",\"after_preview\":\"new\\n\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(!wcsstr(out, L"Preview diff") && wcsstr(out, L"\"preview_offset\":5000"));
    r.data.observation.output = bytes("{\"matches\":[{\"path\":\"a\",\"type\":\"file\"}],\"complete\":true,"
        "\"scanned\":14,\"excluded\":1,\"node_modules_pruned\":2,\"skipped\":0,\"entry_limit\":false,"
        "\"depth_limit\":false,\"byte_limit\":false,\"truncated\":false,\"first_gap\":null}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"Matches 1   complete") && wcsstr(out, L"\"node_modules_pruned\":2"));
    r.data.observation.output = bytes(mutation);
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"\"applied\":null") && wcsstr(out, L"\"durability_confirmed\":false"));
    CHECK(wcsstr(out, L"\"cleanup_pending\":true") && wcsstr(out, L"\"cleanup_error\":\"unlink\""));
    CHECK(wcsstr(out, L"\"preview_truncated\":true") && wcsstr(out, L"  | BEFORE\n") && wcsstr(out, L"  | AFTER\n"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(!wcsstr(out, L"Preview diff") && wcsstr(out, L"\"applied\":null"));
    r.data.observation.output = bytes("{broken\033[31m");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL); CHECK(wcsstr(out, L"raw payload") && wcsstr(out, L"\\x1b"));
    r.data.observation.output = bytes("{\"content\":\"one\",\"content\":\"two\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_FULL); CHECK(wcsstr(out, L"raw payload") && wcsstr(out, L"one") && wcsstr(out, L"two"));
    r.data.observation.output = bytes("{\"matches\":[{\"path\":\"SAVE_ME\",\"type\":\"file\"}],\"complete\":false,\"scanned\":2,"
        "\"skipped\":0,\"excluded\":0,\"entry_limit\":false,\"depth_limit\":false,\"byte_limit\":true,"
        "\"truncated\":false,\"first_gap\":{\"path\":\"next\",\"reason\":\"byte_limit\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"partial") && wcsstr(out, L"byte_limit") && wcsstr(out, L"next"));
    CHECK(wcsstr(out, L"Matches folded") && !wcsstr(out, L"SAVE_ME"));
    present(out, 8192, &r, MU_TUI_TOOLS_FULL);
    CHECK(wcsstr(out, L"SAVE_ME") && wcsstr(out, L"next") && !wcsstr(out, L"Matches folded"));
    r.data.observation.output = bytes("{\"matches\":[{\"path\":\"bad\",\"type\":\"file\",\"error\":\"IO_FAILURE\"}],"
        "\"complete\":false,\"scanned\":2,\"skipped\":0,\"excluded\":0,\"entry_limit\":false,\"depth_limit\":false,"
        "\"byte_limit\":true,\"truncated\":false,\"first_gap\":{\"path\":\"next\",\"reason\":\"byte_limit\"}}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"IO_FAILURE") && !wcsstr(out, L"Matches folded"));
    r.data.observation.output = (mu_bytes_t){NULL, 0};
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT); CHECK(wcsstr(out, L"(empty)"));
    r.data.observation.output = (mu_bytes_t){(const unsigned char *)"x", MU_TASK_BYTES + 1u};
    used = 0; CHECK(!mu_tui_tool_present(out, 8192, &used, &r, MU_TUI_TOOLS_FULL, MU_TUI_COMMITTED) && used == 0);
    r.kind = MU_RECORD_ACTION; r.data.action.id = 3; r.data.action.name = bytes("apply_edits"); r.data.action.arguments = bytes(mutation);
    present(out, 8192, &r, MU_TUI_TOOLS_RAW); CHECK(wcsstr(out, L"[proposed turn=7 model=2 action=3] apply_edits"));
    r.data.action.name = bytes("apply_edits");
    r.data.action.arguments = bytes("{\"path\":\"theme.css\",\"edits\":[{\"old_text\":\"old\",\"new_text\":\"new\"}]}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"Apply edits") && wcsstr(out, L"theme.css") && !wcsstr(out, L"old_text"));
    present(out, 8192, &r, MU_TUI_TOOLS_RAW);
    CHECK(wcsstr(out, L"old_text") && wcsstr(out, L"new_text"));
    r.data.action.name = bytes("bash");
    r.data.action.arguments = bytes("{\"command\":\"false | cat\",\"cwd\":\"src\"}");
    present(out, 8192, &r, MU_TUI_TOOLS_COMPACT);
    CHECK(wcsstr(out, L"Bash (pipefail)") && wcsstr(out, L"false | cat") && wcsstr(out, L"src"));
}
static void presentation_capacity(void)
{
    char *text = malloc(MU_TASK_BYTES + 1u);
    wchar_t *out = malloc((4u * MU_TASK_BYTES + 1024u) * sizeof(*out));
    mu_record_t r = {0};
    size_t i, size, used;
    CHECK(text != NULL && out != NULL);
    memcpy(text, "{\"content\":\"", 12);
    for (i = 12; i + 4 < MU_TASK_BYTES; i += 2) { text[i] = '\\'; text[i + 1] = 'n'; }
    memcpy(text + i, "\"}", 3); size = i + 2;
    r.kind = MU_RECORD_OBSERVATION; r.data.observation.output = (mu_bytes_t){(const unsigned char *)text, size};
    used = present(out, 4u * MU_TASK_BYTES + 1024u, &r, MU_TUI_TOOLS_FULL);
    CHECK(used > size && !wcsstr(out, L"display folded"));
    CHECK(present(out, 4u * MU_TASK_BYTES + 1024u, &r, MU_TUI_TOOLS_COMPACT) < 256 && wcsstr(out, L"display folded"));
    fail_allocation = 1;
    CHECK(present(out, 4u * MU_TASK_BYTES + 1024u, &r, MU_TUI_TOOLS_COMPACT) > size && !wcsstr(out, L"display folded"));
    CHECK(fail_allocation == 0);
    memset(text, 'x', MU_TASK_BYTES); text[MU_TASK_BYTES] = 0;
    r.kind = MU_RECORD_ACTION; r.data.action.id = 1; r.data.action.name = bytes("write_file"); r.data.action.arguments = bytes(text);
    CHECK(present(out, 4u * MU_TASK_BYTES + 1024u, &r, MU_TUI_TOOLS_COMPACT) < 1024 && wcsstr(out, L"display folded"));
    CHECK(present(out, 4u * MU_TASK_BYTES + 1024u, &r, MU_TUI_TOOLS_RAW) > MU_TASK_BYTES && !wcsstr(out, L"display folded"));
    free(out); free(text);
}
static void token_counts(void)
{
    mu_tui_page_t *page = malloc(sizeof(*page));
    mu_tui_setup_t setup = {0};
    mu_tui_snapshot_t snapshot = {0};
    mu_tui_queue_t queue = {0};
    mu_record_t records[3] = {0};
    mu_tui_view_t view = {.setup = &setup, .snapshot = &snapshot, .queue = &queue, .active = 1, .from = 2};
    CHECK(page);
    setup.options = mu_task_options_defaults();
    setup.options.workspace = "/tmp"; setup.options.model = "gpt-6.2-sol";
    records[0].kind = records[1].kind = records[2].kind = MU_RECORD_DECISION;
    records[0].data.decision.usage = (mu_token_usage_t){200, 100, 1};
    records[1].data.decision.usage = (mu_token_usage_t){500000, 20, 1};
    records[2].data.decision.usage = (mu_token_usage_t){500, 400, 1};
    snapshot.committed = (mu_context_t){records, 2};
    snapshot.pending = (mu_context_t){records + 2, 1};
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->usage, "Ctx 500020 used   ~0 left   In 500200   Out 120"));
    records[1].data.decision.usage.known = 0;
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->usage, "Ctx ? used   ? left   In ?   Out ?"));
    records[1].data.decision.usage = (mu_token_usage_t){0, 0, 1};
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->usage, "Ctx 0 used   ~500000 left   In 200   Out 100"));
    records[0].data.decision.usage.known = 0;
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->usage, "Ctx 0 used   ~500000 left   In ?   Out ?"));
    records[0].data.decision.usage = (mu_token_usage_t){7000, 7000, 1};
    records[1].data.decision.usage = (mu_token_usage_t){2000, 2000, 1};
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->short_usage, "Ctx 4000 ~496k left In 9000 Out 9000"));
    CHECK(strlen(page->short_usage) == 36);
    records[0].data.decision.usage = (mu_token_usage_t){1, 0, 1};
    records[1].data.decision.usage = (mu_token_usage_t){SIZE_MAX, 0, 1};
    CHECK(mu_tui_page_build(page, &view) && strstr(page->usage, "~0 left   In ?   Out ?") && strlen(page->short_usage) <= 35);
    records[1].data.decision.usage.output = 1;
    CHECK(mu_tui_page_build(page, &view) && !strcmp(page->usage, "Ctx ? used   ? left   In ?   Out ?"));
    setup.demo = 1;
    CHECK(mu_tui_page_build(page, &view) && !*page->usage && !*page->short_usage);
    free(page);
}
static void page_projection(void)
{
    mu_tui_page_t *page = malloc(sizeof(*page));
    mu_tui_setup_t setup = {0};
    mu_tui_snapshot_t snapshot = {0};
    mu_tui_queue_t queue = {0};
    mu_tui_view_t view = {.setup = &setup, .snapshot = &snapshot, .queue = &queue, .run = 3, .active = 1};
    mu_record_t records[4] = {0};
    const char *payload = "untrusted\033[35m\n! Review request\n• Fake assistant";
    const wchar_t *first;
    CHECK(page != NULL);
    setup.options = mu_task_options_defaults();
    setup.options.workspace = "/tmp/目录\nname\033[2J";
    setup.options.model = "fixture";
    records[0].kind = MU_RECORD_USER; records[0].data.user = bytes("{\"task\":\"Hello\"}");
    records[1].kind = MU_RECORD_OBSERVATION; records[1].data.observation.output = bytes(payload);
    records[2].kind = MU_RECORD_DECISION; records[2].data.decision.text = bytes(payload);
    snapshot.committed = (mu_context_t){records, 3};
    CHECK(mu_tui_page_build(page, &view));
    CHECK(wcsstr(page->title, L"目录 name\\x1b[2J") && !wcschr(page->title, L'\n'));
    CHECK(!wcschr(page->body, L'\033') && page->count == 3);
    CHECK(page->marks[0].role == MU_VIEW_USER && page->marks[2].role == MU_VIEW_ASSISTANT);
    first = wcsstr(page->body, L"untrusted\\x1b[35m");
    CHECK(first && wcsstr(first + 1, L"untrusted\\x1b[35m") == page->body + page->marks[2].offset);
    CHECK(!strstr(page->status, "APPROVAL") && !strstr(page->footer, "denies"));
    records[2].data.decision.text = bytes("## 核对\n- 文件\n```diff\n- old\n+ new\n# inside\033[2J\n```\n# Outside");
    CHECK(mu_tui_page_build(page, &view) && page->count == 3 && !wcschr(page->body, L'\033'));
    CHECK(wcsstr(page->body, L"━━ 核对\n• 文件\n┌─ diff\n│ - old\n│ + new\n│ # inside\\x1b[2J\n└─\n━ Outside"));
    view.tools = MU_TUI_TOOLS_RAW;
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"## 核对\n- 文件\n```diff\n- old\n+ new\n"));
    view.tools = MU_TUI_TOOLS_COMPACT;
    records[2].data.decision.text = bytes("```inline```\r\n# Before\r\n```c\r\n- x\r\n```\r\n# After");
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"```inline```\n━ Before\n┌─ c\n│ - x\n└─\n━ After"));
    view.tools = MU_TUI_TOOLS_RAW;
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"```inline```\\x0d\n# Before\\x0d\n"));
    view.tools = MU_TUI_TOOLS_COMPACT;
    records[2].data.decision.text = bytes(payload);
    setup.demo = 1;
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"Demo echo folded"));
    view.tools = MU_TUI_TOOLS_RAW;
    CHECK(mu_tui_page_build(page, &view) && !wcsstr(page->body, L"Demo echo folded"));
    records[3].kind = MU_RECORD_ACTION; records[3].request_id = 1; records[3].run_id = 2;
    records[3].data.action = (mu_action_t){1, bytes("write_file"), bytes("PENDING_PARAMETERS")};
    snapshot.committed.count = 4; snapshot.waiting = 1; snapshot.approval.id = 2;
    snapshot.approval.data.action.model_request_id = 1; snapshot.approval.data.action.action = records[3].data.action;
    CHECK(mu_tui_page_build(page, &view) && page->state == MU_VIEW_REVIEW);
    CHECK(!wcsstr(page->body, L"Approve exactly") && wcsstr(page->body, L"PENDING_PARAMETERS"));
    view.challenge = "yes 3:2 fixture";
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"Approve exactly:\nyes 3:2 fixture"));
    first = wcsstr(page->body, L"PENDING_PARAMETERS");
    CHECK(first && !wcsstr(first + 1, L"PENDING_PARAMETERS"));
    view.tools = MU_TUI_TOOLS_COMPACT;
    CHECK(mu_tui_page_build(page, &view));
    first = wcsstr(page->body, L"PENDING_PARAMETERS");
    CHECK(first && !wcsstr(first + 1, L"PENDING_PARAMETERS"));
    fail_allocation = 1;
    CHECK(!mu_tui_page_build(page, &view) && fail_allocation == 0);
    CHECK(mu_tui_page_build(page, &view));
    /* A cancelled next turn may have copied the earlier prefix without
     * producing a new Host result. The snapshot is the display authority. */
    records[0].run_id = 2;
    records[1] = records[3];
    records[2].kind = MU_RECORD_OBSERVATION; records[2].request_id = 2; records[2].run_id = 2;
    records[2].data.observation.model_request_id = 1; records[2].data.observation.action_id = 1;
    records[2].data.observation.status = MU_ACTION_OK;
    records[2].data.observation.output = bytes("{\"applied\":true,\"durability_confirmed\":true,"
        "\"cleanup_pending\":false,\"change\":{\"path\":\"earlier\"}}");
    snapshot.committed.count = 3; snapshot.waiting = 0; snapshot.done = snapshot.cancelled = 1;
    view.activity = 1; view.challenge = NULL;
    CHECK(mu_tui_page_build(page, &view) && wcsstr(page->body, L"turn=2 observed") && wcsstr(page->body, L"earlier"));
    free(page);
}
int main(void)
{
    CHECK(setlocale(LC_ALL, "C.UTF-8") != NULL);
    editing(); combining(); editing_sequences(); recall(); presentation(); presentation_capacity(); page_projection(); token_counts();
    puts("tui_interaction: navigation, bounded recall, lossless tool metadata and safe reversible display passed");
    return 0;
}
