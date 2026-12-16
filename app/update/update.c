#define _POSIX_C_SOURCE 200809L
#include "update.h"
#include "cache.h"
#include "install.h"
#include "transport.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define IDENTITY "mu " MU_VERSION " (official, " MU_UPDATE_TARGET ")"
enum { AUTO_MS = 5000, CHECK_MS = 15000, DOWNLOAD_MS = 120000, PROMPT_MS = 120000 };

typedef struct {
    mu_update_transfer_t *transfer;
    unsigned char data[MU_UPDATE_MANIFEST_MAX];
    size_t length;
    uint64_t retry;
    mu_update_asset_t asset;
} query_t;

static int collect(void *context, const void *data, size_t size)
{
    query_t *q = context;
    if (size > sizeof(q->data) - q->length) return 0;
    memcpy(q->data + q->length, data, size);
    q->length += size;
    return 1;
}

/* A pending query retains its transfer. Only the verified manifest can
 * populate asset, never the cache or the contents of a redirect. */
static const char *query(query_t *q, int wait, const volatile sig_atomic_t *stop)
{
    const char *error;
    unsigned char key[32];
    size_t i;
    int done = 0;
    if (!q->transfer) {
        error = mu_update_start(&q->transfer, MU_UPDATE_TARGET, NULL, wait ? CHECK_MS : AUTO_MS, collect, q, stop);
        if (error) return error;
    }
    do {
        error = mu_update_poll(q->transfer, wait, &done, &q->retry);
    } while (wait && !error && !done);
    if (!done && !error) return NULL;
    mu_update_close(q->transfer);
    q->transfer = NULL;
    if (error) return error;
    for (i = 0; i < sizeof(key); ++i) {
        unsigned int byte;
        if (sscanf(&MU_UPDATE_PUBLIC_KEY[2 * i], "%2x", &byte) != 1) return "Invalid update public key";
        key[i] = (unsigned char)byte;
    }
    return mu_update_manifest(q->data, q->length, key, MU_UPDATE_TARGET, &q->asset);
}

typedef enum { AVAILABLE, CURRENT, AHEAD, INCOMPATIBLE, INVALID } release_t;
static const char *const labels[] = {"available", "current", "ahead", "incompatible", "invalid"};

static release_t result(const char *version, int matched)
{
    if (!matched) return INCOMPATIBLE;
    switch (mu_update_compare(version, MU_VERSION)) {
    case 1: return AVAILABLE;
    case 0: return CURRENT;
    case -1: return AHEAD;
    default: return INVALID;
    }
}

typedef struct {
    query_t query;
    mu_update_cache_t cache;
    mu_update_record_t record;
} discovery_t;

static int finish(mu_tui_updates_t *ui, const char *reason, int saved)
{
    discovery_t *job = ui->context;
    char date[48] = "", description[96] = "";
    if (job) {
        const mu_update_record_t *r = &job->record;
        if (r->time) {
            time_t checked = (time_t)r->time;
            struct tm utc;
            if (gmtime_r(&checked, &utc))
                (void)strftime(date, sizeof(date), "   %Y-%m-%d %H:%M UTC", &utc);
            if (!reason && *r->version) {
                release_t status = result(r->version, r->matched);
                (void)snprintf(description, sizeof(description), "%s %s", r->version, labels[status]);
                if (status == AVAILABLE)
                    (void)snprintf(ui->notice, sizeof(ui->notice),
                        "Update available  " MU_VERSION " -> %s   Run mu update in a terminal", r->version);
                reason = description;
            } else if (!reason) reason = r->retry ? "rate limited" : "last check failed";
        }
        mu_update_close(job->query.transfer);
        if (!mu_update_cache_close(&job->cache)) saved = 0;
        free(job);
        ui->context = NULL;
    }
    (void)snprintf(ui->status, sizeof(ui->status), "Updates   " IDENTITY "   %s%s%s",
                   reason, date, saved ? "" : "   Cache write or close failed");
    return 1;
}

int mu_update_tick(mu_tui_updates_t *ui, const volatile sig_atomic_t *stop)
{
    discovery_t *job = ui->context;
    const char *error;
    int saved;
    if (!stop || *stop) return finish(ui, "check cancelled", 1);
    if (!job) {
        mu_update_install_t install;
        const char *disabled = getenv("MU_NO_UPDATE_CHECK");
        time_t now;
        if (disabled && *disabled) return finish(ui, "disabled by MU_NO_UPDATE_CHECK", 1);
        error = mu_update_install_open(&install, 0);
        if (mu_update_install_close(&install)) return finish(ui, "installation inspection failed", 1);
        if (error) return finish(ui, error, 1);
        now = time(NULL);
        if (now <= 0) return finish(ui, "clock unavailable", 1);
        job = calloc(1, sizeof(*job));
        if (!job) return finish(ui, "insufficient memory", 1);
        ui->context = job;
        error = mu_update_cache_open(&job->cache, (uint64_t)now, &job->record);
        if (error || job->record.time) return finish(ui, error, 1);
        job->record.time = (uint64_t)now;
        strcpy(ui->status, "Updates   " IDENTITY "   checking");
    }
    error = query(&job->query, 0, stop);
    if (*stop) return finish(ui, "check cancelled", 1);
    if (job->query.transfer) return 0;
    if (error) job->record.retry = job->query.retry;
    else {
        strcpy(job->record.version, job->query.asset.version);
        job->record.matched = job->query.asset.size != 0;
    }
    saved = mu_update_cache_save(&job->cache, &job->record);
    if (error) {
        char message[160];
        (void)snprintf(message, sizeof(message), "check failed - %s", error);
        return finish(ui, message, saved);
    }
    return finish(ui, NULL, saved);
}

static int output(FILE *stream, const char *text)
{
    uint64_t now = mu_posix_now_ms();
    return now < UINT64_MAX - 1000 && mu_posix_notice(stream, text, now + 1000, NULL) == MU_POSIX_OK;
}

/* Reserve four bytes per path byte. Escape the escape character too, so a
 * literal backslash cannot disguise a different file's escaped name. */
static void display_path(char *out, const char *path)
{
    static const char hex[] = "0123456789abcdef";
    while (*path) {
        unsigned char ch = (unsigned char)*path++;
        if (ch >= 32 && ch <= 126 && ch != '\\') *out++ = (char)ch;
        else {
            *out++ = '\\'; *out++ = 'x';
            *out++ = hex[ch >> 4]; *out++ = hex[ch & 15];
        }
    }
    *out = 0;
}

static int confirm(const char *prompt, const volatile sig_atomic_t *stop)
{
    struct stat a, b;
    struct termios term;
    uint64_t now = mu_posix_now_ms(), end;
    int flags, answer = 1;
    if (now >= UINT64_MAX - PROMPT_MS || *stop ||
        !isatty(STDIN_FILENO) || !isatty(STDERR_FILENO) ||
        fstat(STDIN_FILENO, &a) || fstat(STDERR_FILENO, &b) || a.st_rdev != b.st_rdev ||
        tcgetpgrp(STDIN_FILENO) != getpgrp() || tcgetattr(STDIN_FILENO, &term) ||
        !(term.c_lflag & ICANON) || tcflush(STDIN_FILENO, TCIFLUSH) || !output(stderr, prompt)) return 1;
    end = now + PROMPT_MS;
    flags = fcntl(STDIN_FILENO, F_GETFL);
    if (flags < 0 || fcntl(STDIN_FILENO, F_SETFL, flags | O_NONBLOCK)) return 1;
    while (!*stop && (now = mu_posix_now_ms()) < end) {
        struct pollfd input = { STDIN_FILENO, POLLIN, 0 };
        char line[3];
        ssize_t count;
        int ready = poll(&input, 1, (int)(end - now > 50 ? 50 : end - now));
        if (!ready || (ready < 0 && errno == EINTR)) continue;
        if (ready < 0 || input.revents != POLLIN || tcgetpgrp(STDIN_FILENO) != getpgrp()) break;
        count = read(STDIN_FILENO, line, sizeof(line));
        if (count < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (count >= 0) answer = count == 2 && !memcmp(line, "y\n", 2) ? 0 : 130;
        break;
    }
    if (fcntl(STDIN_FILENO, F_SETFL, flags)) return 1;
    return *stop ? 130 : answer;
}

static const char *download(mu_update_install_t *install, const mu_update_asset_t *asset,
                            const volatile sig_atomic_t *stop)
{
    mu_update_transfer_t *transfer = NULL;
    uint64_t retry;
    int done = 0;
    const char *error = mu_update_install_begin(install, asset);
    if (error) return error;
    error = mu_update_start(&transfer, MU_UPDATE_TARGET, asset->version, DOWNLOAD_MS,
                            mu_update_install_write, install, stop);
    while (!error && !done) error = mu_update_poll(transfer, 1, &done, &retry);
    mu_update_close(transfer);
    if (install->error) return install->error;
    if (error) return error;
    return mu_update_install_commit(install, MU_UPDATE_TARGET, stop);
}

int mu_update_command(int check, const volatile sig_atomic_t *stop)
{
    mu_update_install_t install;
    query_t q = {0};
    char path[4 * sizeof(install.path)], line[sizeof(path) + 512];
    const char *error = mu_update_install_open(&install, !check);
    const char *cleanup;
    release_t status;
    int managed = !error, rc = 1;
    display_path(path, install.path);
    if (!managed && !check) goto done;
    if (!managed) {
        (void)snprintf(line, sizeof(line), "Unmanaged copy. %s\n%s%s%s", error,
                       *path ? "Managed path: " : "", path, *path ? "\n" : "");
        if (!output(stderr, line)) { error = "Cannot write installation details"; goto done; }
    }
    error = query(&q, 1, stop);
    if (error || *stop) goto done;
    status = result(q.asset.version, q.asset.size != 0);
    if (status == INVALID) { error = "Invalid local release version"; goto done; }
    if (check || status != AVAILABLE) {
        if (status == CURRENT)
            (void)snprintf(line, sizeof(line), "mu " MU_VERSION " current (%s)\n", managed ? "managed" : "unmanaged");
        else
            (void)snprintf(line, sizeof(line), "mu " MU_VERSION " -> %s %s (%s)\n",
                           q.asset.version, labels[status], managed ? "managed" : "unmanaged");
        if (!output(stdout, line)) error = "Cannot write update result";
        else if (!check && status == INCOMPATIBLE) error = "No release for this target";
        else rc = 0;
        goto done;
    }
    (void)snprintf(line, sizeof(line), "Update mu " MU_VERSION " -> %s at %s? [y/N] ", q.asset.version, path);
    rc = confirm(line, stop);
    if (rc || *stop) {
        error = rc == 1 ? "Confirmation requires a responsive foreground terminal" : "Update declined";
        goto done;
    }
    error = download(&install, &q.asset, stop);
    rc = error ? 1 : 0;
done:
    cleanup = mu_update_install_close(&install);
    if (!install.changed && *stop) { rc = 130; error = "Update cancelled"; }
    if (cleanup) rc = 1;
    if (error || cleanup) {
        const char *outcome = check ? "" : install.changed == 1 ? "Replacement completed. Verify the installed version.\n" :
            install.changed == -1 ? "Replacement uncertain. Verify the installed version.\n" : "No replacement made.\n";
        (void)snprintf(line, sizeof(line), "%s%s%s%s%s%s%s%s",
            error ? error : "", error ? "\n" : "", cleanup ? cleanup : "", cleanup ? "\n" : "", outcome,
            !check && *path ? "Managed path: " : "", !check ? path : "", !check && *path ? "\n" : "");
        (void)output(stderr, line);
    } else if (install.changed == 1) {
        (void)snprintf(line, sizeof(line), "Installed mu %s at %s. Restart mu to use it.\n", q.asset.version, path);
        if (!output(stdout, line)) {
            (void)output(stderr, "Replacement completed but result output failed. Restart mu to use it.\n");
            rc = 1;
        }
    }
    return rc;
}
