#ifndef MU_TUI_IMAGE_H
#define MU_TUI_IMAGE_H
#include "terminal.h"
#include "shared/image_limits.h"
#include <stdint.h>
#include <sys/types.h>

/** @file image.h
 * @brief One UI-owned PNG. Zero initialize, never copy or share across threads.
 */
typedef struct {
    unsigned char *data; /**< Owned while loading or attached. */
    size_t size; /**< Validated PNG bytes only once deadline is zero. */
    uint64_t deadline; /**< Nonzero while a clipboard read is pending. */
    char status[96]; /**< Trusted draft label, empty without an image. */
    pid_t pid;
    int fd, accepted;
    char id[17];
} mu_tui_image_t;
/** Load a relative workspace file or start a PNG-only clipboard request for
 * NULL path. Requires idle authorized setup, empty owner and live terminal.
 * NULL means attached or pending. A static error leaves the owner empty.
 * All input borrows end on return. The editor must not submit while pending. */
const char *mu_tui_image_load(mu_tui_image_t *image, const mu_tui_setup_t *setup,
    const char *path, mu_terminal_t *terminal, const volatile sig_atomic_t *stop);
/** Advance a pending read once per event or timeout. packet is a complete
 * mutable OSC body or NULL. Consumed synchronously. NULL means pending or
 * attached. On error return a content-free diagnostic and discard the data. */
const char *mu_tui_image_poll(mu_tui_image_t *image, char *packet);
/** Cancel, reap any helper, free the bytes and reset. Safe on an empty owner.
 * Zero indicates failed cleanup. */
int mu_tui_image_clear(mu_tui_image_t *image);
#endif
