#define _XOPEN_SOURCE 700
#include "restricted.h"
#include "terminal.h"
#include <langinfo.h>
#include <locale.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <wctype.h>
#ifdef __APPLE__
#include <xlocale.h>
#endif

typedef struct {
    mu_tui_page_t page;
    mu_tui_editor_t input, paste;
    char encoded[MU_CONTEXT_TASK_CAP + 1u];
} draft_t;

/* This page precedes a submission. There is no conversation, tool
 * transcript, or approval owner to project into its body. */
static void compose(mu_tui_page_t *page, int help)
{
    static const wchar_t intro[] =
        L"One task in a Linux workspace\n"
        L"Describe the change and how to check it.\n\n"
        L"You will review the files and permissions before the task starts.";
    static const wchar_t hints[] =
        L"Editing a restricted task\n"
        L"Arrows move the cursor. Ctrl-J starts a new line.\n"
        L"Ctrl-W deletes a word. Ctrl-U clears the draft.\n"
        L"Enter opens review. Esc cancels the task.";
    const wchar_t *body = help ? hints : intro;
    wcscpy(page->title, L"μ   Restricted task");
    wcscpy(page->body, body);
    page->used = wcslen(body);
    page->marks[0] = (mu_view_mark_t){0, MU_VIEW_TITLE};
    page->count = 1;
    page->state = MU_VIEW_USER;
    strcpy(page->status, "Draft");
    strcpy(page->detail, "Waiting for your review");
    page->placeholder = "Describe a task";
    page->mode = "One task";
}

static int edit(mu_terminal_t *terminal, draft_t *draft, size_t capacity, const volatile sig_atomic_t *cancel)
{
    mu_tui_editor_t *input = &draft->input;
    size_t scroll = 0, height = 0;
    int small = 0, dirty = 1, quiet = 0, pasting = 0, rejected = 0;
    const char *hint = NULL;
    compose(&draft->page, 0);
    if (!mu_terminal_fresh_input(terminal)) return -1;
    while (!*cancel) {
        mu_tui_input_t key;
        /* A resize can be observed before input from the small window.
         * Keep consuming that input under the small-window rules until
         * the queue is quiet. Do not flush cancellation or paste markers. */
        if (dirty && (!small || quiet)) {
            mu_terminal_result_t drawn;
            draft->page.footer = hint ? hint : "Enter review    Esc cancel    Ctrl-J newline    Ctrl-U clear";
            draft->page.short_hint = hint ? NULL : "Enter review    Esc cancel";
            drawn = mu_terminal_draw(terminal, &draft->page, input, 0, &scroll, &height, &small);
            if (drawn != MU_TERMINAL_OK) return drawn == MU_TERMINAL_CANCELLED ? 0 : -1;
            dirty = 0;
        }
        key = mu_terminal_read(terminal);
        if (key.kind == MU_KEY_ERROR) return -1;
        quiet = key.kind == MU_KEY_IDLE;
        if (quiet || key.kind == MU_KEY_NONE) continue;
        if (key.kind == MU_KEY_RESIZE) {
            dirty = 1;
            continue;
        }
        /* Consume paste as one text insertion. Even Enter and control
         * bytes inside the delimiters cannot finish or clear a task. */
        if (pasting) {
            if (key.kind == MU_KEY_PASTE_END) {
                if (rejected || small || !mu_tui_editor_insert(input, draft->paste.text, draft->paste.length))
                    hint = "Paste rejected. Draft unchanged.";
                else
                    hint = "Pasted text. Enter to review.";
                pasting = 0;
                dirty = 1;
            } else if (!rejected) {
                wchar_t ch = key.kind == MU_KEY_ENTER ? L'\n' : key.text;
                if (small || (key.kind != MU_KEY_TEXT && key.kind != MU_KEY_ENTER) ||
                    !mu_tui_editor_insert(&draft->paste, &ch, 1)) rejected = 1;
            }
            continue;
        }
        if (key.kind == MU_KEY_PASTE_BEGIN) {
            memset(&draft->paste, 0, sizeof(draft->paste));
            pasting = 1;
            rejected = small;
            continue;
        }
        if (key.kind == MU_KEY_ESCAPE || (key.kind == MU_KEY_TEXT && (key.text == 3 || key.text == 4))) return 0;
        if (small) continue;
        dirty = 1;
        hint = NULL;
        if (key.kind == MU_KEY_ENTER) {
            size_t i = 0;
            while (i < input->length && iswspace((wint_t)input->text[i])) ++i;
            if (i == input->length) hint = "Enter a task before continuing.";
            else if (!wcscmp(input->text, L"/help")) {
                compose(&draft->page, 1);
                memset(input, 0, sizeof(*input));
            } else if (input->bytes >= capacity) hint = "Shorten the task before continuing.";
            else return mu_tui_editor_utf8(input, draft->encoded) ? 1 : -1;
        } else if (!mu_tui_editor_key(input, key)) hint = "Unsupported input or task too long.";
    }
    return 0;
}

int mu_tui_restricted_draft(const char *initial, char *text, size_t capacity,
                            const volatile sig_atomic_t *cancel, const char **error)
{
    const char *encoding;
    mu_terminal_t *terminal;
    draft_t *draft = NULL;
    locale_t locale, prior;
    int result = -1;
    *error = "Invalid restricted task editor arguments";
    if (!text || capacity < 2 || !cancel) return -1;
    *error = NULL;
    if (*cancel) return 0;
    *error = "Restricted task editor requires a UTF-8 locale";
    locale = newlocale(LC_CTYPE_MASK, "", (locale_t)0);
    if (!locale) return -1;
    prior = uselocale(locale);
    if (!prior) goto done;
    encoding = nl_langinfo(CODESET);
    if (strcasecmp(encoding, "UTF-8") && strcasecmp(encoding, "UTF8")) goto done;
    *error = "Cannot initialize restricted task draft";
    draft = calloc(1, sizeof(*draft));
    if (!draft || (initial && !mu_tui_editor_set(&draft->input, initial))) goto done;
    terminal = mu_terminal_open(cancel, error);
    if (!terminal) {
        if (!*error) result = 0;
        goto done;
    }
    result = edit(terminal, draft, capacity, cancel);
    if (result < 0) *error = "Cannot read or display restricted task";
    if (!mu_terminal_close(terminal)) {
        *error = "Cannot restore terminal after restricted task";
        result = -1;
    }
done:
    if (prior && !uselocale(prior)) {
        *error = "Cannot restore locale after restricted task";
        result = -1;
    } else freelocale(locale);
    if (result == 1 && *cancel) result = 0;
    if (result == 1) memcpy(text, draft->encoded, draft->input.bytes + 1);
    free(draft);
    return result;
}
