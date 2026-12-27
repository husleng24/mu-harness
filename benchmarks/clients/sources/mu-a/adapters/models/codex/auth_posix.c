#define _POSIX_C_SOURCE 200809L
#include "auth_posix.h"
#include "shared/posix_output.h"
#include <arpa/inet.h>
#include <curl/curl.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <openssl/rand.h>
#include <poll.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static int cancelled(void *context)
{
    mu_auth_posix_t *platform = context;
    return platform->cancel != NULL && *platform->cancel != 0;
}

static uint64_t now_ms(void *context)
{
    (void)context;
    return mu_posix_now_ms();
}

static uint64_t unix_seconds(void *context)
{
    time_t value = time(NULL);
    (void)context;
    return value < 0 ? UINT64_MAX : (uint64_t)value;
}

static int random_bytes(void *context, unsigned char *bytes, size_t size)
{
    (void)context;
    return size > INT_MAX || RAND_bytes(bytes, (int)size) != 1;
}

static mu_auth_result_t remaining(mu_auth_posix_t *platform, uint64_t deadline, int *milliseconds)
{
    uint64_t now;
    if (cancelled(platform)) return MU_AUTH_CANCELLED;
    now = now_ms(platform);
    if (now == UINT64_MAX) return MU_AUTH_IO;
    if (now >= deadline) return MU_AUTH_TIMEOUT;
    *milliseconds = deadline - now > 100 ? 100 : (int)(deadline - now);
    return MU_AUTH_OK;
}

static mu_auth_result_t wait_ms(void *context, unsigned milliseconds)
{
    mu_auth_posix_t *platform = context;
    uint64_t now = now_ms(context), end;
    int pause;
    mu_auth_result_t rc;
    if (now >= UINT64_MAX - milliseconds) return MU_AUTH_IO;
    end = now + milliseconds;
    for (;;) {
        rc = remaining(platform, end, &pause);
        if (rc == MU_AUTH_TIMEOUT) return MU_AUTH_OK;
        if (rc != MU_AUTH_OK) return rc;
        if (poll(NULL, 0, pause) < 0 && errno != EINTR) return MU_AUTH_IO;
    }
}

typedef struct {
    mu_auth_posix_t *platform;
    char *response;
    size_t capacity;
    size_t used;
    int oversized;
    uint64_t deadline;
} transfer_t;

static size_t receive_body(char *data, size_t size, size_t count, void *context)
{
    transfer_t *transfer = context;
    size_t bytes;
    if (size != 0 && count > (size_t)-1 / size) { transfer->oversized = 1; return 0; }
    bytes = size * count;
    if (bytes > transfer->capacity - transfer->used - 1) { transfer->oversized = 1; return 0; }
    memcpy(transfer->response + transfer->used, data, bytes);
    transfer->used += bytes;
    return bytes;
}

static int progress(void *context, curl_off_t a, curl_off_t b, curl_off_t c, curl_off_t d)
{
    transfer_t *transfer = context;
    int pause;
    (void)a; (void)b; (void)c; (void)d;
    return remaining(transfer->platform, transfer->deadline, &pause) != MU_AUTH_OK;
}

static mu_auth_result_t post(void *context, const char *url, const char *content_type,
                             const char *body, uint64_t deadline, char *response,
                             size_t capacity, size_t *size, long *status)
{
    mu_auth_posix_t *platform = context;
    CURL *curl;
    struct curl_slist *headers = NULL;
    transfer_t transfer = { platform, response, capacity, 0, 0, deadline };
    char type[128];
    uint64_t now;
    long timeout;
    int pause, length;
    CURLcode result;
    mu_auth_result_t rc = remaining(platform, deadline, &pause);
    platform->http_status = 0;
    if (rc != MU_AUTH_OK) return rc;
    if (capacity == 0 || strncmp(url, "https://auth.openai.com/", sizeof("https://auth.openai.com/") - 1) != 0) return MU_AUTH_INVALID;
    now = now_ms(context);
    if (now == UINT64_MAX) return MU_AUTH_IO;
    if (now >= deadline) return MU_AUTH_TIMEOUT;
    timeout = deadline - now > 30000 ? 30000L : (long)(deadline - now);
    length = snprintf(type, sizeof(type), "Content-Type: %s", content_type);
    if (length < 0 || (size_t)length >= sizeof(type)) return MU_AUTH_CAPACITY;
    curl = curl_easy_init();
    if (curl == NULL) return MU_AUTH_MEMORY;
    headers = curl_slist_append(NULL, type);
    if (headers == NULL) { curl_easy_cleanup(curl); return MU_AUTH_MEMORY; }
    rc = MU_AUTH_IO;
    /* No redirects or retries, verified TLS, one bounded response buffer. curl's
     * progress hook checks the same cancellation flag as waits/UI, not kernel I/O.
     */
#define SET(option, value) do { if (curl_easy_setopt(curl, option, value) != CURLE_OK) goto done; } while (0)
    SET(CURLOPT_URL, url);
#if LIBCURL_VERSION_NUM >= 0x075500
    SET(CURLOPT_PROTOCOLS_STR, "https");
#else
    SET(CURLOPT_PROTOCOLS, (long)CURLPROTO_HTTPS);
#endif
    SET(CURLOPT_FOLLOWLOCATION, 0L);
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_TIMEOUT_MS, timeout);
    SET(CURLOPT_CONNECTTIMEOUT_MS, timeout < 10000 ? timeout : 10000L);
    SET(CURLOPT_HTTPHEADER, headers);
    SET(CURLOPT_POSTFIELDS, body);
    SET(CURLOPT_WRITEFUNCTION, receive_body);
    SET(CURLOPT_WRITEDATA, &transfer);
    SET(CURLOPT_NOPROGRESS, 0L);
    SET(CURLOPT_XFERINFOFUNCTION, progress);
    SET(CURLOPT_XFERINFODATA, &transfer);
    SET(CURLOPT_USERAGENT, "mu-harness/0.1");
#undef SET
    result = curl_easy_perform(curl);
    rc = remaining(platform, deadline, &pause);
    if (transfer.oversized) rc = MU_AUTH_CAPACITY;
    else if (rc == MU_AUTH_OK) {
        if (result == CURLE_OPERATION_TIMEDOUT) rc = MU_AUTH_TIMEOUT;
        else if (result != CURLE_OK) rc = MU_AUTH_IO;
        else if (curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, status) != CURLE_OK) rc = MU_AUTH_IO;
        else {
            platform->http_status = *status;
            response[transfer.used] = 0;
            *size = transfer.used;
        }
    }
done:
    curl_slist_free_all(headers);
    curl_easy_cleanup(curl);
    return rc;
}

mu_auth_result_t mu_auth_posix_notice(mu_auth_posix_t *platform, const char *text, uint64_t deadline)
{
    if (platform->fullscreen) {
        struct winsize window;
        const unsigned char *p = (const unsigned char *)text;
        unsigned rows = 1, column = 0;
        uint64_t now = now_ms(platform);
        if (cancelled(platform)) return MU_AUTH_CANCELLED;
        if (now > UINT64_MAX - 500 || ioctl(fileno(platform->output), TIOCGWINSZ, &window) != 0) return MU_AUTH_IO;
        if (!window.ws_col || !window.ws_row) return MU_AUTH_WINDOW;
        /* No scrollback on the alternate screen. Count the actual URL and
         * final cursor row, not a guessed minimum terminal width. */
        for (; *p; ++p) {
            if (*p == '\n') { ++rows; column = 0; }
            else {
                if (*p < 32 || *p > 126) return MU_AUTH_PROTOCOL;
                if (column == window.ws_col) { ++rows; column = 0; }
                ++column;
            }
            if (rows > window.ws_row) return MU_AUTH_WINDOW;
        }
        if (deadline > now + 500) deadline = now + 500;
    }
    switch (mu_posix_notice(platform->output, text, deadline, platform->cancel)) {
    case MU_POSIX_OK: return MU_AUTH_OK;
    case MU_POSIX_TIMEOUT: return MU_AUTH_TIMEOUT;
    case MU_POSIX_CANCELLED: return MU_AUTH_CANCELLED;
    default: return MU_AUTH_IO;
    }
}

static mu_auth_result_t device(void *context, const char *url, const char *code, uint64_t deadline)
{
    char text[MU_AUTH_URL_CAP + 256u];
    int size = snprintf(text, sizeof(text), "Open %s\nEnter device code: %s\n"
        "Only authorize a login you initiated in mu. Expires within 15 minutes; Ctrl-C cancels.\n", url, code);
    if (size < 0 || (size_t)size >= sizeof(text)) return MU_AUTH_CAPACITY;
    return mu_auth_posix_notice(context, text, deadline);
}

static int nonblocking(int fd)
{
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0 &&
           fcntl(fd, F_SETFD, FD_CLOEXEC) == 0;
}

static mu_auth_result_t receive_callback(mu_auth_posix_t *platform, int fd, uint64_t deadline,
                                         char *redirect, size_t capacity)
{
    char input[MU_AUTH_URL_CAP];
    size_t used = 0;
    uint64_t now = now_ms(platform), end;
    mu_auth_result_t rc;
    int pause;
    if (now == UINT64_MAX || now > UINT64_MAX - 5000) return MU_AUTH_IO;
    end = now + 5000 < deadline ? now + 5000 : deadline;
    for (;;) {
        struct pollfd event = { fd, POLLIN, 0 };
        ssize_t count;
        char *line;
        int ready;
        rc = remaining(platform, end, &pause);
        if (rc != MU_AUTH_OK) return rc;
        ready = poll(&event, 1, pause);
        if (ready < 0) { if (errno == EINTR) continue; return MU_AUTH_IO; }
        if (ready == 0) continue;
        count = recv(fd, input + used, sizeof(input) - used - 1, 0);
        if (count < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (count <= 0) return MU_AUTH_PROTOCOL;
        if (memchr(input + used, 0, (size_t)count) != NULL) return MU_AUTH_PROTOCOL;
        used += (size_t)count;
        input[used] = 0;
        line = strstr(input, "\r\n");
        if (line != NULL) {
            char *version;
            int length;
            const char reply[] = "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nCache-Control: no-store\r\nConnection: close\r\n\r\nAuthorization response received. Check mu's terminal for the login result.\n";
            *line = 0;
            if (strncmp(input, "GET /auth/callback?", 19) != 0 ||
                (version = strchr(input + 4, ' ')) == NULL ||
                (strcmp(version, " HTTP/1.1") != 0 && strcmp(version, " HTTP/1.0") != 0)) return MU_AUTH_PROTOCOL;
            *version = 0;
            length = snprintf(redirect, capacity, "http://localhost:1455%s", input + 4);
            if (length < 0 || (size_t)length >= capacity) return MU_AUTH_CAPACITY;
            if (send(fd, reply, sizeof(reply) - 1, MSG_NOSIGNAL) != (ssize_t)(sizeof(reply) - 1)) return MU_AUTH_IO;
            return MU_AUTH_OK;
        }
        if (used == sizeof(input) - 1) return MU_AUTH_PROTOCOL;
    }
}

mu_auth_result_t mu_auth_receive_redirect(mu_auth_posix_t *platform, int listener,
                                          uint64_t deadline, char *redirect, size_t capacity)
{
    struct termios saved, hidden;
    int input = fileno(platform->input), changed = 0, input_open = 1;
    size_t used = 0;
    mu_auth_result_t rc = MU_AUTH_IO;
    if (capacity == 0 || input < 0) return MU_AUTH_INVALID;
    if (isatty(input)) {
        if (tcgetattr(input, &saved) != 0) return MU_AUTH_IO;
        hidden = saved;
        hidden.c_lflag &= (tcflag_t)~ECHO;
        if (tcsetattr(input, TCSANOW, &hidden) != 0) return MU_AUTH_IO;
        changed = 1;
    }
    for (;;) {
        struct pollfd events[2] = { { listener, POLLIN, 0 }, { input_open ? input : -1, POLLIN, 0 } };
        int pause, ready;
        rc = remaining(platform, deadline, &pause);
        if (rc != MU_AUTH_OK) break;
        if (!input_open && listener < 0) { rc = MU_AUTH_IO; break; }
        ready = poll(events, 2, pause);
        if (ready < 0) { if (errno == EINTR) continue; rc = MU_AUTH_IO; break; }
        if (ready == 0) continue;
        if ((events[0].revents & POLLIN) != 0) {
            int connection = accept(listener, NULL, NULL);
            if (connection < 0) { if (errno == EINTR || errno == EAGAIN) continue; rc = MU_AUTH_IO; break; }
            rc = nonblocking(connection) ? receive_callback(platform, connection, deadline, redirect, capacity) : MU_AUTH_IO;
            if (close(connection) != 0 && rc == MU_AUTH_OK) rc = MU_AUTH_IO;
            if (rc == MU_AUTH_OK) break;
            /* A favicon, stale partial request or browser preconnect is not an
             * authorization response. Close it, without extending the deadline.
             */
            if (rc == MU_AUTH_PROTOCOL || rc == MU_AUTH_TIMEOUT) continue;
            break;
        }
        if ((events[1].revents & (POLLIN | POLLHUP)) != 0) {
            char ch;
            ssize_t count = read(input, &ch, 1);
            if (count < 0) { if (errno == EINTR || errno == EAGAIN) continue; rc = MU_AUTH_IO; break; }
            if (count == 0) {
                input_open = 0;
                if (used != 0) { redirect[used] = 0; rc = MU_AUTH_OK; break; }
                continue;
            }
            if (ch == '\n') {
                if (used != 0 && redirect[used - 1] == '\r') --used;
                redirect[used] = 0;
                rc = used != 0 ? MU_AUTH_OK : MU_AUTH_PROTOCOL;
                break;
            }
            if (ch == 0) { rc = MU_AUTH_PROTOCOL; break; }
            if (used + 1 >= capacity) { rc = MU_AUTH_CAPACITY; break; }
            redirect[used++] = ch;
        }
        if ((events[0].revents | events[1].revents) & (POLLERR | POLLNVAL)) { rc = MU_AUTH_IO; break; }
    }
    if (changed && tcsetattr(input, TCSANOW, &saved) != 0) rc = MU_AUTH_IO;
    return rc;
}

static mu_auth_result_t browser(void *context, const char *url, uint64_t deadline,
                                char *redirect, size_t capacity)
{
    mu_auth_posix_t *platform = context;
    struct sockaddr_in address = {0};
    int listener = socket(AF_INET, SOCK_STREAM, 0), length;
    char text[MU_AUTH_URL_CAP + 256u];
    mu_auth_result_t rc;
    if (listener < 0) return MU_AUTH_IO;
    address.sin_family = AF_INET;
    address.sin_port = htons(1455);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (!nonblocking(listener)) { (void)close(listener); return MU_AUTH_IO; }
    if (bind(listener, (struct sockaddr *)&address, sizeof(address)) != 0) {
        int busy = errno == EADDRINUSE;
        if (close(listener) != 0 || !busy) return MU_AUTH_IO;
        listener = -1;
    } else if (listen(listener, 4) != 0) { (void)close(listener); return MU_AUTH_IO; }
    length = snprintf(text, sizeof(text), "Open this URL in your browser:\n%s\n%s\n"
        "Do not share the redirect URL. Ctrl-C cancels.\n", url,
        listener < 0 ? "Callback port 1455 is busy; paste the FULL final redirect URL here." :
                       "Wait for the loopback callback, or paste the FULL final redirect URL here.");
    rc = length < 0 || (size_t)length >= sizeof(text) ? MU_AUTH_CAPACITY : mu_auth_posix_notice(platform, text, deadline);
    if (rc == MU_AUTH_OK) rc = mu_auth_receive_redirect(platform, listener, deadline, redirect, capacity);
    if (listener >= 0 && close(listener) != 0 && rc == MU_AUTH_OK) rc = MU_AUTH_IO;
    return rc;
}

mu_auth_io_t mu_auth_posix_io(mu_auth_posix_t *platform)
{
    mu_auth_io_t io = { platform, cancelled, now_ms, unix_seconds, random_bytes,
                         wait_ms, device, browser, post };
    return io;
}
