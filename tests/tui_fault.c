#define _POSIX_C_SOURCE 200809L
#include "tui/terminal.h"
#include "tui/image.h"
#include "check.h"
#include <errno.h>
#include <stdlib.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>

/* Count projections between visible changes. Identical frames can be
 * expensive even when the terminal sends no bytes. */
static size_t frames;
static int text_key;
int __real_mu_tui_page_build(mu_tui_page_t *page, const mu_tui_view_t *view);
int __wrap_mu_tui_page_build(mu_tui_page_t *page, const mu_tui_view_t *view)
{
    ++frames;
    return __real_mu_tui_page_build(page, view);
}
mu_tui_input_t __real_mu_terminal_read(mu_terminal_t *terminal);
mu_tui_input_t __wrap_mu_terminal_read(mu_terminal_t *terminal)
{
    mu_tui_input_t key = __real_mu_terminal_read(terminal);
    text_key = key.kind == MU_KEY_TEXT;
    if (key.kind == MU_KEY_PASTE_BEGIN) frames = 0;
    if (key.kind == MU_KEY_PASTE_END) CHECK(frames <= 1);
    return key;
}
const char *__real_mu_tui_image_poll(mu_tui_image_t *image, char *packet);
const char *__wrap_mu_tui_image_poll(mu_tui_image_t *image, char *packet)
{
    /* Expire the pending clipboard read on the first pasted character.
     * The timeout itself needs a frame, even before the paste ends. */
    if (text_key) { image->deadline = 1; frames = 0; }
    return __real_mu_tui_image_poll(image, packet);
}
void __real_mu_tui_worker_snapshot(mu_tui_worker_t *worker, mu_tui_snapshot_t *out);
void __wrap_mu_tui_worker_snapshot(mu_tui_worker_t *worker, mu_tui_snapshot_t *out)
{
    static size_t completed;
    __real_mu_tui_worker_snapshot(worker, out);
    CHECK(!out->run_id || out->run_id != completed);
    if (out->done) completed = out->run_id;
}

/* Link-time faults only in this test frontend; no production fault switches. */
ssize_t __real_write(int fd, const void *bytes, size_t size);
ssize_t __wrap_write(int fd, const void *bytes, size_t size)
{
    static unsigned int calls;
    const char *mode = getenv("MU_TEST_WRITE");
    if (fd == STDOUT_FILENO) {
        ++calls;
        if (calls == 1 && mode != NULL && strcmp(mode, "cancel-open") == 0) {
            (void)raise(SIGTERM); errno = EINTR; return -1;
        }
        if (mode != NULL && strcmp(mode, "short") == 0) {
            if (calls % 3u == 1) { errno = EINTR; return -1; }
            if (calls % 3u == 2) { errno = EAGAIN; return -1; }
            if (size > 7) size = 7;
        } else if (calls == 3) {
            if (mode != NULL && strcmp(mode, "cancel") == 0) { (void)raise(SIGTERM); errno = EINTR; }
            else errno = EIO;
            return -1;
        }
    }
    return __real_write(fd, bytes, size);
}
