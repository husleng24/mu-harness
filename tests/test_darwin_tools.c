#define _POSIX_C_SOURCE 200809L
#include "tools/local_tools.h"
#include "tools/candidate.h"
#include "tools/workspace.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/xattr.h>
#include <unistd.h>

/* Inject races at the actual system call boundary in the test object. */
static int swap_target, remove_target, create_competitor, fail_directory_sync;
static int change_after_create, interrupt_after_create, interrupted;

/* Match the SDK declaration seen by the renamed fstatat call, including
 * the inode suffix on Intel macOS. */
int mu_test_fstatat(int, const char *, struct stat *, int) __DARWIN_INODE64(mu_test_fstatat);

int mu_test_fstatat(int parent, const char *name, struct stat *value, int flags)
{
    int rc = fstatat(parent, name, value, flags);
    if (!rc && !strcmp(name, "file")) {
        if (swap_target) {
            swap_target = 0;
            CHECK(!renameat(parent, name, parent, "saved"));
            CHECK(!symlinkat("saved", parent, name));
        }
        if (remove_target) {
            remove_target = 0;
            CHECK(!unlinkat(parent, name, 0));
        }
    }
    return rc;
}

int mu_test_renameatx_np(int from, const char *temporary, int to, const char *name, unsigned flags)
{
    if (create_competitor) {
        int fd = openat(to, name, O_CREAT | O_EXCL | O_WRONLY, 0600);
        create_competitor = 0;
        CHECK(fd >= 0 && write(fd, "other", 5) == 5 && !close(fd));
    }
    if (change_after_create || interrupt_after_create) {
        CHECK(flags == RENAME_EXCL && !renameatx_np(from, temporary, to, name, flags));
        if (change_after_create) {
            int fd = openat(to, name, O_WRONLY | O_TRUNC);
            change_after_create = 0;
            CHECK(fd >= 0 && write(fd, "later", 5) == 5 && !close(fd));
        } else {
            interrupt_after_create = 0;
            interrupted = 1;
        }
        return 0;
    }
    return renameatx_np(from, temporary, to, name, flags);
}

int mu_test_fsync(int fd)
{
    struct stat value;
    CHECK(!fstat(fd, &value));
    if (fail_directory_sync && S_ISDIR(value.st_mode)) {
        fail_directory_sync = 0;
        errno = EIO;
        return -1;
    }
    return fsync(fd);
}

static mu_bytes_t bytes(const char *s)
{
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}

static void invoke(const mu_tool_adapter_t *tool, void *state, const char *name, const char *arguments,
                   int ok, const char *expected, mu_cancel_t cancel)
{
    mu_request_t request = {.kind = MU_ACTION_REQUEST, .id = 3};
    mu_tool_output_t output;
    char result[MU_LOCAL_OUTPUT_CAP + 1];
    request.data.action.action = (mu_action_t){1, bytes(name), bytes(arguments)};
    CHECK(!tool->validate(state, &request.data.action.action));
    CHECK(!tool->execute(state, &request, &cancel, &output));
    CHECK(output.request_id == request.id && output.output.size <= MU_LOCAL_OUTPUT_CAP);
    memcpy(result, output.output.data, output.output.size);
    result[output.output.size] = 0;
    if ((output.status == MU_ACTION_OK) != ok || !strstr(result, expected)) {
        fprintf(stderr, "%s: %s\n", name, result);
        CHECK(0);
    }
}

static void run(const mu_tool_adapter_t *tool, void *state, const char *name, const char *arguments,
                int ok, const char *expected)
{
    invoke(tool, state, name, arguments, ok, expected, (mu_cancel_t){0});
}

static void files(const mu_tool_adapter_t *tool, void *state, const char *root)
{
    char text[128];
    size_t size;
    mu_cancel_t cancel = {0};
    const char *error;
    const char *create = "{\"path\":\"file\",\"content\":\"alpha\",\"overwrite\":false}";
    const char *edit = "{\"path\":\"file\",\"edits\":[{\"old_text\":\"alpha\",\"new_text\":\"beta\"}]}";
    const char *read = "{\"path\":\"file\",\"offset\":0,\"length\":20}";
    create_competitor = 1;
    run(tool, state, "write_file", create, 0, "\"applied\":false");
    CHECK(!create_competitor);
    run(tool, state, "read_file", read, 1, "\"content\":\"other\"");
    CHECK(!unlink("file"));
    fail_directory_sync = 1;
    run(tool, state, "write_file", create, 0, "\"applied\":true,\"durability_confirmed\":false");
    CHECK(!fail_directory_sync);
    swap_target = 1;
    run(tool, state, "read_file", read, 0, "read_open");
    CHECK(!swap_target && !unlink("file") && !rename("saved", "file"));
    remove_target = 1;
    CHECK(mu_workspace_read_text(root, NULL, "file", &cancel, text, sizeof(text), &size, NULL, &error) == MU_WORKSPACE_ERROR);
    CHECK(!remove_target);
    run(tool, state, "write_file", create, 1, "\"durability_confirmed\":true");
    run(tool, state, "write_file", create, 0, "already_exists");
    run(tool, state, "read_file", read, 1, "\"content\":\"alpha\"");
    run(tool, state, "search_text", "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"alpha\"}", 1, "\"path\":\"file\"");
    CHECK(!setxattr("file", "org.mu.test", "x", 1, 0, XATTR_CREATE));
    run(tool, state, "apply_edits", edit, 0, "extended_attributes_unsupported");
    CHECK(!removexattr("file", "org.mu.test", 0));
    run(tool, state, "apply_edits", edit, 1, "\"applied\":true");
    CHECK(mu_workspace_read_text(root, NULL, "file", &cancel, text, sizeof(text), &size, NULL, &error) == MU_WORKSPACE_OK);
    CHECK(size == 4 && !strcmp(text, "beta"));
    CHECK(!link("file", "alias"));
    run(tool, state, "read_file", read, 0, "read_open");
    CHECK(!unlink("alias") && !rename("file", "target") && !symlink("target", "file"));
    run(tool, state, "read_file", read, 0, "read_open");
    CHECK(!unlink("file") && !mkfifo("file", 0600));
    run(tool, state, "read_file", read, 0, "read_open");
    CHECK(mu_workspace_read_text(root, NULL, "file", &cancel, text, sizeof(text), &size, NULL, &error) == MU_WORKSPACE_ERROR);
    CHECK(!unlink("file") && !mkdir("file", 0700));
    run(tool, state, "read_file", read, 0, "read_directory");
    CHECK(!rmdir("file") && !symlink(".", "file"));
    run(tool, state, "read_file", read, 0, "read_open");
    CHECK(mu_workspace_read_text(root, NULL, "file", &cancel, text, sizeof(text), &size, NULL, &error) == MU_WORKSPACE_ERROR);
    CHECK(!unlink("file") && !unlink("target"));
}

static int cancelled(void *context)
{
    (void)context;
    return interrupted;
}

/* Interleave a competing writer or cancellation at the actual publication
 * boundary. Neither successful verification before rename nor an applied
 * receipt is sufficient evidence for the final verdict. */
static void delivery(const char *root)
{
    enum { RACE, LATER, SYNC, CANCEL_BEFORE, CANCEL_AFTER, SMALL, SUCCESS } trial;
    mu_cancel_t cancel = {cancelled, NULL};
    mu_workspace_id_t id;
    char stage[PATH_MAX], receipt[MU_LOCAL_OUTPUT_CAP + 1], text[32];
    mu_candidate_config_t config = {"answer", root, "reference"};
    const char *error;
    size_t n;
    int fd;
    CHECK(!mkdir("stage", 0700) && realpath("stage", stage));
    fd = open("reference", O_CREAT | O_EXCL | O_WRONLY, 0600);
    CHECK(fd >= 0 && write(fd, "ok", 2) == 2 && !close(fd));
    CHECK(mu_workspace_read_text(stage, NULL, "answer", &cancel, text, sizeof(text), &n, &id, &error)
        == MU_WORKSPACE_MISSING);
    for (trial = RACE; trial <= SUCCESS; ++trial) {
        mu_candidate_t *c = mu_candidate_open(stage, &id, &config, &cancel, &error);
        CHECK(c && !error);
        CHECK(!mu_candidate_open(stage, &id, &config, &cancel, &error) && error);
        CHECK(mu_candidate_review(c, &cancel, receipt, sizeof(receipt)) && access("answer", F_OK));
        fd = open("stage/answer", O_CREAT | O_EXCL | O_WRONLY, 0600);
        CHECK(fd >= 0 && write(fd, "ok", 2) == 2 && !close(fd));
        CHECK(mu_candidate_review(c, &cancel, receipt, 8));
        CHECK(mu_candidate_accept(c, &cancel, receipt, sizeof(receipt)) && !*receipt && access("answer", F_OK));
        CHECK(!mu_candidate_review(c, &cancel, receipt, sizeof(receipt)) && strstr(receipt, "\"ok\""));
        create_competitor = trial == RACE;
        change_after_create = trial == LATER;
        fail_directory_sync = trial == SYNC;
        interrupted = trial == CANCEL_BEFORE;
        interrupt_after_create = trial == CANCEL_AFTER;
        error = mu_candidate_accept(c, &cancel, receipt, trial == SMALL ? MU_LOCAL_OUTPUT_CAP : sizeof(receipt));
        CHECK(!create_competitor && !change_after_create && !fail_directory_sync && !interrupt_after_create);
        CHECK((trial == SUCCESS) == !error);
        CHECK(interrupted == (trial == CANCEL_BEFORE || trial == CANCEL_AFTER));
        interrupted = 0;
        if (trial == CANCEL_BEFORE || trial == SMALL) CHECK(!*receipt && access("answer", F_OK));
        else {
            CHECK(strstr(receipt, trial == RACE ? "\"applied\":false" : "\"applied\":true"));
            if (trial == SYNC) CHECK(strstr(receipt, "\"durability_confirmed\":false"));
            if (trial == LATER) CHECK(!strcmp(error, "final_check=FAIL"));
            if (trial == CANCEL_AFTER) CHECK(strstr(receipt, "cancelled_after_replace"));
            CHECK(mu_workspace_read_text(root, NULL, "answer", &cancel, text, sizeof(text), &n, NULL, &error)
                == MU_WORKSPACE_OK);
            CHECK(!strcmp(text, trial == RACE ? "other" : trial == LATER ? "later" : "ok"));
            CHECK(!unlink("answer"));
        }
        CHECK(mu_candidate_accept(c, &cancel, receipt, sizeof(receipt)) && !*receipt && access("answer", F_OK));
        CHECK(mu_candidate_review(c, &cancel, receipt, sizeof(receipt)));
        CHECK(!mu_candidate_close(c) && !unlink("stage/answer"));
    }
    CHECK(!unlink("reference") && !rmdir("stage"));
}

static int started(void *context)
{
    (void)context;
    return access("ready", F_OK) == 0;
}

static void processes(const mu_tool_adapter_t *tool, void *state, const char *exe)
{
    int high, n, status;
    char input[100];
    FILE *record;
    int descendant;
    struct rlimit saved, limit;
    CHECK(!getrlimit(RLIMIT_NOFILE, &saved) && saved.rlim_cur > 100);
    high = fcntl(STDOUT_FILENO, F_DUPFD, 100);
    CHECK(high >= 100 && !setenv("MU_TEST_PARENT", "not-for-child", 1));
    limit = saved;
    limit.rlim_cur = 96;
    CHECK(!setrlimit(RLIMIT_NOFILE, &limit));
    CHECK(!mkdir("sub", 0700) && !symlink(exe, "sub/helper"));
    n = snprintf(input, sizeof(input), "{\"command\":\"exec ./helper %d\",\"cwd\":\"sub\"}", high);
    CHECK(n > 0 && (size_t)n < sizeof(input));
    run(tool, state, "bash", input, 1, "clean child");
    CHECK(!setrlimit(RLIMIT_NOFILE, &saved) && !close(high));
    CHECK(!unlink("sub/child") && !unlink("sub/helper") && !rmdir("sub"));
    run(tool, state, "bash", "{\"command\":\"./absent\",\"cwd\":\".\"}", 0, "\"exit_code\":127");
    run(tool, state, "bash", "{\"command\":\"sleep 10\",\"cwd\":\".\"}", 0, "\"timed_out\":true");
    /* Require group escalation. A direct-child-only kill leaves the sleeping
     * descendant behind with the output pipes open. */
    invoke(tool, state, "bash",
           "{\"command\":\"trap '' TERM; sleep 5 & echo $! >child; touch ready; wait\",\"cwd\":\".\"}",
           0, "\"cancelled\":true", (mu_cancel_t){started, NULL});
    record = fopen("child", "r");
    CHECK(record && fscanf(record, "%d", &descendant) == 1 && descendant > 1 && !fclose(record));
    for (n = 0; n < 100 && !kill(descendant, 0); ++n) (void)poll(NULL, 0, 10);
    CHECK(kill(descendant, 0) < 0 && errno == ESRCH);
    CHECK(!unlink("child") && !unlink("ready"));
    CHECK(waitpid(-1, &status, WNOHANG) == -1 && errno == ECHILD);
}

int main(int argc, char **argv)
{
    char directory[] = "mu-darwin-XXXXXX", root[PATH_MAX], exe[PATH_MAX];
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 1000};
    mu_tool_adapter_t tool = mu_local_select(&selection, (mu_local_scope_t){.write=1, .exec=1, .search=1});
    void *state = NULL;
    if (argc == 2) {
        int fd;
        CHECK(fcntl(atoi(argv[1]), F_GETFD) < 0 && errno == EBADF);
        CHECK(!getenv("MU_TEST_PARENT") && getpgid(0) == getpid());
        fd = open("child", O_WRONLY | O_CREAT | O_EXCL, 0600);
        CHECK(fd >= 0 && !close(fd));
        puts("clean child");
        return 0;
    }
    CHECK(realpath(argv[0], exe));
    CHECK(mkdtemp(directory) && !chdir(directory) && getcwd(root, sizeof(root)));
    CHECK(!tool.open(tool.configuration, &state));
    files(&tool, state, root);
    delivery(root);
    processes(&tool, state, exe);
    CHECK(!tool.close(state));
    CHECK(!chdir("..") && !rmdir(directory));
    return 0;
}
