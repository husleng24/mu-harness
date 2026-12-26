#define _POSIX_C_SOURCE 200809L
#include "settings.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static int fail_sync, fail_rename, fail_close, fail_read, short_io;
int __real_fsync(int fd);
int __real_renameat(int from, const char *name, int to, const char *target);
int __real_close(int fd);
ssize_t __real_read(int fd, void *buffer, size_t size);
ssize_t __real_write(int fd, const void *buffer, size_t size);
int __wrap_fsync(int fd)
{
    if (fail_sync > 0 && --fail_sync == 0) { errno = EIO; return -1; }
    return __real_fsync(fd);
}
int __wrap_renameat(int from, const char *name, int to, const char *target)
{
    if (fail_rename) { fail_rename = 0; errno = EIO; return -1; }
    return __real_renameat(from, name, to, target);
}
int __wrap_close(int fd)
{
    struct stat st;
    int regular = fstat(fd, &st) == 0 && S_ISREG(st.st_mode);
    int rc = __real_close(fd);
    if (fail_close && regular) { fail_close = 0; errno = EIO; return -1; }
    return rc;
}
static int read_fault(size_t *size)
{
    if (fail_read) { fail_read = 0; errno = EIO; return 1; }
    if (short_io && *size > 3) *size = 3;
    return 0;
}
ssize_t __wrap_read(int fd, void *buffer, size_t size)
{
    if (read_fault(&size)) return -1;
    return __real_read(fd, buffer, size);
}
#ifdef __GLIBC__
/* Fortified builds can route the settings read through this entry point.
 * Check the original size before injecting a short read. */
ssize_t __real___read_chk(int fd, void *buffer, size_t size, size_t capacity);
ssize_t __wrap___read_chk(int fd, void *buffer, size_t size, size_t capacity)
{
    CHECK(size <= capacity);
    if (read_fault(&size)) return -1;
    return __real___read_chk(fd, buffer, size, capacity);
}
#endif
ssize_t __wrap_write(int fd, const void *buffer, size_t size)
{
    if (short_io && size > 3) size = 3;
    return __real_write(fd, buffer, size);
}
static void put(const char *path, const char *text, size_t size)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    CHECK(fd >= 0 && __real_write(fd, text, size) == (ssize_t)size && close(fd) == 0);
}
static void rejected(const char *directory, mu_settings_t *settings)
{
    mu_settings_t before = *settings;
    int present = 1;
    CHECK(mu_settings_load(directory, settings, &present) != NULL && !present);
    CHECK(memcmp(&before, settings, sizeof(before)) == 0);
}
int main(void)
{
    char root[] = "/tmp/mu-settings-XXXXXX", directory[256], file[300], temporary[300], linkpath[300], resolved[MU_SETTINGS_PATH];
    mu_settings_t settings = {"codex", "fixture", 10, 32, ""}, loaded = {"codex", "", 4, 8, ""};
    int present, fd;
    size_t i;
    struct stat st;
    const char *invalid[] = {
        "{}", "[]", "{\"version\":2,\"provider\":\"codex\",\"model\":\"x\"}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\",\"model\":\"y\"}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\",\"allow_read\":true}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\\u0000y\"}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\",\"requests\":0}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\",\"steps\":129}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\",\"steps\":1.5}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"x\"} trailing",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"two words\"}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"gpt-5.5\",\"effort\":\"max\"}",
        "{\"version\":1,\"provider\":\"codex\",\"model\":\"gpt-6-astra\",\"effort\":null}",
        "{\"version\":1,\"provider\":\"deepseek\",\"model\":\"x\",\"effort\":\"high\",\"effort\":\"low\"}",
        "{\"version\":1,\"provider\":\"deepseek\",\"model\":\"x\",\"effort\":\"\"}"
    };
    CHECK(mkdtemp(root) != NULL);
    CHECK(snprintf(directory, sizeof(directory), "%s/.mu", root) > 0);
    CHECK(snprintf(file, sizeof(file), "%s/settings.json", directory) > 0);
    CHECK(snprintf(temporary, sizeof(temporary), "%s/.settings.tmp", directory) > 0);
    CHECK(snprintf(linkpath, sizeof(linkpath), "%s/link", root) > 0);
    CHECK(unsetenv("MU_CONFIG_DIR") == 0 && setenv("HOME", root, 1) == 0);
    CHECK(mu_settings_directory(resolved) == NULL && strcmp(resolved, directory) == 0);
    CHECK(setenv("MU_CONFIG_DIR", "relative", 1) == 0 && mu_settings_directory(resolved) != NULL);
    CHECK(strcmp(resolved, directory) == 0 && unsetenv("MU_CONFIG_DIR") == 0);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && !present && !loaded.model[0]);
    CHECK(access(directory, F_OK) != 0);
    CHECK(mu_settings_save(directory, &settings) == NULL);
    CHECK(stat(directory, &st) == 0 && (st.st_mode & 0777) == 0700);
    CHECK(stat(file, &st) == 0 && (st.st_mode & 0777) == 0600);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && present);
    CHECK(strcmp(loaded.model, "fixture") == 0 && loaded.requests == 10 && loaded.steps == 32);
    strcpy(settings.effort, "high");
    CHECK(mu_settings_save(directory, &settings) != NULL);
    strcpy(settings.model, "gpt-6-astra");
    CHECK(mu_settings_save(directory, &settings) == NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && !strcmp(loaded.effort, "high"));
    settings.effort[0] = 0;
    short_io = 1;
    strcpy(settings.model, "a\"b\\c");
    CHECK(mu_settings_save(directory, &settings) == NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strcmp(settings.model, loaded.model) == 0);
    CHECK(!loaded.effort[0]);
    short_io = 0;
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        put(file, invalid[i], strlen(invalid[i])); rejected(directory, &loaded);
    }
    {
        char large[MU_SETTINGS_BYTES + 1u];
        memset(large, ' ', sizeof(large)); put(file, large, sizeof(large)); rejected(directory, &loaded);
        put(file, "", 0); rejected(directory, &loaded);
        memset(settings.model, 'x', sizeof(settings.model) - 1u); settings.model[sizeof(settings.model) - 1u] = 0;
        CHECK(mu_settings_save(directory, &settings) == NULL);
        CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strlen(loaded.model) == 127);
    }
    CHECK(chmod(file, 0644) == 0); rejected(directory, &loaded);
    CHECK(mu_settings_save(directory, &settings) != NULL && chmod(file, 0600) == 0);
    CHECK(link(file, linkpath) == 0); rejected(directory, &loaded);
    CHECK(mu_settings_save(directory, &settings) != NULL && unlink(linkpath) == 0);
    CHECK(unlink(file) == 0 && symlink("missing", file) == 0); rejected(directory, &loaded);
    CHECK(mu_settings_save(directory, &settings) != NULL && unlink(file) == 0);
    CHECK(mkfifo(file, 0600) == 0); rejected(directory, &loaded);
    CHECK(mu_settings_save(directory, &settings) != NULL && unlink(file) == 0);
    CHECK(symlink(directory, linkpath) == 0); rejected(linkpath, &loaded);
    CHECK(mu_settings_save(linkpath, &settings) != NULL && unlink(linkpath) == 0);
    rejected("/tmp/nonexistent-mu-component/../settings", &loaded);
    rejected("relative", &loaded); rejected("/", &loaded);
    CHECK(chmod(directory, 0755) == 0); rejected(directory, &loaded);
    CHECK(mu_settings_save(directory, &settings) != NULL && chmod(directory, 0700) == 0);
    strcpy(settings.model, "before"); CHECK(mu_settings_save(directory, &settings) == NULL);
    fd = open(directory, O_RDONLY | O_DIRECTORY); CHECK(fd >= 0 && flock(fd, LOCK_EX | LOCK_NB) == 0);
    CHECK(mu_settings_save(directory, &settings) != NULL && close(fd) == 0);
    put(temporary, "stale", 5);
    CHECK(mu_settings_save(directory, &settings) != NULL && stat(temporary, &st) == 0 && st.st_size == 5);
    CHECK(unlink(temporary) == 0);
    strcpy(settings.model, "after");
    fail_sync = 1; CHECK(mu_settings_save(directory, &settings) != NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strcmp(loaded.model, "before") == 0);
    fail_rename = 1; CHECK(mu_settings_save(directory, &settings) != NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strcmp(loaded.model, "before") == 0);
    fail_close = 1; CHECK(mu_settings_save(directory, &settings) != NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strcmp(loaded.model, "before") == 0);
    fail_sync = 2; CHECK(mu_settings_save(directory, &settings) != NULL);
    CHECK(mu_settings_load(directory, &loaded, &present) == NULL && strcmp(loaded.model, "after") == 0);
    fail_read = 1; rejected(directory, &loaded); CHECK(!fail_read);
    fail_close = 1; rejected(directory, &loaded); CHECK(!fail_close);
    CHECK(!mu_settings_word("x", 0) && !mu_settings_word("", 4) && !mu_settings_word("xx", 2));
    settings.requests = 129; CHECK(mu_settings_save(directory, &settings) != NULL);
    CHECK(unlink(file) == 0 && rmdir(directory) == 0 && rmdir(root) == 0);
    puts("settings: strict bounded defaults, atomic save and visible I/O failures passed");
    return 0;
}
