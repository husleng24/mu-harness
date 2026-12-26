#define _XOPEN_SOURCE 700
#include "terminal.h"
#include "workspace/snapshot.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

#define MAX_ROWS 256u
#define MAX_COLS 512u
#define MAX_CELLS 32768u
/* Each row needs position (10), at most one SGR (7), reset (4) and EL (3).
 * Only the editor may carry additional zero-column bytes. */
#define FRAME_BYTES (MAX_CELLS * 4u + MAX_ROWS * 32u + 64u + MU_CONTEXT_TASK_CAP)
#define GUTTER 3
typedef struct { mu_view_role_t role; int end; } emphasis_t;
struct mu_terminal {
    struct termios saved, raw;
    int in_flags, out_flags, termios_saved, modes, rows, cols, valid, cursor_row, cursor_col;
    const volatile sig_atomic_t *cancel;
    mu_tui_decoder_t input;
    uint64_t partial_since;
    wchar_t previous[MAX_CELLS], cells[MAX_CELLS];
    size_t marked_line[MAX_ROWS], last_marked_line[MAX_ROWS];
    emphasis_t style[MAX_ROWS], last_style[MAX_ROWS];
    int color;
    char frame[FRAME_BYTES];
    size_t size;
};
static int dimensions(mu_terminal_t *t)
{
    struct winsize size;
    if (ioctl(STDIN_FILENO, TIOCGWINSZ, &size) != 0 || size.ws_row == 0 || size.ws_col == 0 ||
        size.ws_row > MAX_ROWS || size.ws_col > MAX_COLS || size.ws_row > MAX_CELLS / size.ws_col) return 0;
    if (t->rows != size.ws_row || t->cols != size.ws_col) t->valid = 0;
    t->rows = size.ws_row; t->cols = size.ws_col; return 1;
}
static mu_terminal_result_t emit(mu_terminal_t *t, const char *text, int closing)
{
    uint64_t now = mu_posix_now_ms(), budget = closing ? 250u : 500u;
    mu_posix_result_t result;
    if (now > UINT64_MAX - budget) return MU_TERMINAL_ERROR;
    result = mu_posix_notice(stdout, text, now + budget, closing ? NULL : t->cancel);
    if (result == MU_POSIX_CANCELLED) return MU_TERMINAL_CANCELLED;
    return result == MU_POSIX_OK ? MU_TERMINAL_OK : MU_TERMINAL_ERROR;
}
int mu_terminal_close(mu_terminal_t *t)
{
    int ok = 1;
    if (t == NULL) return 1;
    /* Mode restoration is best effort, never a prerequisite for restoring the
     * kernel TTY state. In particular TCOOFF must not hold this owner forever. */
    if (t->modes && emit(t, t->color ? "\033[0m\033[?2004l\033[?25h\033[?1049l" : "\033[?2004l\033[?25h\033[?1049l", 1) != MU_TERMINAL_OK) ok = 0;
    if (t->termios_saved && tcsetattr(STDIN_FILENO, TCSANOW, &t->saved) != 0) ok = 0;
    if (t->in_flags >= 0 && fcntl(STDIN_FILENO, F_SETFL, t->in_flags) != 0) ok = 0;
    if (t->out_flags >= 0 && fcntl(STDOUT_FILENO, F_SETFL, t->out_flags) != 0) ok = 0;
    free(t); return ok;
}
mu_terminal_t *mu_terminal_open(const volatile sig_atomic_t *cancel, const char **error)
{
    static const char *const profiles[] = {"xterm-kitty", "xterm", "xterm-256color", "screen", "screen-256color", "tmux", "tmux-256color"};
    struct stat input, output;
    struct termios raw;
    mu_terminal_t *t;
    mu_terminal_result_t result;
    size_t i;
    const char *name = getenv("TERM");
    *error = "TUI requires stdin/stdout on the same foreground TTY";
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO) || tcgetpgrp(STDIN_FILENO) != getpgrp() ||
        fstat(STDIN_FILENO, &input) != 0 || fstat(STDOUT_FILENO, &output) != 0 ||
        input.st_rdev != output.st_rdev || input.st_ino != output.st_ino) return NULL;
    *error = "TUI requires a supported TERM: xterm, screen, tmux (optional -256color), xterm-kitty";
    if (name == NULL) return NULL;
    for (i = 0; i < sizeof(profiles) / sizeof(profiles[0]); ++i) if (strcmp(name, profiles[i]) == 0) break;
    if (i == sizeof(profiles) / sizeof(profiles[0])) return NULL;
    *error = "Cannot initialize bounded VT terminal (including unsupported dimensions)";
    t = calloc(1, sizeof(*t));
    if (t == NULL) return NULL;
    t->in_flags = t->out_flags = -1; t->cancel = cancel;
    name = getenv("NO_COLOR"); t->color = name == NULL || name[0] == 0;
    if (tcgetattr(STDIN_FILENO, &t->saved) != 0 || !dimensions(t)) goto failed;
    t->termios_saved = 1; raw = t->saved;
    raw.c_iflag &= (tcflag_t)~(IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON);
    raw.c_oflag &= (tcflag_t)~OPOST;
    raw.c_lflag &= (tcflag_t)~(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
    raw.c_cflag = (raw.c_cflag & (tcflag_t)~(CSIZE | PARENB)) | CS8;
    raw.c_cc[VMIN] = 1; raw.c_cc[VTIME] = 0;
    t->in_flags = fcntl(STDIN_FILENO, F_GETFL); t->out_flags = fcntl(STDOUT_FILENO, F_GETFL);
    if (t->in_flags < 0 || t->out_flags < 0 ||
        fcntl(STDIN_FILENO, F_SETFL, t->in_flags | O_NONBLOCK) != 0 ||
        fcntl(STDOUT_FILENO, F_SETFL, t->out_flags | O_NONBLOCK) != 0 ||
        tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) goto failed;
    t->raw = raw; t->modes = 1;
    result = emit(t, "\033[?1049h\033[?2004h\033[?25h", 0);
    if (result != MU_TERMINAL_OK) {
        if (result == MU_TERMINAL_CANCELLED) *error = NULL;
        goto failed;
    }
    *error = NULL; return t;
failed:
    if (!mu_terminal_close(t)) *error = "Terminal initialization and restoration failed";
    return NULL;
}
mu_terminal_result_t mu_terminal_request_png(mu_terminal_t *t, const char *id)
{
    char request[80];
    if (strspn(id, "0123456789abcdef") != 16 || id[16]) return MU_TERMINAL_ERROR;
    (void)snprintf(request, sizeof(request), "\033]5522;type=read:id=%s;aW1hZ2UvcG5n\033\\", id);
    return emit(t, request, 0);
}
char *mu_terminal_osc(mu_terminal_t *t) { return t->input.osc; }
mu_tui_input_t mu_terminal_read(mu_terminal_t *t)
{
    unsigned char bytes[32];
    struct pollfd fd = {STDIN_FILENO, POLLIN, 0};
    mu_tui_input_t event = {MU_KEY_NONE, 0};
    uint64_t now;
    size_t room;
    ssize_t got;
    int rows = t->rows, cols = t->cols, ready, expired;
    if (!dimensions(t)) goto failed;
    if (rows != t->rows || cols != t->cols) { event.kind = MU_KEY_RESIZE; return event; }
    now = mu_posix_now_ms();
    if (now == UINT64_MAX) goto failed;
    expired = t->partial_since != 0 && now - t->partial_since >=
        (!t->input.osc_used && t->input.used == 1 && t->input.bytes[0] == 27 ? 25u : 1000u);
    if (mu_tui_input_take(&t->input, expired, &event)) { t->partial_since = 0; return event; }
    if ((t->input.used || t->input.osc_used) && t->partial_since == 0) t->partial_since = now;
    ready = poll(&fd, 1, 25);
    if (ready < 0 && errno == EINTR) return event;
    if (ready < 0 || (ready > 0 && (fd.revents & (POLLHUP | POLLERR | POLLNVAL)))) goto failed;
    if (ready == 0) {
        /* A resize can occur during the quiet poll without interrupting it.
         * Repaint before admitting work based on the previous window size. */
        if (!dimensions(t)) goto failed;
        if (rows != t->rows || cols != t->cols) event.kind = MU_KEY_RESIZE;
        else if (!t->input.osc_used && t->input.used == 0 && !t->input.escape_tail) event.kind = MU_KEY_IDLE;
        return event;
    }
    room = mu_tui_input_room(&t->input);
    if (room == 0) goto failed;
    if (room > sizeof(bytes)) room = sizeof(bytes);
    got = read(STDIN_FILENO, bytes, room);
    if (got < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) return event;
    if (got <= 0 || !mu_tui_input_feed(&t->input, bytes, (size_t)got)) goto failed;
    if (mu_tui_input_take(&t->input, 0, &event)) t->partial_since = 0;
    return event;
failed:
    event.kind = MU_KEY_ERROR; return event;
}
static int append(mu_terminal_t *t, const char *bytes, size_t size)
{
    if (size >= sizeof(t->frame) - t->size) return 0;
    memcpy(t->frame + t->size, bytes, size); t->size += size; t->frame[t->size] = 0; return 1;
}
static int position(mu_terminal_t *t, int row, int col)
{
    char sequence[32];
    int n = snprintf(sequence, sizeof(sequence), "\033[%d;%dH", row + 1, col + 1);
    return n > 0 && (size_t)n < sizeof(sequence) && append(t, sequence, (size_t)n);
}
static const char *emphasis(mu_view_role_t role)
{
    switch (role) {
    case MU_VIEW_USER: return "\033[1;36m";
    case MU_VIEW_ASSISTANT: case MU_VIEW_TITLE: return "\033[1m";
    case MU_VIEW_REQUEST: case MU_VIEW_QUEUED: return "\033[36m";
    case MU_VIEW_REVIEW: return "\033[1;33m";
    case MU_VIEW_OK: return "\033[32m";
    case MU_VIEW_ERROR: return "\033[1;31m";
    case MU_VIEW_MUTED: return "\033[2m";
    case MU_VIEW_PLAIN: return "";
    }
    return "";
}
static int put_scalar(mu_terminal_t *t, wchar_t ch)
{
    char bytes[MB_LEN_MAX];
    mbstate_t state = {0};
    size_t n = wcrtomb(bytes, ch, &state);
    return n != (size_t)-1 && n <= 4 && append(t, bytes, n);
}
static mu_terminal_result_t present(mu_terminal_t *t, const mu_tui_editor_t *editor, int cursor_row, int cursor_col)
{
    int row, col, end;
    mu_terminal_result_t result;
    t->size = 0; t->frame[0] = 0;
    if (!t->valid && !append(t, "\033[2J", 4)) return 0;
    for (row = 0; row < t->rows; ++row) {
        size_t start = (size_t)row * (size_t)t->cols;
        size_t source = t->marked_line[row];
        const char *sgr = t->color ? emphasis(t->style[row].role) : "";
        int reset = *sgr != 0;
        /* Cell equality misses edits to an accent alone. Repaint these few
         * editor rows, including the frame that removes the last accent. */
        if (t->valid && !source && !t->last_marked_line[row] &&
            t->style[row].role == t->last_style[row].role && t->style[row].end == t->last_style[row].end &&
            memcmp(t->cells + start, t->previous + start, (size_t)t->cols * sizeof(wchar_t)) == 0) continue;
        if (!position(t, row, 0) || (reset && !append(t, sgr, strlen(sgr)))) return 0;
        for (end = t->cols; end > 0 && t->cells[start + (size_t)end - 1] == L' '; --end) {}
        for (col = 0; col < end; ++col) {
            wchar_t ch = t->cells[start + (size_t)col];
            if (ch == 0) continue; /* The preceding full-width scalar owns this cell. */
            if (reset && col >= t->style[row].end) {
                if (!append(t, "\033[0m", 4)) return 0;
                reset = 0;
            }
            if (!put_scalar(t, ch)) return 0;
            if (source && col >= GUTTER) {
                size_t next = mu_tui_editor_next(editor, source - 1);
                while (source < next) if (!put_scalar(t, editor->text[source++])) return 0;
                source = next + 1;
            }
        }
        if ((reset && !append(t, "\033[0m", 4)) || !append(t, "\033[K", 3)) return 0;
    }
    if (t->size == 0 && t->valid && t->cursor_row == cursor_row && t->cursor_col == cursor_col) return 1;
    if (!position(t, cursor_row, cursor_col)) return MU_TERMINAL_ERROR;
    result = emit(t, t->frame, 0);
    if (result != MU_TERMINAL_OK) return result;
    t->cursor_row = cursor_row; t->cursor_col = cursor_col;
    /* A partial write never becomes the reference for the next diff. The caller
     * cancels on failure rather than continuing with an unknown physical screen. */
    memcpy(t->previous, t->cells, (size_t)t->rows * (size_t)t->cols * sizeof(wchar_t));
    memcpy(t->last_style, t->style, sizeof(t->style));
    memcpy(t->last_marked_line, t->marked_line, sizeof(t->marked_line));
    t->valid = 1; return 1;
}
static wchar_t *line_at(mu_terminal_t *t, int row)
{
    return t->cells + (size_t)row * (size_t)t->cols;
}
/* Only single-line chrome may be abbreviated. Transcript and input always
 * wrap, including complete approval text on narrow terminals. */
static void ascii(mu_terminal_t *t, int row, int col, int end, const char *text)
{
    wchar_t *line = line_at(t, row);
    if (end <= col) return;
    while (col < end && *text) line[col++] = (unsigned char)*text++;
    if (*text) line[end - 1] = L'…';
}
static void status(mu_terminal_t *t, const mu_tui_page_t *p, int row)
{
    const char *hint = p->footer;
    int end = t->cols - 1;
    if (*p->queued) {
        int start = end - (int)strlen(p->queued);
        ascii(t, row, start, end, p->queued);
        end = start - 2;
    }
    ascii(t, row, 1, end, p->status);
    if (*p->detail && 4 + strlen(p->status) + strlen(p->detail) <= (size_t)end)
        ascii(t, row, 4 + (int)strlen(p->status), end, p->detail);
    t->style[row] = (emphasis_t){p->state, t->cols};
    if (p->short_hint && strlen(hint) > (size_t)t->cols - 2) hint = p->short_hint;
    ascii(t, t->rows - 1, 1, t->cols - 1, hint);
    t->style[t->rows - 1] = (emphasis_t){MU_VIEW_MUTED, t->cols};
}
static int wide(wchar_t *line, int col, int end, const wchar_t *text)
{
    while (*text && col < end) {
        int width = wcwidth(*text);
        if (width <= 0 || col + width + (text[1] ? 1 : 0) > end) { line[col] = L'…'; break; }
        line[col++] = *text++;
        if (width == 2) line[col++] = 0;
    }
    return col;
}
static void header(mu_terminal_t *t, const mu_tui_page_t *p, size_t start, size_t total, size_t height)
{
    char right[80];
    const wchar_t *text = p->title;
    int col = 1, end;
    wchar_t *line = line_at(t, 0);
    if (t->cols < 60) {
        if (total > height) (void)snprintf(right, sizeof(right), "%zu/%zu", start + height, total);
        else (void)snprintf(right, sizeof(right), "/help");
    } else if (total > height) (void)snprintf(right, sizeof(right), "%zu/%zu   %s", start + height, total, p->mode);
    else (void)snprintf(right, sizeof(right), "%s   /help", p->mode);
    end = t->cols - (int)strlen(right) - 3;
    if (end < 3) end = 3;
    ascii(t, 0, end + 2, t->cols - 1, right);
    if (p->model) {
        /* Keep the applied level visible even for long custom model IDs.
         * The workspace can yield space; /status always has the full ID. */
        int model = (int)strlen(p->model), level = (int)strlen(p->level);
        if (col + model + level + 8 <= end) {
            line[col] = L'μ'; col += 3;
        }
        if (col + model + level + 3 > end) model = end - col - level - 3;
        ascii(t, 0, col, col + model, p->model); col += model;
        line[col + 1] = L'·'; col += 3;
        ascii(t, 0, col, end, p->level); col += level;
        if (col + 5 <= end) { line[col + 1] = L'·'; col += 3; }
        else text = L"";
    }
    col = wide(line, col, end, text);
    t->style[0] = (emphasis_t){MU_VIEW_USER, col};
}
static void rule(mu_terminal_t *t, int row, wchar_t edge)
{
    int i;
    wchar_t *line = line_at(t, row);
    for (i = 1; i < t->cols - 1; ++i) line[i] = L'─';
    if (edge) line[1] = edge;
    t->style[row] = (emphasis_t){MU_VIEW_MUTED, t->cols};
}
/* Slash suggestions overlay the transcript; modal pickers get the whole
 * viewport and park the caret next to the current highlight. */
static int choice_menu(mu_terminal_t *t, const mu_tui_menu_t *menu, int height, int *cursor)
{
    char label[192];
    int paths = menu->kind == MU_MENU_PATHS;
    const char *title = paths ? "Paths" : menu->kind == MU_MENU_LOGIN ? "Sign in to Codex" :
        menu->kind == MU_MENU_MODELS ? "Model" : menu->kind == MU_MENU_LEVELS ? "Thinking" : "Commands";
    size_t first, visible, i, longest = 0;
    int top, heading = 0;
    if (!menu->count) return 0;
    visible = (size_t)(height - 2);
    if (!mu_tui_modal(menu->kind) && visible > 6) visible = 6;
    if (visible > menu->count) visible = menu->count;
    first = menu->selected > visible / 2 ? menu->selected - visible / 2 : 0;
    if (first > menu->count - visible) first = menu->count - visible;
    top = height - (int)visible;
    if (menu->tabs) heading = snprintf(label, sizeof(label), " %s   %s   %zu/%zu ", title, menu->tabs,
        menu->selected + 1, menu->count);
    if (heading <= 0 || heading > t->cols - GUTTER || (size_t)heading >= sizeof(label))
        (void)snprintf(label, sizeof(label), " %s%s%s   %zu/%zu ", title, menu->subject ? (paths ? " " : "   ") : "",
            menu->subject ? menu->subject : "", menu->selected + 1, menu->count);
    rule(t, top, 0);
    ascii(t, top, GUTTER - 1, t->cols - 1, label);
    for (i = 0; !paths && i < menu->count; ++i) {
        size_t length = strlen(menu->items[i].text);
        /* A long custom ID must not push every other hint off screen. */
        if (length > longest && length + GUTTER + 3 + strlen(menu->items[i].hint) < (size_t)t->cols) longest = length;
    }
    for (i = first; i < first + visible; ++i) {
        int row = top + 1 + (int)(i - first);
        size_t length = strlen(menu->items[i].text);
        int hint = GUTTER + (int)(length > longest ? length : longest) + 3;
        if (paths) {
            /* Menu text escapes zero-width marks even when the editor can
             * insert the original name. Use the display expansion bound. */
            wchar_t text[4u * MU_WORKSPACE_PATH_CAP];
            wchar_t *line = line_at(t, row);
            size_t used = 0, begin = 0;
            int col = GUTTER, width;
            mu_bytes_t bytes = {(const unsigned char *)menu->items[i].text, length};
            if (!mu_tui_text(text, sizeof(text) / sizeof(*text), &used, bytes)) return -1;
            /* The beginning often just repeats the typed prefix. */
            width = wcswidth(text, used);
            if (width > t->cols - 1 - col) {
                line[col++] = L'…';
                while (width > t->cols - 1 - col) width -= wcwidth(text[begin++]);
            }
            (void)wide(line, col, t->cols - 1, text + begin);
        } else {
            ascii(t, row, GUTTER, t->cols - 1, menu->items[i].text);
            ascii(t, row, hint, t->cols - 1, menu->items[i].hint);
        }
        if (i + 1 == menu->current) line_at(t, row)[0] = L'*';
        if (i == menu->selected) {
            if (cursor) *cursor = row;
            line_at(t, row)[1] = L'▸';
            t->style[row] = (emphasis_t){MU_VIEW_USER, t->cols};
        }
    }
    return (int)visible + 1;
}
static void marker(mu_terminal_t *t, int row, mu_view_role_t role)
{
    wchar_t symbol = L' ';
    int end = t->cols;
    switch (role) {
    case MU_VIEW_USER: symbol = L'›'; break;
    case MU_VIEW_ASSISTANT: symbol = L'•'; end = GUTTER; break;
    case MU_VIEW_REQUEST: symbol = L'→'; break;
    case MU_VIEW_QUEUED: symbol = L'↳'; end = GUTTER; break;
    case MU_VIEW_OK: symbol = L'✓'; break;
    case MU_VIEW_ERROR: case MU_VIEW_REVIEW: symbol = L'!'; break;
    default: break;
    }
    line_at(t, row)[1] = symbol;
    t->style[row] = (emphasis_t){role, end};
}
/* Layout and paint share wrapping, including wide-cell continuations. Text is
 * already sanitized; only LF and tab need special layout treatment here. */
typedef struct { size_t line; int col; } caret_t;
static size_t layout(mu_terminal_t *t, const mu_tui_page_t *p, const mu_tui_editor_t *editor,
    size_t start, int height, int row, caret_t *caret)
{
    const wchar_t *text = editor ? editor->text : p->body;
    size_t length = editor ? editor->length : p->used;
    size_t i, line = 0, mark = 0, first = 0;
    int col = 0, width = t->cols - GUTTER - 1;
    for (i = 0; i <= length; ++i) {
        int cells = i == length || text[i] == L'\n' ? 0 : text[i] == L'\t' ? 1 : wcwidth(text[i]);
        if (cells < 1 && i != length && text[i] != L'\n') return 0;
        /* The reserved last column fits an end-of-line caret. Only an
         * actual next glyph wraps; LF already advances the line itself. */
        if (col + cells > width) { ++line; col = 0; }
        if (editor && i == editor->cursor) *caret = (caret_t){line, col + GUTTER};
        if (i == length) break;
        if (height && !editor && mark < p->count && i == p->marks[mark].offset) {
            if (line >= start && line - start < (size_t)height)
                marker(t, row + (int)(line - start), p->marks[mark].role);
            ++mark;
        }
        if (text[i] == L'\n') { ++line; col = 0; continue; }
        if (!col) first = i;
        if (line >= start && line - start < (size_t)height) {
            wchar_t *at = line_at(t, row + (int)(line - start)) + GUTTER + col;
            *at = text[i] == L'\t' ? L' ' : text[i];
            if (cells == 2) at[1] = 0;
        }
        if (editor) {
            size_t next = mu_tui_editor_next(editor, i);
            /* Store a one-based source offset only for visible rows whose
             * marks cannot be represented in the column grid. */
            if (next > i + 1 && line >= start && line - start < (size_t)height)
                t->marked_line[(size_t)row + line - start] = first + 1;
            i = next - 1;
        }
        col += cells;
    }
    return !editor && length && text[length - 1] == L'\n' ? line : line + 1;
}
mu_terminal_result_t mu_terminal_draw(mu_terminal_t *t, const mu_tui_page_t *p,
    const mu_tui_editor_t *editor, int follow, size_t *scroll, size_t *page, int *small)
{
    int rows, cols, body_height, edit_row, height, review = p->state == MU_VIEW_REVIEW;
    size_t total, lines, edit_start, i;
    caret_t caret = {0};
    if (!dimensions(t)) return 0;
    rows = t->rows; cols = t->cols;
    *small = rows < 10 || cols < 40;
    for (i = 0; i < (size_t)rows * (size_t)cols; ++i) t->cells[i] = L' ';
    memset(t->style, 0, sizeof(t->style));
    memset(t->marked_line, 0, sizeof(t->marked_line));
    if (*small) {
        ascii(t, 0, 0, cols - 1, "Window too small: resize; Esc cancels, Ctrl-D exits");
        return present(t, editor, 0, 0);
    }
    if (mu_tui_modal(p->menu.kind)) {
        /* There is no free-form input while choosing an option. */
        int visible = p->menu.count > (size_t)(rows - 6) ? rows - 6 : (int)p->menu.count;
        int bottom = p->menu.kind == MU_MENU_MODELS ? visible + 2 : (rows + visible) / 2 - 1;
        int selected = 0;
        (void)choice_menu(t, &p->menu, bottom, &selected);
        status(t, p, bottom + 2);
        return present(t, editor, selected, 2);
    }
    lines = layout(t, p, editor, 0, 0, 0, &caret);
    total = layout(t, p, NULL, 0, 0, 0, NULL);
    if (!lines || !total) return MU_TERMINAL_ERROR;
    height = lines > 4 ? 4 : (int)lines;
    if (height > rows - 9) height = rows - 9;
    edit_start = caret.line >= (size_t)height ? caret.line + 1 - (size_t)height : 0;
    edit_row = rows - height - 2;
    body_height = edit_row - 3; *page = (size_t)body_height;
    if (follow || *scroll > (total > *page ? total - *page : 0)) *scroll = total > *page ? total - *page : 0;
    header(t, p, *scroll, total, *page);
    {
        int height_used = choice_menu(t, &p->menu, body_height, NULL);
        if (height_used < 0) return MU_TERMINAL_ERROR;
        body_height -= height_used;
    }
    if (!layout(t, p, NULL, *scroll, body_height, 1, NULL) ||
        !layout(t, p, editor, edit_start, height, edit_row, &caret)) return MU_TERMINAL_ERROR;
    status(t, p, edit_row - 2);
    rule(t, edit_row - 1, edit_start ? L'↑' : 0);
    rule(t, rows - 2, lines > edit_start + (size_t)height ? L'↓' : 0);
    if (*p->usage) {
        size_t room = (size_t)cols - GUTTER - 1;
        const char *usage = strlen(p->usage) <= room ? p->usage : p->short_usage;
        wchar_t *line = line_at(t, rows - 2);
        if (strlen(usage) > room) return MU_TERMINAL_ERROR;
        line[GUTTER - 1] = L' ';
        ascii(t, rows - 2, GUTTER, cols - 1, usage);
        line[GUTTER + strlen(usage)] = L' ';
    }
    line_at(t, edit_row)[1] = review ? L'!' : L'›';
    if (editor->length == 0) ascii(t, edit_row, GUTTER, cols - 1, p->placeholder);
    t->style[edit_row] = (emphasis_t){review ? MU_VIEW_REVIEW : editor->length ? MU_VIEW_USER : MU_VIEW_MUTED,
        editor->length ? GUTTER : cols};
    return present(t, editor, edit_row + (int)(caret.line - edit_start), caret.col);
}
int mu_terminal_fresh_input(mu_terminal_t *t)
{
    if (tcflush(STDIN_FILENO, TCIFLUSH) != 0) return 0;
    memset(&t->input, 0, sizeof(t->input)); t->partial_since = 0; return 1;
}
mu_terminal_result_t mu_terminal_begin_prompt(mu_terminal_t *t)
{
    /* Keep echo off throughout, including before the browser starts listening.
     * The line discipline owns Enter and Ctrl-C only while the UI is paused. */
    struct termios line = t->raw;
    line.c_lflag |= ICANON | ISIG;
    line.c_iflag |= ICRNL;
    line.c_oflag = OPOST | ONLCR;
    line.c_cc[VINTR] = 3;
    line.c_cc[VQUIT] = _POSIX_VDISABLE; /* Do not expose a core-dump shortcut. */
    if (tcgetpgrp(STDIN_FILENO) != getpgrp() || tcsetattr(STDIN_FILENO, TCSANOW, &line) != 0 ||
        !mu_terminal_fresh_input(t)) return MU_TERMINAL_ERROR;
    return emit(t, "\033[?2004l\033[2J\033[1;1HPlease wait...   Ctrl-C cancels\n\n", 0);
}
mu_terminal_result_t mu_terminal_end_prompt(mu_terminal_t *t)
{
    /* A callback may win the race with a pasted line. Flush pending bytes
     * even if restoring raw mode failed and only close is possible. */
    int restored = tcsetattr(STDIN_FILENO, TCSANOW, &t->raw) == 0;
    t->valid = 0;
    if (!mu_terminal_fresh_input(t) || !restored) return MU_TERMINAL_ERROR;
    return emit(t, "\033[?2004h", 0);
}
