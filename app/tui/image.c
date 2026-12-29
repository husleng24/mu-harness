#define _GNU_SOURCE
#include "image.h"
#include "shared/posix_output.h"
#include "workspace/snapshot.h"
#include <errno.h>
#include <fcntl.h>
#include <png.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#ifdef __linux__
#include <sys/syscall.h>
#endif
#include <sys/wait.h>
#include <unistd.h>
#include <zlib.h>

static const char invalid[] = "Invalid or animated PNG. Choose a static PNG";
static const char too_large[] = "PNG exceeds 2 MiB (source or encoded). Choose a smaller image";
static const char unavailable[] = "No PNG clipboard available. Use /image PATH inside this workspace";
static const char cleanup[] = "PNG clipboard cleanup failed";

/* Do not inflate arbitrary embedded profiles or text. Check framing and
 * checksums first and retain only the chunks needed to decode pixels. */
static int pixels(unsigned char *bytes, size_t *size)
{
    size_t pos = 8, kept = 8;
    if (*size < 8 || png_sig_cmp(bytes, 0, 8)) return 0;
    while (*size - pos >= 12) {
        unsigned char *type = bytes + pos + 4;
        size_t len = png_get_uint_32(bytes + pos);
        int end = !memcmp(type, "IEND", 4);
        if (len > *size - pos - 12 || png_get_uint_32(type + 4 + len) != crc32(0, type, (uInt)(4 + len)) ||
            (pos == 8) != (!memcmp(type, "IHDR", 4)) || !memcmp(type, "acTL", 4) ||
            !memcmp(type, "fcTL", 4) || !memcmp(type, "fdAT", 4)) return 0;
        if (!(type[0] & 32) || !memcmp(type, "tRNS", 4) || !memcmp(type, "gAMA", 4) || !memcmp(type, "sRGB", 4)) {
            memmove(bytes + kept, bytes + pos, len + 12);
            kept += len + 12;
        }
        pos += len + 12;
        if (end) {
            if (pos != *size || len) return 0;
            *size = kept;
            return 1;
        }
    }
    return 0;
}

static const char *normalize(mu_tui_image_t *draft, const char *source)
{
    png_image image = {.version = PNG_IMAGE_VERSION};
    png_alloc_size_t length = MU_IMAGE_BYTES;
    unsigned char *rgba = NULL;
    const char *error = invalid;
    if (!pixels(draft->data, &draft->size) ||
        !png_image_begin_read_from_memory(&image, draft->data, draft->size)) goto done;
    /* Check both axes before computing the row stride or allocating RGBA. */
    if (image.width > 4096 || image.height > 4096) {
        error = "PNG dimensions exceed 4096 x 4096"; goto done;
    }
    image.format = PNG_FORMAT_RGBA;
    rgba = malloc(PNG_IMAGE_SIZE(image));
    if (!rgba) { error = "Cannot allocate PNG pixels"; goto done; }
    if (!png_image_finish_read(&image, NULL, rgba, 0, NULL) || image.warning_or_error) goto done;
    if (!png_image_write_to_memory(&image, draft->data, &length, 0, rgba, 0, NULL)) {
        error = length > MU_IMAGE_BYTES ? too_large : "Cannot encode PNG within 2 MiB"; goto done;
    }
    draft->size = (size_t)length;
    draft->deadline = 0;
    (void)snprintf(draft->status, sizeof(draft->status), "PNG %ux%u  %zu bytes  %s",
                   (unsigned)image.width, (unsigned)image.height, draft->size, source);
    error = NULL;
done:
    free(rgba); png_image_free(&image);
    return error;
}

static int reap(pid_t pid, int wait)
{
    int status;
    pid_t rc;
    if (wait && kill(pid, SIGKILL) != 0 && errno != ESRCH) return -1;
    do rc = waitpid(pid, &status, wait ? 0 : WNOHANG); while (rc < 0 && errno == EINTR);
    if (rc <= 0) return (int)rc;
    return wait || (WIFEXITED(status) && WEXITSTATUS(status) == 0) ? 1 : -1;
}

int mu_tui_image_clear(mu_tui_image_t *d)
{
    int ok = 1;
    if (d->pid > 0 && reap(d->pid, 1) < 0) ok = 0;
    if (d->fd > 0 && close(d->fd)) ok = 0;
    free(d->data);
    *d = (mu_tui_image_t){0};
    return ok;
}

/* Only a fixed executable and display connection parameters reach the child.
 * No shell, provider environment, terminal streams or inherited session fds. */
static const char *desktop(mu_tui_image_t *d)
{
#ifdef __APPLE__
    /* Only a direct kitty request or an explicit workspace file is supported. */
    (void)d;
    return unavailable;
#else
    char *wl[] = {"/usr/bin/wl-paste", "--no-newline", "--type", "image/png", NULL};
    char *x[] = {"/usr/bin/xclip", "-selection", "clipboard", "-out", "-target", "image/png", NULL};
    const char *const names[] = {"WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DISPLAY", "XAUTHORITY", "HOME"};
    char *envp[6] = {0}, **entry;
    char **args = getenv("WAYLAND_DISPLAY") ? wl : x;
    int fds[2], flags;
    size_t i, used = 0;
    if (getenv("SSH_CONNECTION") || getenv("SSH_TTY") || getenv("SSH_CLIENT") || (args == x && !getenv("DISPLAY"))) return unavailable;
    if (access(args[0], X_OK)) return args == wl ? "Install wl-clipboard or use /image PATH" : "Install xclip or use /image PATH";
    for (i = 0; i < sizeof(names) / sizeof(*names); ++i) {
        size_t n = strlen(names[i]);
        for (entry = environ; *entry; ++entry)
            if (!strncmp(*entry, names[i], n) && (*entry)[n] == '=') { envp[used++] = *entry; break; }
    }
    if (pipe2(fds, O_CLOEXEC)) return unavailable;
    flags = fcntl(fds[0], F_GETFL);
    d->fd = fds[0];
    if (flags >= 0 && !fcntl(d->fd, F_SETFL, flags | O_NONBLOCK)) {
        d->pid = fork();
        if (d->pid == 0) {
            int nullfd = open("/dev/null", O_RDWR);
            if (nullfd < 0 || dup2(nullfd, 0) < 0 || dup2(fds[1], 1) < 0 || dup2(nullfd, 2) < 0) _exit(126);
#ifdef SYS_close_range
            if (!syscall(SYS_close_range, 3u, ~0u, 0u)) execve(args[0], args, envp);
#endif
            _exit(126);
        }
    }
    if (close(fds[1])) return cleanup;
    return d->pid > 0 ? NULL : unavailable;
#endif
}

static int cancelled(void *context)
{
    const volatile sig_atomic_t *const *stop = context;
    return **stop != 0;
}

const char *mu_tui_image_load(mu_tui_image_t *d, const mu_tui_setup_t *setup,
    const char *path, mu_terminal_t *terminal, const volatile sig_atomic_t *stop)
{
    const char *error = NULL;
    d->data = malloc(MU_IMAGE_BYTES + 1u);
    if (!d->data) return "Cannot allocate PNG input";
    if (path) {
        mu_cancel_t cancel = {cancelled, &stop};
        mu_workspace_result_t result = mu_workspace_read_bytes(setup->workspace, &setup->identity,
            path, &cancel, (char *)d->data, MU_IMAGE_BYTES + 1u, &d->size, NULL, &error);
        if (result == MU_WORKSPACE_OK) error = normalize(d, "workspace");
        else if (result == MU_WORKSPACE_MISSING) error = "PNG file not found in workspace";
    } else {
        const char *term = getenv("TERM");
        int kitty = term && !strcmp(term, "xterm-kitty") && !getenv("TMUX") && !getenv("STY");
        uint64_t now = mu_posix_now_ms();
        if (now > UINT64_MAX - 15000) error = "Cannot time clipboard read";
        else {
            d->deadline = now + (kitty ? 15000u : 3000u);
            strcpy(d->status, "Reading PNG clipboard...   Esc cancels");
            if (kitty) {
                uint64_t nonce;
#ifdef __APPLE__
                if (getentropy(&nonce, sizeof(nonce)) != 0) error = unavailable;
#else
                if (getrandom(&nonce, sizeof(nonce), GRND_NONBLOCK) != (ssize_t)sizeof(nonce)) error = unavailable;
#endif
                else {
                    (void)snprintf(d->id, sizeof(d->id), "%016llx", (unsigned long long)nonce);
                    if (mu_terminal_request_png(terminal, d->id) != MU_TERMINAL_OK) error = "Terminal PNG request failed";
                }
            } else error = desktop(d);
        }
    }
    if (error && !mu_tui_image_clear(d)) return cleanup;
    return error;
}

static const char *read_helper(mu_tui_image_t *d)
{
    /* A slow producer must yield to the editor and the deadline. */
    while (d->fd > 0) {
        ssize_t n = read(d->fd, d->data + d->size, MU_IMAGE_BYTES + 1u - d->size);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) return NULL;
        if (n < 0) return "PNG clipboard read failed";
        if (!n) {
            int fd = d->fd;
            d->fd = 0;
            if (close(fd)) return cleanup;
            break;
        }
        d->size += (size_t)n;
        if (d->size > MU_IMAGE_BYTES) return too_large;
    }
    {
        int result = reap(d->pid, 0);
        if (!result) return NULL;
        d->pid = 0;
        if (result < 0 || !d->size) return unavailable;
    }
    return normalize(d, "clipboard");
}

/* Each OSC 5522 packet has independent RFC 4648 padding. Reject non-zero
 * spare bits as well as incomplete groups and non-alphabet characters. */
static const char *decode(mu_tui_image_t *d, const char *s)
{
    static const char digits[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t length = strlen(s), i, before = d->size;
    unsigned value = 0, bits = 0;
    if (length % 4 || length > 5464) return invalid;
    for (i = 0; i < length && s[i] != '='; ++i) {
        const char *digit = strchr(digits, s[i]);
        if (!digit) return invalid;
        value = (value << 6) | (unsigned)(digit - digits);
        bits += 6;
        if (bits >= 8) {
            if (d->size == MU_IMAGE_BYTES) return too_large;
            bits -= 8;
            d->data[d->size++] = (unsigned char)(value >> bits);
            value &= (1u << bits) - 1;
        }
    }
    if (value || d->size - before > 4096 || bits > 4 || length - i != bits / 2 ||
        (length - i == 2 && s[i + 1] != '=')) return invalid;
    return NULL;
}

static const char *kitty_packet(mu_tui_image_t *d, char *packet)
{
    static const char bad[] = "Invalid terminal PNG response";
    char *field, *id = NULL, *type = NULL, *status = NULL, *mime = NULL, *body;
    int duplicate = 0;
    if (!packet || strncmp(packet, "5522;", 5)) return NULL;
    packet += 5;
    body = strchr(packet, ';');
    if (body) *body++ = 0;
    while ((field = strsep(&packet, ":"))) {
        char *key = strsep(&field, "=");
        char **value = !strcmp(key, "id") ? &id : !strcmp(key, "type") ? &type :
            !strcmp(key, "status") ? &status : !strcmp(key, "mime") ? &mime : NULL;
        if (!value) continue;
        if (!field || *value) duplicate = 1;
        else *value = field;
    }
    if (!id || strcmp(id, d->id)) return NULL;
    if (duplicate || !type || strcmp(type, "read") || !status) return bad;
    if (!strcmp(status, "EPERM")) return "Terminal clipboard permission denied";
    if (!strcmp(status, "OK") && !d->accepted && !mime && (!body || !*body)) {
        d->accepted = 1; return NULL;
    }
    if (!d->accepted) return unavailable;
    if (!strcmp(status, "DATA") && mime && !strcmp(mime, "aW1hZ2UvcG5n") && body) return decode(d, body);
    if (!strcmp(status, "DONE") && !mime && (!body || !*body))
        return d->size ? normalize(d, "terminal") : unavailable;
    return bad;
}

const char *mu_tui_image_poll(mu_tui_image_t *d, char *packet)
{
    const char *error;
    if (mu_posix_now_ms() >= d->deadline) error = "PNG clipboard timed out. Use /image PATH";
    else error = d->pid ? read_helper(d) : kitty_packet(d, packet);
    if (error && !mu_tui_image_clear(d)) return cleanup;
    return error;
}
