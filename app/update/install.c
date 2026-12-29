#define _GNU_SOURCE
#include "install.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <fcntl.h>
#include <openssl/evp.h>
#include <poll.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __APPLE__
#include <libproc.h>
#include <mach-o/dyld.h>
#include <mach-o/fat.h>
#include <mach-o/loader.h>
#if defined(MU_UPDATE_APPLE_TEAM_ID) && !defined(MU_UPDATE_INSTALL_TEST)
#include <Security/SecRequirement.h>
#include <Security/SecStaticCode.h>
#endif
#else
#include <elf.h>
#endif

#ifdef MU_UPDATE_INSTALL_FAULTS
/* Only the dedicated test replaces these two calls. */
int mu_test_install_fsync(int fd);
int mu_test_install_renameat(int from, const char *src, int to, const char *dst);
#define fsync mu_test_install_fsync
#define renameat mu_test_install_renameat
#endif

static const char suffix[] = "/.local/share/mu/bin/mu";
static const char staged[] = ".mu-update.tmp";
enum { PROBE_LIMIT = 16384, PROBE_MS = 5000 };

static const char *fail(mu_update_install_t *u, const char *reason)
{
    if (!u->error) u->error = reason;
    return u->error;
}

static void release(mu_update_install_t *u, int fd)
{
    if (fd >= 0 && close(fd) && !u->cleanup)
        u->cleanup = "Cannot close an update descriptor.";
}

static int same(const struct stat *a, const struct stat *b)
{
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino;
}

static int running(const struct stat *file)
{
#ifdef __APPLE__
    /* The pathname returned by dyld may already refer to the next release.
     * Ask the kernel for the vnode backing our mapped main executable. */
    struct proc_regionwithpathinfo region;
    uint64_t base = (uintptr_t)_dyld_get_image_header(0);
    const struct vinfo_stat *v = &region.prp_vip.vip_vi.vi_stat;
    return base && proc_pidinfo(getpid(), PROC_PIDREGIONPATHINFO, base,
                                &region, sizeof(region)) == (int)sizeof(region) &&
           base >= region.prp_prinfo.pri_address &&
           base - region.prp_prinfo.pri_address < region.prp_prinfo.pri_size &&
           v->vst_dev == (uint32_t)file->st_dev && v->vst_ino == file->st_ino;
#else
    struct stat image;
    return stat("/proc/self/exe", &image) == 0 && same(file, &image);
#endif
}

static int managed_directory(mu_update_install_t *u)
{
    char buffer[sizeof(u->path)], *part, *slash;
    size_t home_length = strlen(u->path) - (sizeof(suffix) - 1u);
    struct stat st;
    int fd = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    strcpy(buffer, u->path);
    for (part = buffer + 1; fd >= 0 && (slash = strchr(part, '/')); part = slash + 1) {
        int next;
        *slash = 0;
        if (!*part || !strcmp(part, ".") || !strcmp(part, "..")) break;
        next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        release(u, fd);
        fd = next;
        if (fd < 0 || fstat(fd, &st) || u->cleanup) break;
        /* A root-owned sticky ancestor may contain the user's private home.
         * Within that home no group/other-writable directories are allowed. */
        if (st.st_uid != geteuid() && st.st_uid != 0) break;
        if ((st.st_mode & 0022) && !(st.st_uid == 0 && (st.st_mode & S_ISVTX))) break;
        if ((size_t)(slash - buffer) >= home_length && st.st_uid != geteuid()) break;
        if (!strcmp(slash + 1, "mu")) {
            if (!faccessat(fd, ".", W_OK | X_OK, 0)) return fd;
            break;
        }
    }
    release(u, fd);
    return -1;
}

static int current(mu_update_install_t *u, int installed)
{
    struct stat held, path, entry, image;
    int dir = managed_directory(u);
    int ok = 0;
    if (dir >= 0 && !fstat(dir, &path) && !fstat(u->directory, &held) && same(&path, &held) &&
        !fstatat(dir, "mu", &entry, AT_SYMLINK_NOFOLLOW) && S_ISREG(entry.st_mode)) {
        int fd = openat(dir, "mu", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW | O_NOCTTY);
        ok = fd >= 0 && !fstat(fd, &image) && same(&image, &entry) && image.st_nlink == 1 &&
             image.st_uid == geteuid() && !(image.st_mode & 07022) && (image.st_mode & S_IXUSR) &&
             (installed ? same(&image, &u->temporary) : running(&image));
        release(u, fd);
    }
    release(u, dir);
    return ok && !u->cleanup;
}

const char *mu_update_install_open(mu_update_install_t *u, int lock)
{
    const char *home = getenv("HOME");
    int n;
    *u = (mu_update_install_t){.directory = -1, .writer = -1};
    if (geteuid() == 0 || getuid() != geteuid() || getgid() != getegid())
        return fail(u, "Cannot update from a privileged process.");
    if (!home || *home != '/') return fail(u, "Updates require an absolute HOME.");
    n = snprintf(u->path, sizeof(u->path), "%s%s", home, suffix);
    if (n < 0 || (size_t)n >= sizeof(u->path)) {
        u->path[0] = 0;
        return fail(u, "Invalid or oversized update path.");
    }
#if defined(__APPLE__) && !defined(MU_UPDATE_APPLE_TEAM_ID) && !defined(MU_UPDATE_INSTALL_TEST)
    return fail(u, "No trusted Apple signing team is configured.");
#endif
    u->directory = managed_directory(u);
    if (u->directory < 0) return fail(u, "Unsafe, read-only or unavailable managed installation.");
    if (lock && flock(u->directory, LOCK_EX | LOCK_NB))
        return fail(u, "Another update is active or the directory lock failed.");
    if (!current(u, 0)) return fail(u, "Running image does not match the managed installation.");
    u->locked = lock;
    return NULL;
}

const char *mu_update_install_begin(mu_update_install_t *u, const mu_update_asset_t *asset)
{
    if (u->error || !u->locked || u->digest || !asset || !asset->size ||
        asset->size > MU_UPDATE_ASSET_MAX || !memchr(asset->version, 0, sizeof(asset->version)))
        return fail(u, "Invalid or unlocked installation attempt.");
    if (!current(u, 0)) return fail(u, "Installation changed before download.");
    u->asset = *asset;
    u->digest = EVP_MD_CTX_new();
    if (!u->digest || EVP_DigestInit_ex(u->digest, EVP_sha256(), NULL) != 1)
        return fail(u, "Cannot initialize SHA-256.");
    u->writer = openat(u->directory, staged, O_RDWR | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (u->writer < 0) return fail(u, "Cannot create .mu-update.tmp. Check the directory and any existing file.");
    u->pending = 1;
    if (fstat(u->writer, &u->temporary) || !S_ISREG(u->temporary.st_mode) ||
        u->temporary.st_nlink != 1 || u->temporary.st_uid != geteuid() || fchmod(u->writer, 0600))
        return fail(u, "Cannot prepare private .mu-update.tmp.");
    return NULL;
}

int mu_update_install_write(void *context, const void *data, size_t length)
{
    mu_update_install_t *u = context;
    const unsigned char *p = data;
    if (u->error || u->writer < 0 || (!data && length) || length > u->asset.size - u->written) {
        fail(u, "Unexpected or oversized update data.");
        return 0;
    }
    while (length) {
        ssize_t n = write(u->writer, p, length);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0 || EVP_DigestUpdate(u->digest, p, (size_t)n) != 1) {
            fail(u, "Cannot write or hash the download.");
            return 0;
        }
        p += (size_t)n;
        length -= (size_t)n;
        u->written += (uint64_t)n;
    }
    return 1;
}

#ifdef __APPLE__
static int platform_image(int fd)
{
    uint32_t magic;
    if (pread(fd, &magic, sizeof(magic), 0) != (ssize_t)sizeof(magic)) return 0;
#ifdef MU_UPDATE_INSTALL_TEST
    if (magic == MH_MAGIC_64) return 1;
#endif
    return magic == FAT_CIGAM || magic == FAT_CIGAM_64;
}

#if defined(MU_UPDATE_APPLE_TEAM_ID) && !defined(MU_UPDATE_INSTALL_TEST)
/* Pin the publisher for each required slice. A valid signature on the
 * currently running architecture alone cannot authorize a universal binary. */
static int signed_slice(CFURLRef file, SecRequirementRef requirement, CFStringRef arch)
{
    const void *key = kSecCodeAttributeArchitecture, *value = arch;
    SecStaticCodeRef code = NULL;
    CFDictionaryRef attrs = CFDictionaryCreate(NULL, &key, &value, 1,
                                              &kCFTypeDictionaryKeyCallBacks,
                                              &kCFTypeDictionaryValueCallBacks);
    int ok = attrs && !SecStaticCodeCreateWithPathAndAttributes(file, kSecCSDefaultFlags, attrs, &code) &&
             !SecStaticCodeCheckValidity(code, kSecCSStrictValidate | kSecCSCheckAllArchitectures, requirement);
    if (code) CFRelease(code);
    if (attrs) CFRelease(attrs);
    return ok;
}

static int signed_release(const char *path)
{
    CFURLRef file;
    SecRequirementRef requirement = NULL;
    int ok;
    CFStringRef rule = CFSTR("anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] "
                            "and certificate leaf[field.1.2.840.113635.100.6.1.13] "
                            "and certificate leaf[subject.OU] = \"" MU_UPDATE_APPLE_TEAM_ID "\"");
    file = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)path, (CFIndex)strlen(path), false);
    ok = file && !SecRequirementCreateWithString(rule, kSecCSDefaultFlags, &requirement) &&
         signed_slice(file, requirement, CFSTR("arm64")) && signed_slice(file, requirement, CFSTR("x86_64"));
    if (requirement) CFRelease(requirement);
    if (file) CFRelease(file);
    return ok;
}
#endif
#else
static int platform_image(int fd)
{
    Elf64_Ehdr header;
    return pread(fd, &header, sizeof(header), 0) == (ssize_t)sizeof(header) &&
           !memcmp(header.e_ident, ELFMAG, SELFMAG) && header.e_ident[EI_CLASS] == ELFCLASS64 &&
           header.e_ident[EI_DATA] == ELFDATA2LSB &&
#if defined(MU_UPDATE_INSTALL_TEST) && defined(__aarch64__)
           header.e_machine == EM_AARCH64 &&
#else
           header.e_machine == EM_X86_64 &&
#endif
           (header.e_type == ET_EXEC || header.e_type == ET_DYN);
}
#endif

/* Probe a path under the pinned installation directory, not the project.
 * Explicit descriptor inheritance also excludes older, high-numbered fds. */
static pid_t launch(mu_update_install_t *u, const char *path, const char *flag, int out, int err)
{
    char *args[] = {"mu", (char *)flag, NULL};
    char *envp[] = {"PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", NULL};
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    short flags = POSIX_SPAWN_SETPGROUP;
    pid_t pid = -1;
#ifdef __APPLE__
    flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#endif
    if (out < 3 || err < 3 || posix_spawn_file_actions_init(&actions)) return -1;
    if (!posix_spawnattr_init(&attr)) {
        int rc = posix_spawnattr_setflags(&attr, flags);
        if (!rc) rc = posix_spawnattr_setpgroup(&attr, 0);
#if defined(__APPLE__) && __MAC_OS_X_VERSION_MIN_REQUIRED >= 260000
        if (!rc) rc = posix_spawn_file_actions_addfchdir(&actions, u->directory);
#else
        if (!rc) rc = posix_spawn_file_actions_addfchdir_np(&actions, u->directory);
#endif
        if (!rc) rc = posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, out, 1);
        if (!rc) rc = posix_spawn_file_actions_adddup2(&actions, err, 2);
#ifndef __APPLE__
        if (!rc) rc = posix_spawn_file_actions_addclosefrom_np(&actions, 3);
#endif
        if (!rc) rc = posix_spawn(&pid, path, &actions, &attr, args, envp);
        if (rc) pid = -1;
        if (posix_spawnattr_destroy(&attr)) u->cleanup = "Cannot release probe attributes.";
    }
    if (posix_spawn_file_actions_destroy(&actions)) u->cleanup = "Cannot release probe actions.";
    return pid;
}

static int capture(pid_t pid, struct pollfd streams[2], uint64_t deadline, char *text,
                   size_t *remaining, int expected, const volatile sig_atomic_t *stop,
                   mu_update_install_t *u)
{
    size_t used = 0;
    int status, i;
    while (!*stop && mu_posix_now_ms() < deadline) {
        if (streams[0].fd < 0 && streams[1].fd < 0) {
            pid_t done = waitpid(pid, &status, WNOHANG);
            if (done == pid) {
                text[used] = 0;
                *remaining -= used;
                return WIFEXITED(status) && !WEXITSTATUS(status);
            }
            if (done < 0 && errno != EINTR) {
                u->cleanup = "Cannot confirm probe exit.";
                return 0;
            }
        }
        if (poll(streams, 2, 20) < 0) {
            if (errno == EINTR) continue;
            break;
        }
        for (i = 0; i < 2; ++i) {
            ssize_t n;
            if (!streams[i].revents) continue;
            n = read(streams[i].fd, text + used, *remaining + 1u - used);
            if (n < 0 && (errno == EINTR || errno == EAGAIN)) continue;
            if (!n) streams[i].fd = -1;
            else if (n < 0 || i != expected || (size_t)n > *remaining - used ||
                     memchr(text + used, 0, (size_t)n)) goto stop_child;
            else used += (size_t)n;
        }
    }
stop_child:
    /* An already exiting group can reject kill on Darwin before its
     * wait status is visible. Only a successful wait proves cleanup. */
    (void)kill(-pid, SIGKILL);
    deadline = mu_posix_now_ms();
    if (deadline < UINT64_MAX - 1000) deadline += 1000;
    do {
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid) return 0;
        if (done < 0 && errno != EINTR) break;
        (void)poll(NULL, 0, 10);
    } while (mu_posix_now_ms() < deadline);
    u->cleanup = "Cannot confirm update probe cleanup.";
    return 0;
}

static int probe(mu_update_install_t *u, const char *path, int help, const char *target,
                 size_t *remaining, const volatile sig_atomic_t *stop)
{
    static const char providers[] = "Compiled model providers: codex anthropic kimi glm deepseek doubao gemini\n";
    char text[PROBE_LIMIT + 1], version[128];
    int out[2], err[2], ok = 0, n;
    uint64_t now = mu_posix_now_ms();
    pid_t pid;
    if (*stop || now > UINT64_MAX - PROBE_MS || pipe(out)) return 0;
    if (!pipe(err)) {
        struct pollfd streams[] = {{out[0], POLLIN, 0}, {err[0], POLLIN, 0}};
        if (fcntl(out[0], F_SETFL, O_NONBLOCK) || fcntl(err[0], F_SETFL, O_NONBLOCK)) pid = -1;
        else pid = launch(u, path, help ? "--help" : "--version", out[1], err[1]);
        release(u, out[1]);
        release(u, err[1]);
        if (pid > 0) ok = capture(pid, streams, now + PROBE_MS, text, remaining, help, stop, u);
        release(u, err[0]);
    } else release(u, out[1]);
    release(u, out[0]);
    if (!ok || u->cleanup) return 0;
    if (help) {
        const char *p = strstr(text, "Compiled model providers:");
        return p && (p == text || p[-1] == '\n') && !strcmp(p, providers);
    }
    n = snprintf(version, sizeof(version), "mu %s (official, %s)\n", u->asset.version, target);
    return n > 0 && (size_t)n < sizeof(version) && !strcmp(text, version);
}

static int staged_file(mu_update_install_t *u)
{
    struct stat st;
    return !fstatat(u->directory, staged, &st, AT_SYMLINK_NOFOLLOW) && same(&st, &u->temporary) &&
           S_ISREG(st.st_mode) && st.st_uid == geteuid() && st.st_nlink == 1 &&
           (st.st_mode & 07777) == 0700 && st.st_size >= 0 && (uint64_t)st.st_size == u->written;
}

const char *mu_update_install_commit(mu_update_install_t *u, const char *target,
                                     const volatile sig_atomic_t *stop)
{
    char path[sizeof(u->path) + sizeof(staged)];
    unsigned char hash[32];
    unsigned int length = 0;
    size_t remaining = PROBE_LIMIT;
    if (u->error || u->writer < 0 || !target || !stop)
        return fail(u, "No verified update in progress.");
    if (*stop) return fail(u, "Update cancelled.");
    if (u->written != u->asset.size || EVP_DigestFinal_ex(u->digest, hash, &length) != 1 ||
        length != sizeof(hash) || memcmp(hash, u->asset.sha256, sizeof(hash)))
        return fail(u, "Update length or SHA-256 mismatch.");
    strcpy(path, u->path);
    strcpy(strrchr(path, '/') + 1, staged);
    if (!platform_image(u->writer)) return fail(u, "Candidate format or architecture mismatch.");
    if (fchmod(u->writer, 0700) || fsync(u->writer))
        return fail(u, "Cannot set permissions or synchronize the download.");
    /* Close the writer before launching the image. Linux would otherwise
     * return ETXTBSY. No validation failure below may trigger a retry. */
    release(u, u->writer);
    u->writer = -1;
    if (u->cleanup) return fail(u, "Cannot close the download.");
    if (!current(u, 0) || !staged_file(u)) return fail(u, "Installation changed during download.");
#if defined(__APPLE__) && defined(MU_UPDATE_APPLE_TEAM_ID) && !defined(MU_UPDATE_INSTALL_TEST)
    if (!signed_release(path)) return fail(u, "Cannot verify both architectures and the Apple signing team.");
#endif
    if (!staged_file(u) || !probe(u, path, 0, target, &remaining, stop) ||
        !current(u, 0) || !staged_file(u) || !probe(u, path, 1, target, &remaining, stop))
        return fail(u, *stop ? "Update cancelled." : "Candidate version or compiled provider check failed.");
    if (!current(u, 0) || !staged_file(u)) return fail(u, "Installation changed during update.");
    if (*stop) return fail(u, "Update cancelled.");

    /* There is no rollback after a successful rename. Even a lost
     * acknowledgement can leave the candidate installed. */
    if (renameat(u->directory, staged, u->directory, "mu")) {
        if (errno == EIO || errno == EINTR) {
            u->changed = -1;
            if (current(u, 1)) u->pending = 0;
            return fail(u, "Replacement may have occurred. Check the installed version.");
        }
        return fail(u, "Cannot replace the managed executable.");
    }
    u->pending = 0;
    u->changed = 1;
    if (fsync(u->directory)) return fail(u, "Replaced mu but could not synchronize its directory.");
    if (!current(u, 1) || !probe(u, u->path, 0, target, &remaining, stop) || !current(u, 1))
        return fail(u, "Replaced mu but could not verify the installed version.");
    return NULL;
}

const char *mu_update_install_close(mu_update_install_t *u)
{
    struct stat st;
    EVP_MD_CTX_free(u->digest);
    u->digest = NULL;
    release(u, u->writer);
    u->writer = -1;
    if (u->pending) {
        /* The staged name could have been reused. Never unlink a stranger. */
        if (fstatat(u->directory, staged, &st, AT_SYMLINK_NOFOLLOW) ?
            errno != ENOENT : (!same(&st, &u->temporary) || unlinkat(u->directory, staged, 0)))
            u->cleanup = "Check .mu-update.tmp in the installation directory. Cleanup failed.";
        u->pending = 0;
    }
    release(u, u->directory);
    u->directory = -1;
    u->locked = 0;
    return u->cleanup;
}
