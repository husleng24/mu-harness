#define _GNU_SOURCE
#include "internal.h"
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const char unavailable[] = "Restricted repository runtime unavailable; no unrestricted fallback";
typedef enum { SMALL, FULL_BUILD, DEVELOPMENT } runtime_profile_t;
#ifdef __linux__
#include "platform/clock.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/capability.h>
#include <linux/magic.h>
#include <sys/syscall.h>
#include <poll.h>
#include <sys/prctl.h>
#include <sys/statfs.h>
#include <sys/statvfs.h>

struct mu_runtime {
    char workspace[MU_WORKSPACE_PATH_CAP], scratch[MU_WORKSPACE_PATH_CAP];
    mu_workspace_id_t root, temp;
    int group, readonly, pending;
    runtime_profile_t profile;
};

static int same(const mu_workspace_id_t *a, const mu_workspace_id_t *b)
{
    return a && b && a->device == b->device && a->inode == b->inode;
}

static int bounded(const char *path, mu_workspace_id_t *id, int initial, int build)
{
    struct stat st;
    struct statfs fs;
    struct statvfs v;
    int fd = mu_workspace_root(path, initial ? NULL : id, initial ? id : NULL);
    int ok = fd >= 0 && !fstat(fd, &st) && st.st_uid == geteuid() && (st.st_mode & 07777) == 0700 &&
             !fstatfs(fd, &fs) && fs.f_type == TMPFS_MAGIC && !fstatvfs(fd, &v) && v.f_frsize && v.f_blocks &&
             v.f_blocks <= (build ? 167772160u : 33554432u) / v.f_frsize && v.f_files && v.f_files <= (build ? 8192u : 2048u) && (v.f_flag & ST_NOSUID) &&
             (v.f_flag & ST_NODEV);
    return fd >= 0 && !close(fd) && ok;
}

/* Match a complete first line. Additional kernel statistics may follow. */
static int setting(int group, const char *name, const char *value)
{
    char buf[128];
    int fd = openat(group, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    ssize_t n;
    if (fd < 0) return 0;
    n = read(fd, buf, sizeof(buf));
    return !close(fd) && n >= 0 && (size_t)n >= strlen(value) && !memcmp(buf, value, strlen(value));
}

static int empty(int group)
{
    return setting(group, "cgroup.events", "populated 0\n");
}

static int unprivileged(void)
{
    struct __user_cap_header_struct header = {_LINUX_CAPABILITY_VERSION_3, 0};
    struct __user_cap_data_struct caps[_LINUX_CAPABILITY_U32S_3] = {{0}};
    size_t i;
    if (!getuid() || !getgid() || getuid() != geteuid() || getgid() != getegid() || getgroups(0, NULL) != 0 ||
        prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) != 1 || syscall(SYS_capget, &header, caps))
        return 0;
    for (i = 0; i < _LINUX_CAPABILITY_U32S_3; ++i)
        if (caps[i].effective || caps[i].permitted || caps[i].inheritable) return 0;
    return 1;
}

static int admitted(mu_runtime_t *r)
{
    struct stat st;
    struct statfs fs;
    return !r->pending && unprivileged() && !lstat("/usr/bin/bwrap", &st) && S_ISREG(st.st_mode) && !st.st_uid &&
           !(st.st_mode & 06022) && !access("/usr/bin/bwrap", X_OK) && !fstatfs(r->group, &fs) &&
           fs.f_type == CGROUP2_SUPER_MAGIC && setting(r->group, "cgroup.type", "domain\n") &&
           setting(r->group, "cgroup.stat", "nr_descendants 0\n") && setting(r->group, "cgroup.freeze", "0\n") &&
           setting(r->group, "memory.max", mu_runtime_build(r) ? "805306368\n" : "268435456\n") && setting(r->group, "memory.swap.max", "0\n") &&
           setting(r->group, "cpu.max", mu_runtime_build(r) ? "400000 100000\n" : "100000 100000\n") && setting(r->group, "pids.max", "64\n") &&
           !faccessat(r->group, "cgroup.procs", W_OK, 0) && !faccessat(r->group, "cgroup.kill", W_OK, 0) &&
           empty(r->group);
}

static mu_runtime_t *admit(const char *root, const char *scratch, const char *group, int readonly,
                           runtime_profile_t profile, const char **error)
{
    mu_runtime_t *r;
    const char *a, *b;
    *error = unavailable;
    if (!root || !scratch || !(a = strrchr(root, '/')) || !(b = strrchr(scratch, '/')) || a - root != b - scratch ||
        memcmp(root, scratch, (size_t)(a - root)) || !strcmp(a, b))
        return NULL;
    r = calloc(1, sizeof(*r));
    if (!r) return NULL;
    r->profile = profile;
    r->group = mu_workspace_root(group, NULL, NULL);
    if (r->group < 0 || !admitted(r) || !bounded(root, &r->root, 1, mu_runtime_build(r)) ||
        !bounded(scratch, &r->temp, 1, mu_runtime_build(r)) ||
        r->root.device != r->temp.device || same(&r->root, &r->temp)) {
        if (r->group >= 0 && close(r->group)) *error = "Repository admission cleanup failed";
        free(r);
        return NULL;
    }
    strcpy(r->workspace, root);
    strcpy(r->scratch, scratch);
    r->readonly = readonly;
    *error = NULL;
    return r;
}

int mu_runtime_matches(const mu_runtime_t *r, const char *workspace, const mu_workspace_id_t *id, int write)
{
    return r && !r->pending && r->group >= 0 && workspace && !strcmp(r->workspace, workspace) &&
           same(&r->root, id) && (!write || !r->readonly);
}

#define BIN_ROOT "/bin"
#define LIB_ROOT "/lib"
#define USR_ROOT "/usr"

int mu_runtime_external(const mu_runtime_t *r, const char *directory)
{
    static const char *const mounts[] = {BIN_ROOT, LIB_ROOT, USR_ROOT};
    mu_workspace_id_t id;
    size_t i;
    int fd;
    if (!r || r->pending || r->group < 0) return 0;
    fd = mu_workspace_root(directory, NULL, &id);
    if (fd < 0 || close(fd) || id.device == r->root.device) return 0;
    for (i = 0; i < sizeof(mounts) / sizeof(*mounts); ++i) {
        size_t n = strlen(mounts[i]);
        if (!strncmp(directory, mounts[i], n) && (!directory[n] || directory[n] == '/')) return 0;
    }
    return 1;
}

static int reusable(mu_runtime_t *r)
{
    return admitted(r) && bounded(r->workspace, &r->root, 0, mu_runtime_build(r)) &&
           bounded(r->scratch, &r->temp, 0, mu_runtime_build(r));
}

/* The tree is private and quiescent. Reopening the parent after draining
 * a child lets rmdir remove it on the next scan, without a path buffer,
 * recursion or a descriptor per level. Only descend into real directories. */
static int drain_scratch(int fd, uintmax_t device, const mu_cancel_t *cancel)
{
    size_t depth = 0;
    const int flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
    for (;;) {
        DIR *dir = fdopendir(fd);
        int next = -1;
        if (!dir) {
            (void)close(fd);
            return 1;
        }
        while (!cancel->requested || !cancel->requested(cancel->context)) {
            struct dirent *entry;
            struct stat st;
            errno = 0;
            entry = readdir(dir);
            if (!entry) {
                if (errno) break;
                if (!depth) return closedir(dir);
                next = openat(fd, "..", flags);
                --depth;
                break;
            }
            if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
            if (!unlinkat(fd, entry->d_name, 0)) continue;
            if (errno != EISDIR) break;
            if (!unlinkat(fd, entry->d_name, AT_REMOVEDIR)) continue;
            if (errno != ENOTEMPTY || fstatat(fd, entry->d_name, &st, AT_SYMLINK_NOFOLLOW) ||
                !S_ISDIR(st.st_mode) || st.st_dev != device || st.st_uid != geteuid()) break;
            if ((st.st_mode & 0700) != 0700 &&
                fchmodat(fd, entry->d_name, 0700, AT_SYMLINK_NOFOLLOW)) break;
            next = openat(fd, entry->d_name, flags);
            ++depth;
            break;
        }
        if (closedir(dir) || next < 0) {
            if (next >= 0) (void)close(next);
            return 1;
        }
        fd = next;
    }
}

int mu_runtime_discard_scratch(mu_runtime_t *r, const mu_cancel_t *cancel)
{
    int fd;
    if (!r || r->readonly || !cancel || !reusable(r)) return 1;
    fd = mu_workspace_root(r->scratch, &r->temp, NULL);
    return fd < 0 || drain_scratch(fd, r->temp.device, cancel) ||
           !mu_workspace_exact(r->scratch, &r->temp, NULL, 0);
}

const char *mu_runtime_prepare(mu_runtime_t *r, mu_command_t *c)
{
    /* Start with a new root. Only these mounts exist. In particular no
     * host procfs, device tree, user home, environment, or verifier. */
    char *prefix[] = {
        "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--unshare-cgroup",
        "--disable-userns", "--assert-userns-disabled", "--new-session", "--die-with-parent",
        "--cap-drop", "ALL", "--clearenv",
        "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LC_ALL", "C", "--setenv", "TMPDIR", "/scratch",
        "--ro-bind", USR_ROOT, "/runtime", "--symlink", "runtime", USR_ROOT,
        "--ro-bind", LIB_ROOT, LIB_ROOT, "--ro-bind", BIN_ROOT, BIN_ROOT,
        r->readonly ? "--ro-bind" : "--bind", r->workspace, "/workspace",
        "--bind", r->scratch, "/scratch", "--chdir", "/workspace"
    };
    /* A new procfs sees this command's PID namespace. Bubblewrap's --dev
     * creates private devpts. Never bind an existing /proc or /dev tree. */
    char *minimal[] = {"--dev-bind", "/dev/null", "/dev/null"};
    char *development[] = {"--proc", "/proc", "--remount-ro", "/proc",
                           "--dev", "/dev", "--remount-ro", "/dev"};
    char **devices = r->profile == DEVELOPMENT ? development : minimal;
    size_t device_bytes = r->profile == DEVELOPMENT ? sizeof(development) : sizeof(minimal);
    /* The default temporary root used by the product's test programs
     * maps to this lease's scratch, never the guest's global /tmp. */
    char *temp[] = {"--bind", r->scratch, "/tmp"};
    char *source[] = {"--ro-bind-data", "4", "/evidence"};
    char *end[] = {"--remount-ro", "/", "--"};
    size_t n = sizeof(prefix) / sizeof(*prefix), len = c->evidence ? sizeof(source) / sizeof(*source) : 0;
    size_t extra = mu_runtime_build(r) ? sizeof(temp) / sizeof(*temp) : 0;
    size_t shift = n + device_bytes / sizeof(*devices) + extra + len + sizeof(end) / sizeof(*end), count = 0;
    while (c->argv[count]) ++count;
    if (shift + count + 1 > sizeof(c->argv) / sizeof(*c->argv) || !reusable(r))
        return unavailable;
    memmove(c->argv + shift, c->argv, (count + 1) * sizeof(*c->argv));
    memcpy(c->argv, prefix, sizeof(prefix));
    memcpy(c->argv + n, devices, device_bytes);
    n += device_bytes / sizeof(*devices);
    if (extra) {
        memcpy(c->argv + n, temp, sizeof(temp));
        n += extra;
    }
    if (len) memcpy(c->argv + n, source, sizeof(source));
    memcpy(c->argv + n + len, end, sizeof(end));
    r->pending = 1;
    return NULL;
}

/* Called after fork before any exec, descriptor remapping or untrusted code.
 * Writing zero migrates this child, never the process that issued the task. */
int mu_runtime_join(const mu_runtime_t *r)
{
    int fd = openat(r->group, "cgroup.procs", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    ssize_t n;
    if (fd < 0) return 1;
    n = write(fd, "0", 1);
    if (close(fd)) return 1;
    if (n == 0) errno = EIO;
    return n != 1;
}

int mu_runtime_settle(mu_env_t *env)
{
    mu_runtime_t *r = env->runtime;
    uint64_t start;
    if (!r->pending) return 0;
    if (!empty(r->group)) {
        int fd = openat(r->group, "cgroup.kill", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
        ssize_t n;
        if (fd < 0) return 1;
        n = write(fd, "1", 1);
        if (close(fd) || n != 1) return 1;
        start = mu_posix_now_ms();
        while (!empty(r->group)) {
            if (start == UINT64_MAX || mu_posix_now_ms() - start >= 1000) return 1;
            (void)poll(NULL, 0, 5);
        }
    }
    /* An unreaped launcher may not have joined yet. A failed reap must
     * retain responsibility for another group check during owner close. */
    if (env->process.pid >= 0) return 1;
    r->pending = 0;
    /* Candidate code can change the permissions of a writable mount root.
     * An empty group alone cannot establish a usable workspace. */
    return !reusable(r);
}

int mu_runtime_close(mu_runtime_t *r)
{
    if (!r) return 0;
    if (r->pending) return 1;
    if (r->group >= 0 && close(r->group)) {
        r->group = -1;
        return 1;
    }
    free(r);
    return 0;
}
#else
static mu_runtime_t *admit(const char *root, const char *scratch, const char *group, int readonly,
                           runtime_profile_t profile, const char **error)
{
    (void)root;
    (void)scratch;
    (void)group;
    (void)readonly;
    (void)profile;
    *error = unavailable;
    return NULL;
}

int mu_runtime_matches(const mu_runtime_t *r, const char *workspace, const mu_workspace_id_t *id, int write)
{
    (void)r;
    (void)workspace;
    (void)id;
    (void)write;
    return 0;
}

int mu_runtime_external(const mu_runtime_t *r, const char *directory)
{
    (void)r;
    (void)directory;
    return 0;
}

const char *mu_runtime_prepare(mu_runtime_t *r, mu_command_t *c)
{
    (void)r;
    (void)c;
    return unavailable;
}

int mu_runtime_settle(mu_env_t *env)
{
    return env->runtime != NULL;
}

int mu_runtime_discard_scratch(mu_runtime_t *r, const mu_cancel_t *cancel)
{
    (void)r;
    (void)cancel;
    return 1;
}

int mu_runtime_close(mu_runtime_t *r)
{
    return r != NULL;
}
#endif

mu_runtime_t *mu_runtime_open(const char *root, const char *scratch, const char *group, int readonly,
    const char **error)
{
    return admit(root, scratch, group, readonly, SMALL, error);
}

mu_runtime_t *mu_runtime_open_build(const char *root, const char *scratch, const char *group, int readonly,
    const char **error)
{
    return admit(root, scratch, group, readonly, FULL_BUILD, error);
}

mu_runtime_t *mu_runtime_open_development(const char *root, const char *scratch, const char *group, int readonly,
    const char **error)
{
    return admit(root, scratch, group, readonly, DEVELOPMENT, error);
}

int mu_runtime_build(const mu_runtime_t *runtime)
{
#ifdef __linux__
    return runtime && runtime->profile != SMALL;
#else
    (void)runtime;
    return 0;
#endif
}
