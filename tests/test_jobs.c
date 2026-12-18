#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "tools/jobs.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include <errno.h>
#include <poll.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static char root[] = MU_TEST_TMP "/mu-jobs-XXXXXX";
static mu_workspace_id_t identity;
static char job[MU_JOB_HANDLE];
static unsigned char data[MU_JOB_LOG + 1u];
static mu_cancel_t cancel;

static mu_bytes_t bytes(const char *text) { return (mu_bytes_t){(const unsigned char *)text, strlen(text)}; }
static mu_job_status_t settled(mu_jobs_t *jobs)
{
    uint64_t deadline = mu_posix_now_ms() + 5000;
    for (;;) {
        mu_job_status_t s;
        CHECK(!mu_jobs_status(jobs, job, &s));
        if (s.done) { CHECK(!s.cleanup); return s; }
        CHECK(mu_posix_now_ms() < deadline);
        (void)poll(NULL, 0, 2);
    }
}

static void logs(mu_jobs_t *jobs)
{
    mu_job_status_t s;
    uint64_t first;
    size_t n;
    int i;
    const char *args = "{\"argv\":[\"sh\",\"-c\",\"head -c 131073 /dev/zero & "
        "head -c 131073 /dev/zero >&2; wait; printf END; printf ERR >&2; exit 7\"],\"cwd\":\".\",\"pty\":false}";
    CHECK(!mu_jobs_start(jobs, bytes(args), &cancel, job));
    s = settled(jobs);
    CHECK(s.code == 7 && !s.timeout && !s.incomplete);
    for (i = 0; i < 2; ++i) {
        CHECK(!mu_jobs_read(jobs, job, i, 0, data, MU_JOB_LOG, &first, &n, &s));
        CHECK(first == 131076 - MU_JOB_LOG && n == MU_JOB_LOG && s.next[i] == first + n);
        CHECK(!memcmp(data + n - 3, i ? "ERR" : "END", 3));
        CHECK(!mu_jobs_read(jobs, job, i, 131073, data, 2, &first, &n, &s));
        CHECK(n == 2 && first == 131073 && !memcmp(data, i ? "ER" : "EN", 2));
        CHECK(mu_jobs_read(jobs, job, i, 131077, data, 1, &first, &n, &s));
    }
    CHECK(!mu_jobs_forget(jobs, job));
    CHECK(mu_jobs_status(jobs, job, &s) && mu_jobs_stop(jobs, job));
}

static void interact(mu_jobs_t *jobs)
{
    static const char pipe[] = "{\"argv\":[\"cat\"],\"cwd\":\".\",\"pty\":false}";
    static const char pty[] = "{\"argv\":[\"sh\",\"-c\",\"test -t 0 && test -t 1 && test -t 2 && "
        "read x && printf 'received=%s' \\\"$x\\\" >&2\"],\"cwd\":\".\",\"pty\":true}";
    mu_job_status_t s;
    size_t n;
    uint64_t first;
    mu_receipt_t receipt = {0};
    CHECK(!mu_jobs_start(jobs, bytes(pipe), &cancel, job));
    CHECK(!mu_jobs_record(jobs, &receipt) && receipt.live == 1 && strstr(receipt.resources, job));
    CHECK(!mu_jobs_input(jobs, job, bytes("line\n"), 1));
    CHECK(mu_jobs_input(jobs, job, bytes("extra"), 0));
    s = settled(jobs);
    CHECK(!s.code && !s.pending && s.closed && !s.pty);
    CHECK(!mu_jobs_read(jobs, job, 0, 0, data, MU_JOB_LOG, &first, &n, &s));
    CHECK(n == 5 && !memcmp(data, "line\n", 5));
    CHECK(!mu_jobs_start(jobs, bytes(pty), &cancel, job));
    CHECK(mu_jobs_input(jobs, job, bytes(""), 1));
    CHECK(!mu_jobs_input(jobs, job, bytes("abcd\n"), 0));
    s = settled(jobs);
    CHECK(s.pty && s.launched && s.code == 0 && !s.incomplete && !s.timeout);
    CHECK(mu_jobs_read(jobs, job, 1, 0, data, MU_JOB_LOG, &first, &n, &s));
    CHECK(!mu_jobs_read(jobs, job, 0, 0, data, MU_JOB_LOG, &first, &n, &s));
    data[n] = 0;
    CHECK(strstr((char *)data, "received=abcd"));
    CHECK(!mu_jobs_record(jobs, &receipt) && !receipt.live && !strstr(receipt.resources, "abcd"));
}

static void foreground(mu_jobs_t *jobs)
{
    mu_tool_adapter_t adapter;
    mu_local_selection_t selection = {.config = {root, 5000}, .expected = &identity};
    mu_local_scope_t scope = {.exec = 1, .jobs = jobs};
    mu_request_t r = {.id = 2, .kind = MU_ACTION_REQUEST};
    mu_tool_output_t out;
    mu_json_t json = {0};
    char text[256];
    const char *id;
    yyjson_val *value;
    void *owner;
    adapter = mu_local_select(&selection, scope);
    CHECK(!adapter.open(adapter.configuration, &owner));
    r.data.action.action = (mu_action_t){1, bytes("run_process"), bytes("{\"argv\":[\"sh\",\"-c\","
        "\"head -c 2049 /dev/zero >&2; echo FAIL_AFTER_PREFIX >&2; exit 1\"],\"cwd\":\".\"}")};
    CHECK(!adapter.validate(owner, &r.data.action.action));
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    id = mu_json_string(yyjson_obj_get(value, "log_job"));
    CHECK(id && yyjson_is_true(yyjson_obj_get(value, "stderr_truncated")));
    CHECK(snprintf(text, sizeof(text), "{\"job\":\"%s\",\"stream\":\"stderr\",\"offset\":2049,\"limit\":100}", id) > 0);
    mu_json_close(&json);
    r.id = 4;
    r.data.action.action = (mu_action_t){1, bytes("read_job"), bytes(text)};
    CHECK(mu_local_request(bytes("read_job"), scope) == MU_LOCAL_LOG && mu_local_is_reader(bytes("read_job")));
    CHECK(!adapter.validate(owner, &r.data.action.action));
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(strstr(mu_json_string(yyjson_obj_get(value, "escaped_bytes")), "FAIL_AFTER_PREFIX"));
    CHECK(yyjson_get_uint(yyjson_obj_get(value, "exit_code")) == 1);
    mu_json_close(&json);
    CHECK(!adapter.close(owner));
}
static int stopped(void *context) { (void)context; return 1; }
int main(void)
{
    static const char sleep[] = "{\"argv\":[\"sleep\",\"10\"],\"cwd\":\".\",\"pty\":false}";
    static const char missing[] = "{\"argv\":[\"./missing\"],\"cwd\":\".\",\"pty\":false}";
    struct stat st;
    mu_jobs_t *jobs;
    mu_job_status_t s;
    char stale[MU_JOB_HANDLE];
    CHECK(mkdtemp(root) && !stat(root, &st));
    identity = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    jobs = mu_jobs_open(root, &identity, 4000);
    CHECK(jobs);
    CHECK(mu_jobs_start(jobs, bytes(sleep), &(mu_cancel_t){stopped, NULL}, job) && !job[0]);
    logs(jobs);
    interact(jobs);
    foreground(jobs);
    CHECK(mu_jobs_start(jobs, bytes(missing), &cancel, job) && *job);
    CHECK(!settled(jobs).launched);
    CHECK(!mu_jobs_start(jobs, bytes(sleep), &cancel, job));
    CHECK(mu_jobs_forget(jobs, job));
    strcpy(stale, job);
    CHECK(!mu_jobs_stop_all(jobs));
    s = settled(jobs);
    CHECK(s.stopped && s.signal && !mu_jobs_close(jobs));
    jobs = mu_jobs_open(root, &identity, 100);
    CHECK(jobs && mu_jobs_status(jobs, stale, &s));
    CHECK(!mu_jobs_start(jobs, bytes(sleep), &cancel, job));
    CHECK(settled(jobs).timeout && !mu_jobs_close(jobs));
    CHECK(waitpid(-1, NULL, WNOHANG) < 0 && errno == ECHILD);
    CHECK(!rmdir(root));
    puts("jobs: offsets, wraparound, foreground tail, pipes, PTY, stop, deadline and ownership passed");
    return 0;
}
