#define _XOPEN_SOURCE 700
#define _POSIX_C_SOURCE 200809L
#include "models/codex/auth_posix.h"
#include "auth_store.h"
#include "auth_fixture.h"
#include "check.h"
#include <arpa/inet.h>
#include <curl/curl.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

/* The GNU-compatible Linux linker redirects only these test-binary calls.
 * Production code still calls the real system interfaces directly.
 */
static unsigned fail_sync_call, sync_calls, fail_terminal_call, terminal_calls;
int __real_fsync(int fd);
int __real_tcsetattr(int fd, int actions, const struct termios *attributes);
int __wrap_fsync(int fd)
{
    if (fail_sync_call != 0 && ++sync_calls == fail_sync_call) { errno = EIO; return -1; }
    return __real_fsync(fd);
}
int __wrap_tcsetattr(int fd, int actions, const struct termios *attributes)
{
    if (fail_terminal_call != 0 && ++terminal_calls == fail_terminal_call) { errno = EIO; return -1; }
    return __real_tcsetattr(fd, actions, attributes);
}

static mu_auth_credential_t credential(void)
{
    char json[] = AUTH_TEST_CACHE;
    mu_auth_credential_t value;
    CHECK(mu_auth_decode(json, strlen(json), &value) == MU_AUTH_OK);
    return value;
}

static void test_store(void)
{
    char root[] = "/tmp/mu-auth-test-XXXXXX";
    char path[256], file[256], other[256], alias[256];
    struct stat status;
    mu_auth_store_t store, second = { -77, -77 };
    mu_auth_credential_t value = credential(), loaded;
    unsigned char before[sizeof(loaded)];
    int fd;
    CHECK(mkdtemp(root) != NULL);
    CHECK(snprintf(path, sizeof(path), "%s/credentials", root) > 0);
    CHECK(mu_auth_store_open(path, 0, &store) == MU_AUTH_NOT_FOUND);
    CHECK(mu_auth_store_open(path, 1, &store) == MU_AUTH_OK);
    CHECK(stat(path, &status) == 0 && (status.st_mode & 0777) == 0700);
    CHECK(mu_auth_store_open(path, 0, &second) == MU_AUTH_BUSY);
    CHECK(second.directory == -77 && second.lock == -77);
    memset(&loaded, 0xa5, sizeof(loaded));
    memcpy(before, &loaded, sizeof(loaded));
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_NOT_FOUND);
    CHECK(memcmp(before, &loaded, sizeof(loaded)) == 0);
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_OK);
    CHECK(snprintf(file, sizeof(file), "%s/codex.json", path) > 0);
    CHECK(stat(file, &status) == 0 && (status.st_mode & 0777) == 0600);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_OK);
    CHECK(strcmp(loaded.access, value.access) == 0 && strcmp(loaded.refresh, value.refresh) == 0);
    strcpy(value.refresh, "rotated");
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_OK);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_OK && strcmp(loaded.refresh, "rotated") == 0);
    CHECK(snprintf(other, sizeof(other), "%s/.codex.tmp", path) > 0);
    fd = open(other, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && close(fd) == 0);
    strcpy(value.refresh, "must-not-publish");
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_IO);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_OK && strcmp(loaded.refresh, "rotated") == 0);
    CHECK(unlink(other) == 0);
    CHECK(chmod(file, 0644) == 0);
    memcpy(before, &loaded, sizeof(loaded));
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_UNSAFE);
    CHECK(memcmp(before, &loaded, sizeof(loaded)) == 0);
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_UNSAFE);
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_UNSAFE);
    CHECK(chmod(file, 0600) == 0);
    CHECK(snprintf(other, sizeof(other), "%s/hardlink", root) > 0);
    CHECK(link(file, other) == 0);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_UNSAFE);
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_UNSAFE);
    CHECK(unlink(other) == 0);
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_OK);
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_OK);
    fd = open(other, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && write(fd, "private", 7) == 7 && close(fd) == 0);
    CHECK(symlink(other, file) == 0);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_UNSAFE);
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_UNSAFE);
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_UNSAFE);
    CHECK(stat(other, &status) == 0 && status.st_size == 7);
    CHECK(unlink(file) == 0);
    CHECK(mkfifo(file, 0600) == 0);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_UNSAFE);
    CHECK(unlink(file) == 0);
    fd = open(file, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && ftruncate(fd, MU_AUTH_JSON_CAP + 1u) == 0 && close(fd) == 0);
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_CAPACITY);
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_OK);
    CHECK(mu_auth_store_close(&store) == MU_AUTH_OK && store.directory == -1 && store.lock == -1);
    CHECK(chmod(path, 0755) == 0);
    CHECK(mu_auth_store_open(path, 0, &store) == MU_AUTH_UNSAFE);
    CHECK(chmod(path, 0700) == 0);
    CHECK(snprintf(alias, sizeof(alias), "%s/link", root) > 0);
    CHECK(symlink(path, alias) == 0);
    CHECK(mu_auth_store_open(alias, 0, &store) == MU_AUTH_UNSAFE);
    CHECK(unlink(alias) == 0);
    CHECK(snprintf(alias, sizeof(alias), "%s/../credentials", root) > 0);
    CHECK(mu_auth_store_open(alias, 0, &store) == MU_AUTH_UNSAFE);
    CHECK(mu_auth_store_open("relative", 0, &store) == MU_AUTH_INVALID);
    CHECK(snprintf(alias, sizeof(alias), "%s/.lock", path) > 0);
    CHECK(unlink(alias) == 0 && symlink(other, alias) == 0);
    CHECK(mu_auth_store_open(path, 0, &store) == MU_AUTH_UNSAFE);
    CHECK(unlink(alias) == 0 && unlink(other) == 0);
    CHECK(snprintf(alias, sizeof(alias), "%s/.git", root) > 0);
    fd = open(alias, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && close(fd) == 0);
    CHECK(mu_auth_store_open(path, 1, &store) == MU_AUTH_UNSAFE);
    CHECK(unlink(alias) == 0);
    CHECK(snprintf(alias, sizeof(alias), "%s/.git", path) > 0);
    CHECK(mkdir(alias, 0700) == 0);
    CHECK(mu_auth_store_open(path, 0, &store) == MU_AUTH_UNSAFE);
    CHECK(rmdir(alias) == 0);
    CHECK(rmdir(path) == 0 && rmdir(root) == 0);
}

static void test_sync_failures(void)
{
    char path[] = "/tmp/mu-auth-sync-XXXXXX", lock[256];
    mu_auth_store_t store;
    mu_auth_credential_t value = credential(), loaded;
    CHECK(mkdtemp(path) != NULL);
    CHECK(mu_auth_store_open(path, 0, &store) == MU_AUTH_OK);
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_OK);
    strcpy(value.refresh, "rotated-after-network");
    sync_calls = 0;
    fail_sync_call = 1;
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_IO);
    CHECK(sync_calls == 1);
    fail_sync_call = 0;
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_OK && strcmp(loaded.refresh, "refresh-one") == 0);
    sync_calls = 0;
    fail_sync_call = 2;
    CHECK(mu_auth_store_save(&store, &value) == MU_AUTH_DURABILITY);
    CHECK(sync_calls == 2);
    fail_sync_call = 0;
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_OK && strcmp(loaded.refresh, value.refresh) == 0);
    sync_calls = 0;
    fail_sync_call = 1;
    CHECK(mu_auth_store_logout(&store) == MU_AUTH_DURABILITY);
    CHECK(sync_calls == 1);
    fail_sync_call = 0;
    CHECK(mu_auth_store_load(&store, &loaded) == MU_AUTH_NOT_FOUND);
    CHECK(mu_auth_store_close(&store) == MU_AUTH_OK);
    CHECK(snprintf(lock, sizeof(lock), "%s/.lock", path) > 0);
    CHECK(unlink(lock) == 0 && rmdir(path) == 0);
}

static void test_manual_and_cancel(void)
{
    volatile sig_atomic_t flag = 0;
    mu_auth_posix_t platform = { &flag, tmpfile(), tmpfile(), 0, 0 };
    mu_auth_io_t io = mu_auth_posix_io(&platform);
    char output[256], response[8];
    size_t size;
    long status;
    const char *url = "http://localhost:1455/auth/callback?code=test&state=test";
    CHECK(platform.input != NULL && platform.output != NULL);
    CHECK(fprintf(platform.input, "%s\n", url) > 0);
    rewind(platform.input);
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 1000, output, sizeof(output)) == MU_AUTH_OK);
    CHECK(strcmp(output, url) == 0);
    rewind(platform.input);
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 1000, output, 3) == MU_AUTH_CAPACITY);
    flag = 1;
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 1000, output, sizeof(output)) == MU_AUTH_CANCELLED);
    CHECK(io.wait(io.context, 10000) == MU_AUTH_CANCELLED);
    CHECK(io.post(io.context, "https://auth.openai.com/oauth/token", "application/json", "{}",
                   io.now_ms(io.context) + 1000, response, sizeof(response), &size, &status) == MU_AUTH_CANCELLED);
    flag = 0;
    CHECK(io.post(io.context, "https://auth.openai.com.evil.test/token", "application/json", "{}",
                   io.now_ms(io.context) + 1000, response, sizeof(response), &size, &status) == MU_AUTH_INVALID);
    CHECK(io.post(io.context, "http://auth.openai.com/token", "application/json", "{}",
                   io.now_ms(io.context) + 1000, response, sizeof(response), &size, &status) == MU_AUTH_INVALID);
    CHECK(fclose(platform.input) == 0 && fclose(platform.output) == 0);
}

static void test_terminal_echo(void)
{
    int master = posix_openpt(O_RDWR | O_NOCTTY), slave, status;
    struct termios before, during, after;
    volatile sig_atomic_t flag = 0;
    mu_auth_posix_t platform = { &flag, NULL, tmpfile(), 0, 0 };
    mu_auth_io_t io = mu_auth_posix_io(&platform);
    const char line[] = "http://localhost:1455/auth/callback?code=synthetic&state=synthetic\n";
    char redirect[256];
    pid_t child;
    CHECK(master >= 0 && platform.output != NULL);
    CHECK(grantpt(master) == 0 && unlockpt(master) == 0);
    slave = open(ptsname(master), O_RDWR | O_NOCTTY);
    CHECK(slave >= 0 && tcgetattr(slave, &before) == 0 && (before.c_lflag & ECHO) != 0);
    platform.input = fdopen(slave, "r");
    CHECK(platform.input != NULL);
    child = fork();
    CHECK(child >= 0);
    if (child == 0) {
        uint64_t end = io.now_ms(io.context) + 3000;
        do {
            CHECK(tcgetattr(slave, &during) == 0);
            if ((during.c_lflag & ECHO) == 0) break;
            CHECK(io.now_ms(io.context) < end);
            CHECK(poll(NULL, 0, 1) == 0);
        } while (1);
        CHECK(write(master, line, sizeof(line) - 1) == (ssize_t)(sizeof(line) - 1));
        _exit(0);
    }
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 5000,
                                   redirect, sizeof(redirect)) == MU_AUTH_OK);
    CHECK(strlen(redirect) == sizeof(line) - 2 && strncmp(redirect, line, strlen(redirect)) == 0);
    CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    CHECK(tcgetattr(slave, &after) == 0 && after.c_lflag == before.c_lflag);
    flag = 1;
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 1000,
                                   redirect, sizeof(redirect)) == MU_AUTH_CANCELLED);
    CHECK(tcgetattr(slave, &after) == 0 && after.c_lflag == before.c_lflag);
    terminal_calls = 0;
    fail_terminal_call = 2;
    CHECK(mu_auth_receive_redirect(&platform, -1, io.now_ms(io.context) + 1000,
                                   redirect, sizeof(redirect)) == MU_AUTH_IO);
    CHECK(terminal_calls == 2);
    fail_terminal_call = 0;
    CHECK(tcgetattr(slave, &after) == 0 && (after.c_lflag & ECHO) == 0);
    CHECK(tcsetattr(slave, TCSANOW, &before) == 0);
    CHECK(fclose(platform.input) == 0 && fclose(platform.output) == 0 && close(master) == 0);
}

static void test_blocked_notice(void)
{
    int pipes[2], flags;
    char bytes[4096] = {0};
    ssize_t count;
    volatile sig_atomic_t flag = 0;
    mu_auth_posix_t platform = { &flag, NULL, NULL, 0, 0 };
    mu_auth_io_t io = mu_auth_posix_io(&platform);
    CHECK(pipe(pipes) == 0);
    flags = fcntl(pipes[1], F_GETFL);
    CHECK(flags >= 0 && fcntl(pipes[1], F_SETFL, flags | O_NONBLOCK) == 0);
    do { count = write(pipes[1], bytes, sizeof(bytes)); } while (count > 0);
    CHECK(count < 0 && errno == EAGAIN);
    platform.output = fdopen(pipes[1], "w");
    CHECK(platform.output != NULL);
    CHECK(io.device(io.context, "https://auth.openai.com/codex/device", "TEST-CODE",
                     io.now_ms(io.context) + 20) == MU_AUTH_TIMEOUT);
    CHECK(fcntl(pipes[1], F_GETFL) == (flags | O_NONBLOCK));
    CHECK(fclose(platform.output) == 0 && close(pipes[0]) == 0);
}

static void request(const struct sockaddr_in *address, const char *text, int read_reply)
{
    char reply[256];
    int client = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(client >= 0);
    CHECK(connect(client, (const struct sockaddr *)address, sizeof(*address)) == 0);
    CHECK(send(client, text, strlen(text), 0) == (ssize_t)strlen(text));
    if (read_reply) CHECK(recv(client, reply, sizeof(reply), 0) > 0);
    CHECK(close(client) == 0);
}

static void test_loopback(void)
{
    struct sockaddr_in address = {0};
    socklen_t size = sizeof(address);
    int listener = socket(AF_INET, SOCK_STREAM, 0), status;
    pid_t child;
    char redirect[256];
    volatile sig_atomic_t flag = 0;
    mu_auth_posix_t platform = { &flag, fopen("/dev/null", "r"), tmpfile(), 0, 0 };
    mu_auth_io_t io = mu_auth_posix_io(&platform);
    CHECK(listener >= 0 && platform.input != NULL && platform.output != NULL);
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    CHECK(bind(listener, (struct sockaddr *)&address, sizeof(address)) == 0);
    CHECK(getsockname(listener, (struct sockaddr *)&address, &size) == 0);
    CHECK(listen(listener, 4) == 0);
    CHECK(fcntl(listener, F_SETFL, O_NONBLOCK) == 0);
    child = fork();
    CHECK(child >= 0);
    if (child == 0) {
        CHECK(close(listener) == 0);
        request(&address, "GET /favicon.ico HTTP/1.1\r\n\r\n", 0);
        request(&address, "GET /auth/callback?code=example&state=example HTTP/1.1\r\nHost: localhost\r\n\r\n", 1);
        _exit(0);
    }
    CHECK(mu_auth_receive_redirect(&platform, listener, io.now_ms(io.context) + 5000,
                                   redirect, sizeof(redirect)) == MU_AUTH_OK);
    CHECK(strcmp(redirect, "http://localhost:1455/auth/callback?code=example&state=example") == 0);
    CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    CHECK(mu_auth_receive_redirect(&platform, listener, io.now_ms(io.context) + 20,
                                   redirect, sizeof(redirect)) == MU_AUTH_TIMEOUT);
    CHECK(close(listener) == 0);
    CHECK(fclose(platform.input) == 0 && fclose(platform.output) == 0);
}

int main(void)
{
    CHECK(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK);
    test_store();
    test_sync_failures();
    test_manual_and_cancel();
    test_terminal_echo();
    test_blocked_notice();
    test_loopback();
    curl_global_cleanup();
    puts("auth_posix: all checks passed (temporary files and loopback only)");
    return 0;
}
