#define _XOPEN_SOURCE 700
#include "terminal.h"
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
#define FRAME_BYTES (MAX_CELLS * 4u + MAX_ROWS * 32u + 64u)
struct mu_terminal {
    struct termios saved;
    int in_flags, out_flags, termios_saved, modes, rows, cols, valid, cursor_row, cursor_col;
    const volatile sig_atomic_t *cancel;
    mu_tui_decoder_t input;
    uint64_t partial_since;
    wchar_t previous[MAX_CELLS], cells[MAX_CELLS];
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
    if (t->modes && emit(t, "\033[?2004l\033[?25h\033[?1049l", 1) != MU_TERMINAL_OK) ok = 0;
    if (t->termios_saved && tcsetattr(STDIN_FILENO, TCSANOW, &t->saved) != 0) ok = 0;
    if (t->in_flags >= 0 && fcntl(STDIN_FILENO, F_SETFL, t->in_flags) != 0) ok = 0;
    if (t->out_flags >= 0 && fcntl(STDOUT_FILENO, F_SETFL, t->out_flags) != 0) ok = 0;
    free(t); return ok;
}
mu_terminal_t *mu_terminal_open(const volatile sig_atomic_t *cancel, const char **error)
{
    static const char *const profiles[] = {"xterm", "xterm-256color", "screen", "screen-256color", "tmux", "tmux-256color"};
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
    *error = "TUI requires a supported TERM: xterm, screen, tmux (optional -256color)";
    if (name == NULL) return NULL;
    for (i = 0; i < sizeof(profiles) / sizeof(profiles[0]); ++i) if (strcmp(name, profiles[i]) == 0) break;
    if (i == sizeof(profiles) / sizeof(profiles[0])) return NULL;
    *error = "Cannot initialize bounded VT terminal (including unsupported dimensions)";
    t = calloc(1, sizeof(*t));
    if (t == NULL) return NULL;
    t->in_flags = t->out_flags = -1; t->cancel = cancel;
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
    t->modes = 1;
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
        (t->input.used == 1 && t->input.bytes[0] == 27 ? 25u : 1000u);
    if (mu_tui_input_take(&t->input, expired, &event)) { t->partial_since = 0; return event; }
    if (t->input.used != 0 && t->partial_since == 0) t->partial_since = now;
    ready = poll(&fd, 1, 25);
    if (ready < 0 && errno == EINTR) return event;
    if (ready < 0 || (ready > 0 && (fd.revents & (POLLHUP | POLLERR | POLLNVAL)))) goto failed;
    if (ready == 0) return event;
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
static mu_terminal_result_t present(mu_terminal_t *t, int cursor_row, int cursor_col)
{
    int row, col, end;
    mu_terminal_result_t result;
    t->size = 0; t->frame[0] = 0;
    if (!t->valid && !append(t, "\033[2J", 4)) return 0;
    for (row = 0; row < t->rows; ++row) {
        size_t start = (size_t)row * (size_t)t->cols;
        if (t->valid && memcmp(t->cells + start, t->previous + start, (size_t)t->cols * sizeof(wchar_t)) == 0) continue;
        if (!position(t, row, 0)) return 0;
        for (end = t->cols; end > 0 && t->cells[start + (size_t)end - 1] == L' '; --end) {}
        for (col = 0; col < end; ++col) {
            char bytes[MB_LEN_MAX];
            mbstate_t state = {0};
            wchar_t ch = t->cells[start + (size_t)col];
            size_t n;
            if (ch == 0) continue; /* The preceding full-width scalar owns this cell. */
            n = wcrtomb(bytes, ch, &state);
            if (n == (size_t)-1 || n > 4 || !append(t, bytes, n)) return 0;
        }
        if (!append(t, "\033[K", 3)) return 0;
    }
    if (t->size == 0 && t->valid && t->cursor_row == cursor_row && t->cursor_col == cursor_col) return 1;
    if (!position(t, cursor_row, cursor_col)) return MU_TERMINAL_ERROR;
    result = emit(t, t->frame, 0);
    if (result != MU_TERMINAL_OK) return result;
    t->cursor_row = cursor_row; t->cursor_col = cursor_col;
    /* A partial write never becomes the reference for the next diff. The caller
     * cancels on failure rather than continuing with an unknown physical screen. */
    memcpy(t->previous, t->cells, (size_t)t->rows * (size_t)t->cols * sizeof(wchar_t));
    t->valid = 1; return 1;
}
static void ascii(mu_terminal_t *t, int row, const char *text)
{
    int col;
    for (col = 0; col < t->cols - 1 && text[col] != 0; ++col)
        t->cells[(size_t)row * (size_t)t->cols + (size_t)col] = (unsigned char)text[col];
}
/* Layout and paint share wrapping, including wide-cell continuations. Text is
 * already sanitized; only LF and tab need special layout treatment here. */
static size_t layout(mu_terminal_t *t, const wchar_t *text, size_t length, int width,
    size_t start, int height, int row, int paint, size_t cursor, size_t *cursor_line, int *cursor_col)
{
    size_t i, line = 0;
    int col = 0;
    for (i = 0; i <= length; ++i) {
        int cells = i == length || text[i] == L'\n' ? 0 : text[i] == L'\t' ? 1 : wcwidth(text[i]);
        if (cells < 1 && i != length && text[i] != L'\n') return 0;
        if (col >= width || col + cells > width) { ++line; col = 0; }
        if (i == cursor) { *cursor_line = line; *cursor_col = col; }
        if (i == length) break;
        if (text[i] == L'\n') { ++line; col = 0; continue; }
        if (paint && line >= start && line - start < (size_t)height) {
            size_t at = (size_t)(row + (int)(line - start)) * (size_t)t->cols + (size_t)col;
            t->cells[at] = text[i] == L'\t' ? L' ' : text[i];
            if (cells == 2) t->cells[at + 1] = 0;
        }
        col += cells;
    }
    return line + 1;
}
mu_terminal_result_t mu_terminal_draw(mu_terminal_t *t, const wchar_t *body, size_t length,
    const mu_tui_editor_t *editor, const char *status, const char *footer,
    int follow, size_t *scroll, size_t *page, int *small)
{
    int rows, cols, cursor_col = 0, body_height, edit_row;
    size_t total, cursor_line = 0, ignored = 0, edit_start, i;
    if (!dimensions(t)) return 0;
    rows = t->rows; cols = t->cols;
    *small = rows < 10 || cols < 40;
    for (i = 0; i < (size_t)rows * (size_t)cols; ++i) t->cells[i] = L' ';
    if (*small) {
        ascii(t, 0, "Window too small: resize; Esc cancels, Ctrl-D exits");
        return present(t, 0, 0);
    }
    body_height = rows - 8; edit_row = rows - 5; *page = (size_t)body_height;
    ascii(t, 0, "mu | bounded conversation | /help | Tab completes commands");
    ascii(t, rows - 7, status); ascii(t, rows - 6, "--- input / authorization ---"); ascii(t, rows - 1, footer);
    total = layout(t, body, length, cols - 1, 0, 0, 0, 0, (size_t)-1, &ignored, &cursor_col);
    if (total == 0) return 0;
    if (follow || *scroll > (total > *page ? total - *page : 0)) *scroll = total > *page ? total - *page : 0;
    if (layout(t, body, length, cols - 1, *scroll, body_height, 1, 1, (size_t)-1, &ignored, &cursor_col) == 0 ||
        layout(t, editor->text, editor->length, cols - 1, 0, 0, 0, 0, editor->cursor, &cursor_line, &cursor_col) == 0) return 0;
    edit_start = cursor_line >= 4 ? cursor_line - 3 : 0;
    if (layout(t, editor->text, editor->length, cols - 1, edit_start, 4, edit_row, 1, editor->cursor, &cursor_line, &cursor_col) == 0) return 0;
    return present(t, edit_row + (int)(cursor_line - edit_start), cursor_col);
}
int mu_terminal_fresh_input(mu_terminal_t *t)
{
    if (tcflush(STDIN_FILENO, TCIFLUSH) != 0) return 0;
    memset(&t->input, 0, sizeof(t->input)); t->partial_since = 0; return 1;
}
