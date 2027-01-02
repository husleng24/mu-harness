#define _POSIX_C_SOURCE 200809L
#include "env.h"
#include "workspace/discovery.h"
#include "workspace/content.h"
#include "check.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/socket.h>
#endif

static int cancelled(void *ctx) { (void)ctx; return 1; }

#ifdef __linux__
typedef struct { int fd, cancel; size_t received, oversized; } peer_t;

/* Service the private socket from the poll callback so that cancellation
 * is deterministic even when a complete response is already queued. */
static int check_pending(void *context)
{
    peer_t *peer = context;
    unsigned char packet[30 + 65536 + 1];
    size_t size = 30 + 65536 + peer->oversized;
    ssize_t n = recv(peer->fd, packet, sizeof(packet), MSG_DONTWAIT | MSG_TRUNC);
    if (n < 0) { CHECK(errno == EAGAIN); return 0; }
    CHECK(!peer->received && n > 16);
    peer->received = (size_t)n;
    memcpy(packet + 16, "CLEAN\007\0\0\0\0\0\1\0\0", 14);
    packet[29] = (unsigned char)peer->oversized;
    memset(packet + 30, 'a', size - 30);
    memcpy(packet + size - 4, "FAIL", 4);
    CHECK(send(peer->fd, packet, size, 0) == (ssize_t)size);
    return peer->cancel;
}
static void check_channel(mu_env_config_t cfg)
{
    int pair[2];
    const char *args[] = {"never-launch", NULL};
    mu_env_t *env;
    mu_execution_t result;
    mu_job_status_t status;
    unsigned char page[4];
    uint64_t first;
    size_t n;
    peer_t peer = {0};
    mu_cancel_t cancel = {check_pending, &peer};
    CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    cfg.check_fd = pair[0];
    CHECK(!mu_env_open(&cfg) && !close(pair[0]) && !close(pair[1]));
    CHECK(!socketpair(AF_UNIX, SOCK_SEQPACKET, 0, pair));
    cfg.check_fd = pair[0];
    peer.fd = pair[1];
    env = mu_env_open(&cfg);
    CHECK(env && mu_env_matches(env, &cfg) && (fcntl(pair[0], F_GETFD) & FD_CLOEXEC));
    cfg.check_fd = 0;
    CHECK(!mu_env_matches(env, &cfg));
    CHECK(!mu_env_run(env, ".", args, &cancel, &result) && peer.received);
    CHECK(result.checked && result.started && result.code == 7 && !result.incomplete && !result.confined_failure);
    CHECK(result.streams[1].size + result.streams[1].omitted == 65536 && *result.log);
    CHECK(!mu_jobs_read(cfg.logs, result.log, 1, 65532, page, sizeof(page), &first, &n, &status));
    CHECK(n == 4 && !memcmp(page, "FAIL", 4) && status.code == 7 && !status.incomplete);
    peer.received = 0;
    peer.cancel = 1;
    CHECK(!mu_env_run(env, ".", args, &cancel, &result) && peer.received);
    CHECK(result.cancelled && !result.checked && result.code < 0 && result.incomplete);
    CHECK(mu_env_run(env, ".", args, &cancel, &result) && !result.checked);
    CHECK(recv(pair[1], page, sizeof(page), MSG_DONTWAIT) < 0 && errno == EAGAIN);
    CHECK(!mu_env_close(env) && !close(pair[0]) && !close(pair[1]));

    /* The largest argv exceeds the reply buffer. A check without retained
     * logs must still decode the full reply and reject one extra byte. */
    {
        char argument[MU_PROGRAM_BYTES - sizeof("never-launch")];
        const char *large[] = {"never-launch", argument, NULL};
        memset(argument, 'x', sizeof(argument) - 1);
        argument[sizeof(argument) - 1] = 0;
        CHECK(!socketpair(AF_UNIX, SOCK_SEQPACKET, 0, pair));
        peer = (peer_t){.fd=pair[1]};
        cfg.check_fd = pair[0];
        cfg.logs = NULL;
        env = mu_env_open(&cfg);
        CHECK(env && !mu_env_run(env, ".", large, &cancel, &result));
        CHECK(peer.received > MU_PROGRAM_BYTES && result.checked && result.code == 7 && !*result.log);
        peer.received = 0;
        peer.oversized = 1;
        CHECK(!mu_env_run(env, ".", args, &cancel, &result) && peer.received);
        CHECK(!result.checked && result.incomplete && !strcmp(result.error, "check_unconfirmed"));
        CHECK(mu_env_run(env, ".", args, &cancel, &result) && !result.checked);
        CHECK(!mu_env_close(env) && !close(pair[0]) && !close(pair[1]));
    }
}
#endif

static int match(void *ctx, const char *name, int directory, const mu_scan_hit_t *hit)
{
    int *seen = ctx;
    CHECK(!directory && !strcmp(name,"project-check") && hit && hit->line == 4);
    CHECK(hit->size >= 6 && !memcmp(hit->snippet,"printf",6));
    return ++*seen == 1;
}

static void background(const char *path, const mu_workspace_id_t *id)
{
    char arg[] = "a b;false", handle[MU_JOB_HANDLE];
    const char *argv[] = {"sh", "-c", "read x && printf '%s:%s' \"$1\" \"$x\"", "fixture", arg, NULL};
    const char *closed[] = {"sh", "-c", "exec 0<&-; printf ready; exec sleep 10", NULL};
    mu_cancel_t cancel = {0}, stop = {cancelled, NULL};
    mu_jobs_t *jobs = mu_jobs_log_open();
    mu_job_status_t status;
    unsigned char bytes[32];
    uint64_t first;
    size_t n, i;
    CHECK(jobs && mu_jobs_launch(jobs, ".", argv, 0, &cancel, handle) && !*handle);
    CHECK(!mu_jobs_enable_background(jobs, path, id, 5000));
    CHECK(mu_jobs_launch(jobs, ".", argv, 0, &stop, handle) && !*handle);
    CHECK(!mu_jobs_launch(jobs, ".", argv, 0, &cancel, handle));
    strcpy(arg, "changed");
    CHECK(!mu_jobs_send(jobs, handle, (const unsigned char *)"ok\n", 3, 1));
    for (i = 0; i < 2500; ++i) {
        CHECK(!mu_jobs_status(jobs, handle, &status));
        if (status.done) break;
        (void)poll(NULL, 0, 2);
    }
    CHECK(status.done && status.closed && !status.cleanup && !status.code && !status.incomplete);
    CHECK(!mu_jobs_read(jobs, handle, 0, 0, bytes, sizeof(bytes), &first, &n, &status));
    CHECK(!first && n == 12 && !memcmp(bytes, "a b;false:ok", n));
    CHECK(!mu_jobs_forget(jobs, handle) && mu_jobs_status(jobs, handle, &status));
    /* Force a broken input pipe while the peer is still running. Neither
     * queue acceptance nor a successful launch establishes consumption. */
    CHECK(!mu_jobs_launch(jobs, ".", closed, 0, &cancel, handle));
    for (i = 0; i < 2500; ++i) {
        CHECK(!mu_jobs_status(jobs, handle, &status));
        if (status.next[0] == 5 || status.done) break;
        (void)poll(NULL, 0, 2);
    }
    CHECK(status.next[0] == 5 && !status.done);
    CHECK(!mu_jobs_send(jobs, handle, (const unsigned char *)"lost", 4, 1));
    for (i = 0; i < 2500; ++i) {
        CHECK(!mu_jobs_status(jobs, handle, &status));
        if (status.done) break;
        (void)poll(NULL, 0, 2);
    }
    CHECK(status.done && status.closed && !status.cleanup && status.pending == 4);
    CHECK(status.error && !strcmp(status.error, "stdin_write") && !mu_jobs_forget(jobs, handle));
    CHECK(!mu_jobs_launch(jobs, ".", argv, 0, &cancel, handle));
    CHECK(!mu_jobs_stop_all(jobs) && !mu_jobs_status(jobs, handle, &status));
    CHECK(status.done && status.stopped && !status.cleanup && !mu_jobs_close(jobs));
    CHECK(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
}

/* Change the inspected file on the cancellation poll immediately before I/O. */
static int drift(void *context)
{
    int *calls = context;
    if (++*calls == 2) {
        int fd = open("sample", O_WRONLY | O_APPEND);
        CHECK(fd >= 0 && write(fd, "!", 1) == 1 && !close(fd));
    }
    return 0;
}

static void content(mu_env_t *env)
{
    const char source[] = "a\xc3\xa9" "def";
    mu_cancel_t run = {0}, stop = {cancelled,NULL};
    mu_text_edit_t edits[] = {{"def","a"},{"a","new"}};
    unsigned char page[8];
    char text[160] = "untouched", pattern[80], repeated[150];
    mu_file_range_t sample;
    mu_edit_result_t change;
    int calls = 0;
    CHECK(mu_env_range(env,"sample",0,&run,page,2).status == MU_RANGE_MISSING);
    CHECK(!mu_env_replace(env,"sample",NULL,source,&run).error);
    sample = mu_env_range(env,"sample",0,&run,page,3);
    CHECK(sample.status == MU_RANGE_OK && sample.size == 3 && sample.file.st_size == 6 && !sample.cleanup_error);
    CHECK(!memcmp(page,source,3) && mu_text_prefix(page,2,6) == 1 && mu_text_prefix(page,3,3) == 3);
    sample = mu_env_range(env,"sample",6,&run,page,2);
    CHECK(sample.status == MU_RANGE_OK && !sample.size);
    sample = mu_env_range(env,"sample",7,&run,page,2);
    CHECK(sample.status == MU_RANGE_OFFSET && !sample.size && sample.file.st_size == 6);
    CHECK(mu_env_range(env,"sample",0,&stop,page,2).status == MU_RANGE_CANCELLED);
    CHECK(mu_env_range(env,"sample",UINT64_MAX,&run,page,2).status == MU_RANGE_INVALID);
    CHECK(mu_env_range(env,"../sample",0,&run,page,2).status == MU_RANGE_INVALID);
    CHECK(mu_env_range(env,"link",0,&run,page,2).status == MU_RANGE_OPEN);
    CHECK(!mkdir("sub",0700) && mu_env_range(env,"sub",0,&run,page,2).status == MU_RANGE_DIRECTORY && !rmdir("sub"));
    CHECK(!link("sample","alias") && mu_env_range(env,"alias",0,&run,page,2).status == MU_RANGE_OPEN && !unlink("alias"));
    sample = mu_env_range(env,"sample",0,&(mu_cancel_t){drift,&calls},page,2);
    CHECK(sample.status == MU_RANGE_CHANGED && !sample.size && !sample.file.st_size);
    change = mu_edit_text(source,6,edits,2,&run,text,6);
    CHECK(change.error && !strcmp(change.error,"file_capacity") && !strcmp(text,"untouched"));
    change = mu_edit_text(source,6,edits,2,&stop,text,sizeof(text));
    CHECK(change.error && !strcmp(change.error,"cancelled") && !change.conflict && !strcmp(text,"untouched"));
    change = mu_edit_text(source,6,edits,2,&run,text,7);
    CHECK(!change.error && change.size == 6 && !strcmp(text,"new\xc3\xa9" "a"));
    CHECK(mu_env_replace(env,"sample",source,text,&run).error);
    CHECK(!mu_env_replace(env,"sample","a\xc3\xa9" "def!",text,&run).error);
    sample = mu_env_range(env,"sample",0,&run,page,sizeof(page));
    CHECK(sample.status == MU_RANGE_OK && sample.size == change.size && !memcmp(page,text,change.size));
    CHECK(!unlink("sample"));
    edits[1].old_text = "ef";
    change = mu_edit_text(source,6,edits,2,&run,text,sizeof(text));
    CHECK(change.error && !strcmp(change.error,"overlapping_edits") && change.conflict == 2);
    edits[1].old_text = "absent";
    change = mu_edit_text(source,6,edits,2,&run,text,sizeof(text));
    CHECK(change.error && !strcmp(change.error,"no_match") && change.conflict == 2);
    memset(pattern,'X',sizeof(pattern)); pattern[sizeof(pattern)-1] = 0;
    memset(repeated,'X',sizeof(repeated));
    edits[0] = (mu_text_edit_t){pattern,"!"};
    change = mu_edit_text(repeated,sizeof(repeated),edits,1,&run,text,sizeof(text));
    CHECK(change.error && !strcmp(change.error,"multiple_matches") && change.conflict == 1);
    repeated[sizeof(repeated)-1] = pattern[sizeof(pattern)-2] = 'Y';
    change = mu_edit_text(repeated,sizeof(repeated),edits,1,&run,text,sizeof(text));
    CHECK(!change.error && change.size == 72 && text[71] == '!' && !text[72]);
    edits[0].new_text = "\xff";
    CHECK(mu_edit_text(repeated,sizeof(repeated),edits,1,&run,text,sizeof(text)).error);
}

static void stage(const char *path, const mu_workspace_id_t *id)
{
    const char *error;
    mu_cancel_t cancel = {0};
    mu_stage_t *owner;
    CHECK(!mu_stage_open(path, id, "AGENTS.md", &cancel, &error));
    owner = mu_stage_open(path, id, "out", &cancel, &error);
#ifdef __APPLE__
    {
        mu_env_config_t cfg = {.workspace=path, .write=1, .timeout_ms=5000, .stage=owner};
        mu_env_t *env;
        mu_execution_t result;
        const char *argv[] = {"/bin/bash", "-c", "printf one > out", NULL};
        char data[8];
        size_t n;
        CHECK(owner && !error && !mu_env_open(&cfg));
        cfg.identity = id;
        cfg.logs = mu_jobs_open(path, id, 5000);
        CHECK(cfg.logs && !mu_env_open(&cfg) && !mu_jobs_close(cfg.logs));
        cfg.logs = NULL;
        env = mu_env_open(&cfg);
        CHECK(env && mu_env_replace(env, "input", NULL, "other", &cancel).error);
        CHECK(!mu_env_run(env, "dir", argv, &cancel, &result) && result.error && !result.started);
        CHECK(!mu_env_run(env, ".", argv, &cancel, &result) && !result.error);
        CHECK(mu_env_read(env, "out", &cancel, data, sizeof(data), &n, &error) == MU_WORKSPACE_OK);
        CHECK(n == 3 && !strcmp(data, "one"));
        CHECK(!mkdir("unexpected", 0700));
        {
            mu_scan_query_t q = {.directory=".",.pattern="*"};
            mu_scan_result_t status;
            CHECK(mu_workspace_scan(env,&q,&cancel,match,NULL,&status));
        }
        CHECK(!mu_env_run(env, ".", argv, &cancel, &result) && result.error && !result.started);
        CHECK(mu_env_replace(env, "out", "one", "two", &cancel).error);
        CHECK(mu_env_read(env, "out", &cancel, data, sizeof(data), &n, &error) == MU_WORKSPACE_ERROR && !n);
        CHECK(mu_env_range(env,"out",0,&cancel,(unsigned char *)data,sizeof(data)).status == MU_RANGE_OPEN);
        CHECK(!mu_env_close(env) && !mu_stage_close(owner));
        CHECK(!rmdir("unexpected") && !unlink("out"));
    }
#else
    CHECK(!owner && error && strstr(error, "No unrestricted fallback"));
#endif
}

int main(void)
{
    char path[] = MU_TEST_TMP "/env-XXXXXX", saved[4096], bytes[256];
    const char *error, *argv[] = {"/bin/sh", "project-check", "a b;false", NULL};
    const char *short_command[] = {"true", NULL};
    const char *long_command[] = {"head", "-c", "65540", "/dev/zero", NULL};
    const char *script = "test \"$1\" = 'a b;false' || exit 9\nprintf X >> effects\n"
        "i=0; while [ $i -lt 300 ]; do printf 0123456789; i=$((i+1)); done\n"
        "printf 'FAIL expected=42\\n'; exit 7\n";
    mu_cancel_t cancel = {0}, stop = {cancelled, NULL};
    mu_env_config_t cfg = {.workspace=path};
    mu_env_t *env;
    mu_execution_t result;
    mu_replacement_t effect;
    mu_job_status_t status;
    mu_workspace_id_t id;
    struct stat st;
    size_t n;
    uint64_t first;
    unsigned char page[128];
    char log[MU_JOB_HANDLE];
    CHECK(getcwd(saved, sizeof(saved)) && mkdtemp(path) && !chdir(path) && !stat(".", &st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino + 1u};
    cfg.identity = &id;
    CHECK(!mu_env_open(&cfg));
    id.inode = st.st_ino;
    env = mu_env_open(&cfg);
    CHECK(env && mu_env_replace(env, "project-check", NULL, script, &cancel).error);
    CHECK(!mu_env_run(env, ".", argv, &cancel, &result) && !result.started && result.error);
    CHECK(!mu_env_close(env) && access("project-check", F_OK));
    cfg.write = 1; cfg.timeout_ms = 5000; cfg.logs = mu_jobs_log_open();
    CHECK(cfg.logs && !mu_jobs_background(cfg.logs));
    {
        uint64_t deadline = UINT64_MAX;
        cfg.work_deadline_ms = &deadline;
        CHECK(!mu_env_open(&cfg)); /* Requires a repository lease. */
        cfg.work_deadline_ms = NULL;
    }
#ifdef __linux__
    check_channel(cfg);
#endif
    env = mu_env_open(&cfg);
    CHECK(env && !symlink("other", "link"));
    content(env);
    CHECK(mu_env_replace(env, "link", NULL, script, &cancel).error && access("other", F_OK));
    CHECK(mu_env_replace(env, "../escape", NULL, script, &cancel).error);
    effect = mu_env_replace(env, "project-check", NULL, script, &cancel);
    CHECK(!effect.error && effect.applied == 1 && effect.durable && !effect.pending);
    CHECK(mu_env_replace(env, "project-check", NULL, "wrong", &cancel).error);
    CHECK(mu_env_replace(env, "project-check", "wrong", "changed", &cancel).error);
    CHECK(mu_env_read(env, "project-check", &cancel, bytes, 4, &n, &error) == MU_WORKSPACE_ERROR && !n);
    CHECK(mu_env_read(env, "project-check", &cancel, bytes, sizeof(bytes), &n, &error) == MU_WORKSPACE_OK);
    CHECK(n == strlen(script) && !strcmp(bytes, script));
    {
        mu_scan_query_t q = {.directory=".",.pattern="project-*",.literal="FAIL"};
        mu_scan_result_t coverage;
        int seen = 0;
        CHECK(!mu_workspace_scan(env,&q,&cancel,match,&seen,&coverage) && seen==1 && !coverage.truncated);
        CHECK(!mu_workspace_scan(env,&q,&cancel,match,&seen,&coverage) && seen==2 && coverage.truncated && coverage.gap_reason);
        CHECK(mu_workspace_scan(env,&q,&stop,match,&seen,&coverage) && seen==2);
    }
    CHECK(!mu_env_run(env, ".", argv, &stop, &result) && result.cancelled && !result.started);
    CHECK(!mu_env_run(env, "..", argv, &cancel, &result) && result.error && !result.started);
    CHECK(!mu_env_run(env, ".", argv, &cancel, &result));
    CHECK(result.started && result.code == 7 && result.error && *result.log && !result.incomplete);
    CHECK(!result.confined_failure && !result.repository_settled);
    CHECK(result.streams[0].omitted && !memcmp(result.streams[0].bytes, "01234", 5));
    strcpy(log, result.log);
    {
        mu_log_span_t span = {.offset=3000,.length=17};
        strcpy(span.job,log);
        CHECK(!mu_env_analyze(env,&span,".",argv,&cancel,&result));
        CHECK(!result.started && result.error && !strcmp(result.error,"evidence_disabled"));
    }
    CHECK(!mu_env_run(env, ".", short_command, &cancel, &result) && !result.error && !*result.log);
    CHECK(!mu_jobs_page(cfg.logs, log, 0, 0, "FAIL", page, sizeof(page), &first, &n, &status));
    CHECK(first == 3000 && n == 17 && !memcmp(page, "FAIL expected=42\n", n) && status.code == 7);
    CHECK(mu_env_read(env, "effects", &cancel, bytes, sizeof(bytes), &n, &error) == MU_WORKSPACE_OK);
    CHECK(n == 1 && bytes[0] == 'X');
    effect = mu_env_replace(env, "effects", "X", "Y", &cancel);
    CHECK(!effect.error && effect.applied == 1 && effect.durable);
    CHECK(mu_env_replace(env, "effects", "Y", "\xff", &cancel).error);
    CHECK(!mu_env_run(env, ".", long_command, &cancel, &result) && !result.error && *result.log);
    CHECK(!mu_jobs_read(cfg.logs, result.log, 0, 0, page, sizeof(page), &first, &n, &status));
    CHECK(first == 4 && n == sizeof(page) && !status.incomplete && status.next[0] == 65540);
    CHECK(mu_jobs_page(cfg.logs, result.log, 0, 0, "", page, sizeof(page), &first, &n, &status));
    CHECK(!mu_env_run(env, ".", long_command, &cancel, &result) && !result.error);
    error = mu_jobs_status(cfg.logs, log, &status);
    CHECK(error && !strcmp(error, "Expired foreground log"));
    CHECK(!mu_env_close(env) && !mu_jobs_close(cfg.logs));
    CHECK(!unlink("link"));
    background(path, &id);
    stage(path, &id);
    CHECK(!unlink("effects") && !unlink("project-check") && !chdir(saved) && !rmdir(path));
    return 0;
}
