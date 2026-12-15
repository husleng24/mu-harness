#define _POSIX_C_SOURCE 200809L
#include "update/install.h"
#include "check.h"

#include <errno.h>
#include <fcntl.h>
#include <openssl/evp.h>
#include <signal.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#ifdef __APPLE__
#define TARGET "macos-universal2-full-v1"
#else
#define TARGET "linux-x86_64-gnu-full-v1"
#endif

static const char temp[] = ".mu-update.tmp";
static volatile sig_atomic_t stop;

static void cancel(int number)
{
    (void)number;
    stop = 1;
}

#ifdef MU_UPDATE_INSTALL_FAULTS
/* Only the installer test links these two syscall substitutes. */
static const char *fault;
static int injected;
int mu_test_install_fsync(int fd)
{
    struct stat st;
    CHECK(fstat(fd, &st) == 0);
    if (!strcmp(fault, S_ISDIR(st.st_mode) ? "dir-sync" : "file-sync")) {
        ++injected;
        errno = EIO;
        return -1;
    }
    return fsync(fd);
}
int mu_test_install_renameat(int from, const char *src, int to, const char *dst)
{
    if (!strcmp(fault, "rename-denied")) {
        ++injected;
        errno = EACCES;
        return -1;
    }
    if (!strcmp(fault, "lost-ack")) {
        CHECK(!renameat(from, src, to, dst));
        ++injected;
        errno = EIO;
        return -1;
    }
    return renameat(from, src, to, dst);
}
#endif

/* The child is the installed test program itself. It observes exactly the
 * environment, descriptors and arguments the real installer gave it. */
static int candidate(const char *flag)
{
    char byte;
    int fd;
    CHECK(!getenv("HOME") && !getenv("MU_TEST_SECRET") && !getenv("MU_AUTH_DIR"));
    CHECK(read(0, &byte, 1) == 0 && fcntl(99, F_GETFD) < 0 && errno == EBADF);
    CHECK(access("mu", X_OK) == 0);
    fd = open("observed", O_CREAT | O_WRONLY | O_APPEND, 0600);
    CHECK(fd >= 0 && write(fd, flag + 2, 1) == 1 && close(fd) == 0);
    if (!strcmp(flag, "--version")) {
        if (!access("cancel", F_OK)) {
            CHECK(!kill(getppid(), SIGUSR1));
            sleep(15);
        }
        if (access("timeout", F_OK) == 0) sleep(15);
        if (access("nonzero", F_OK) == 0) return 1;
        if (!access("check-after", F_OK) && access(temp, F_OK) != 0) return 1;
        if (access("extra", F_OK) == 0) fputs("unexpected", stderr);
        if (access("oversize", F_OK) == 0) printf("%20000s", " ");
        printf("mu %s (official, " TARGET ")\n", access("wrong", F_OK) == 0 ? "0.2.1" : "0.2.0");
    } else {
        CHECK(!strcmp(flag, "--help"));
        fputs("Help\nCompiled model providers: codex", stderr);
        if (access("partial", F_OK) != 0) fputs(" anthropic kimi glm deepseek doubao gemini", stderr);
        fputc('\n', stderr);
        if (access("changed", F_OK) == 0) CHECK(rename("mu", "old") == 0);
    }
    return 0;
}

static void create(const char *name)
{
    int fd = open(name, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0 && close(fd) == 0);
}

static int same(const char *a, const struct stat *b)
{
    struct stat current;
    return stat(a, &current) == 0 && current.st_dev == b->st_dev && current.st_ino == b->st_ino;
}

static void unmanaged(void)
{
    mu_update_install_t test = {0};
    CHECK(mu_update_install_open(&test, 0) != NULL);
    CHECK(!mu_update_install_close(&test));
}

static void identity(void)
{
    mu_update_install_t first = {0}, second = {0};
    mu_update_asset_t candidate_info = {.version = "0.2.0", .size = 1};
    char here[4096], expected[4096];
    int n;
    CHECK(getcwd(here, sizeof(here)));
    n = snprintf(expected, sizeof(expected), "%s/mu", here);
    CHECK(n > 0 && (size_t)n < sizeof(expected));
    CHECK(!mu_update_install_open(&first, 0));
    CHECK(strcmp(first.path, expected) == 0);
    CHECK(mu_update_install_begin(&first, &candidate_info));
    CHECK(!mu_update_install_close(&first));
    CHECK(!mu_update_install_open(&first, 1));
    CHECK(mu_update_install_open(&second, 1));
    CHECK(!mu_update_install_close(&second) && !mu_update_install_close(&first));
    CHECK(link("mu", "link") == 0);
    unmanaged();
    CHECK(!unlink("link") && !chmod(".", 0777));
    unmanaged();
    CHECK(!chmod(".", 0700) && !chmod("mu", 0722));
    unmanaged();
    CHECK(!chmod("mu", 0700) && !rename("mu", "old") && !symlink("old", "mu"));
    unmanaged();
    CHECK(!unlink("mu") && !rename("old", "mu"));
    CHECK(!rename("../bin", "../actual") && !symlink("actual", "../bin"));
    unmanaged();
    CHECK(!unlink("../bin") && !rename("../actual", "../bin"));
}

static void feed(mu_update_install_t *install)
{
    int fd = open("mu", O_RDONLY);
    ssize_t n;
    unsigned char data[3299];
    CHECK(fd >= 0);
    while ((n = read(fd, data, sizeof(data))) > 0)
        CHECK(mu_update_install_write(install, data, (size_t)n));
    CHECK(n == 0 && close(fd) == 0);
}

static void download_failures(const mu_update_asset_t *asset)
{
    mu_update_install_t test = {0};
    mu_update_asset_t bad = *asset;
    struct stat st;
    struct rlimit original, small;
    const char script[] = "#!/bin/sh\n: > observed\n";
    create(temp);
    CHECK(!mu_update_install_open(&test, 1));
    CHECK(mu_update_install_begin(&test, asset) && !mu_update_install_close(&test));
    CHECK(!unlink(temp));
    CHECK(!mu_update_install_open(&test, 1));
    CHECK(!mu_update_install_begin(&test, asset));
    CHECK(stat(temp, &st) == 0 && (st.st_mode & 0777) == 0600);
    CHECK(!mu_update_install_write(&test, "x", SIZE_MAX) && test.error);
    CHECK(!mu_update_install_write(&test, "x", 1));
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(!mu_update_install_close(&test) && access(temp, F_OK) != 0);

    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, asset));
    CHECK(mu_update_install_write(&test, "x", 1));
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(!mu_update_install_close(&test));
    bad.sha256[0] ^= 1;
    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, &bad));
    feed(&test);
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(!mu_update_install_close(&test));

    /* A matching digest for a script never permits running it as an image. */
    bad.size = sizeof(script) - 1;
    CHECK(EVP_Digest(script, sizeof(script) - 1, bad.sha256, NULL, EVP_sha256(), NULL) == 1);
    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, &bad));
    CHECK(mu_update_install_write(&test, script, sizeof(script) - 1));
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(!mu_update_install_close(&test) && access("observed", F_OK) != 0);

    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, asset));
    CHECK(signal(SIGXFSZ, SIG_IGN) != SIG_ERR && !getrlimit(RLIMIT_FSIZE, &original));
    small = original;
    small.rlim_cur = 1;
    CHECK(!setrlimit(RLIMIT_FSIZE, &small));
    CHECK(!mu_update_install_write(&test, "xx", 2) && test.error);
    CHECK(!setrlimit(RLIMIT_FSIZE, &original) && signal(SIGXFSZ, SIG_DFL) != SIG_ERR);
    CHECK(!mu_update_install_close(&test));

    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, asset));
    feed(&test);
    stop = 1;
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(!mu_update_install_close(&test));

    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, asset));
    feed(&test);
    CHECK(!rename(temp, "moved"));
    create(temp);
    stop = 0;
    CHECK(mu_update_install_commit(&test, TARGET, &stop) && !test.changed);
    CHECK(mu_update_install_close(&test));
    CHECK(!unlink(temp) && !unlink("moved"));
    CHECK(access("observed", F_OK) != 0);
}

/* All activity is confined to the freshly created HOME, never a real prefix. */
static void exercise(void)
{
    const char *cases[] = {"wrong", "partial", "extra", "oversize", "nonzero", "changed", "cancel", "timeout"};
    mu_update_install_t test = {0};
    struct stat before, staged;
    unsigned char buffer[8192];
    int fd;
    ssize_t n;
    size_t i;
    EVP_MD_CTX *hash = EVP_MD_CTX_new();
    mu_update_asset_t asset = {.version = "0.2.0"};
    char events[8] = {0};
    CHECK(signal(SIGUSR1, cancel) != SIG_ERR);
    CHECK(!stat("mu", &before));
    identity();
    fd = open("mu", O_RDONLY);
    CHECK(hash && fd >= 0 && dup2(fd, 99) == 99);
    CHECK(EVP_DigestInit_ex(hash, EVP_sha256(), NULL) == 1);
    while ((n = read(fd, buffer, sizeof(buffer))) > 0) {
        CHECK(EVP_DigestUpdate(hash, buffer, (size_t)n) == 1);
        asset.size += (uint64_t)n;
    }
    CHECK(!n && !close(fd) && EVP_DigestFinal_ex(hash, asset.sha256, NULL) == 1);
    EVP_MD_CTX_free(hash);
#ifdef MU_UPDATE_INSTALL_FAULTS
    if (*fault) {
        int switched = strcmp(fault, "file-sync") && strcmp(fault, "rename-denied");
        int result = !strcmp(fault, "lost-ack") ? -1 : switched;
        if (!strcmp(fault, "check-after")) create(fault);
        CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, &asset));
        feed(&test);
        CHECK(!stat(temp, &staged));
        CHECK(mu_update_install_commit(&test, TARGET, &stop));
        CHECK(test.changed == result && !mu_update_install_close(&test));
        CHECK(same("mu", &before) == !switched && same("mu", &staged) == switched);
        CHECK(access(temp, F_OK) != 0 && !close(99));
        if (!strcmp(fault, "check-after")) CHECK(!unlink(fault));
        else CHECK(injected == 1);
        if (strcmp(fault, "file-sync")) CHECK(!unlink("observed"));
        return;
    }
#endif
    download_failures(&asset);
    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        create(cases[i]);
        CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, &asset));
        feed(&test);
        CHECK(mu_update_install_commit(&test, TARGET, &stop));
        CHECK(!test.changed && !mu_update_install_close(&test) && access(temp, F_OK) != 0);
        CHECK(stop == !strcmp(cases[i], "cancel"));
        stop = 0;
        if (!strcmp(cases[i], "changed")) CHECK(!rename("old", "mu"));
        CHECK(!unlink("observed") && !unlink(cases[i]) && same("mu", &before));
        CHECK(waitpid(-1, NULL, WNOHANG) < 0 && errno == ECHILD);
    }
    CHECK(!mu_update_install_open(&test, 1) && !mu_update_install_begin(&test, &asset));
    feed(&test);
    CHECK(!stat(temp, &staged));
    CHECK(!mu_update_install_commit(&test, TARGET, &stop));
    CHECK(test.changed == 1 && !mu_update_install_close(&test));
    CHECK(same("mu", &staged) && !same("mu", &before) && !access("mu", X_OK));
    fd = open("observed", O_RDONLY);
    CHECK(fd >= 0 && read(fd, events, sizeof(events)) == 3 && !strcmp(events, "vhv"));
    CHECK(!close(fd) && !unlink("observed") && !close(99));
    /* A surviving old process must not identify the new inode as itself. */
    unmanaged();
}

int main(int argc, char **argv)
{
    char root[] = "/tmp/mu-update-test-XXXXXX", home[4096], buffer[16384];
    const char *parts[] = {".local", "share", "mu", "bin"};
    const char *rounds[] = {
#ifdef MU_UPDATE_INSTALL_FAULTS
        "file-sync", "rename-denied", "lost-ack", "dir-sync", "check-after",
#endif
        ""
    };
    size_t i, round;
    int src, dst, status;
    pid_t child;
    ssize_t n;
    if (argc > 1) {
        CHECK(!access(".fixture", F_OK));
        if (argc == 2) {
            CHECK(!strcmp(argv[1], "--version") || !strcmp(argv[1], "--help"));
            return candidate(argv[1]);
        }
        CHECK(argc == 3 && !strcmp(argv[1], "exercise"));
#ifdef MU_UPDATE_INSTALL_FAULTS
        fault = argv[2];
#endif
        exercise();
        return 0;
    }
    src = open(argv[0], O_RDONLY);
    CHECK(src >= 0);
    if (geteuid() == 0) {
        unmanaged();
        CHECK(!setgid(65534) && !setuid(65534));
    }
    CHECK(mkdtemp(root) && !chdir(root) && getcwd(home, sizeof(home)));
    CHECK(!setenv("HOME", home, 1) && !setenv("MU_TEST_SECRET", "sentinel", 1));
    CHECK(!setenv("MU_AUTH_DIR", home, 1));
    for (i = 0; i < sizeof(parts) / sizeof(parts[0]); ++i)
        CHECK(!mkdir(parts[i], 0700) && !chdir(parts[i]));
    create(".fixture");
    for (round = 0; round < sizeof(rounds) / sizeof(rounds[0]); ++round) {
        CHECK(!lseek(src, 0, SEEK_SET));
        dst = open("mu", O_WRONLY | O_CREAT | O_EXCL, 0700);
        CHECK(dst >= 0);
        while ((n = read(src, buffer, sizeof(buffer))) > 0) CHECK(write(dst, buffer, (size_t)n) == n);
        CHECK(n == 0 && !close(dst));
        child = fork();
        CHECK(child >= 0);
        if (!child) {
            if (close(src)) _exit(126);
            execl("./mu", "not-the-install-path", "exercise", rounds[round], (char *)NULL);
            _exit(127);
        }
        CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
        CHECK(!unlink("mu"));
    }
    CHECK(!close(src) && !unlink(".fixture"));
    while (i) CHECK(!chdir("..") && !rmdir(parts[--i]));
    CHECK(!chdir("/") && !rmdir(home));
    return 0;
}
