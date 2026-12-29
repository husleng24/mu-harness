#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "actions/jobs.h"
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
    /* The receipt includes hexadecimal handles. Use a marker that cannot
     * occur in a legitimate handle when checking that input stays private. */
    CHECK(!mu_jobs_input(jobs, job, bytes("PTY_INPUT\n"), 0));
    s = settled(jobs);
    CHECK(s.pty && s.launched && s.code == 0 && !s.incomplete && !s.timeout);
    CHECK(mu_jobs_read(jobs, job, 1, 0, data, MU_JOB_LOG, &first, &n, &s));
    CHECK(!mu_jobs_read(jobs, job, 0, 0, data, MU_JOB_LOG, &first, &n, &s));
    data[n] = 0;
    CHECK(strstr((char *)data, "received=PTY_INPUT"));
    CHECK(!mu_jobs_record(jobs, &receipt) && !receipt.live && strstr(receipt.resources, job));
    CHECK(!strstr(receipt.resources, "PTY_INPUT") && !strstr(receipt.resources, "received="));
}

static void foreground(mu_jobs_t *jobs)
{
    mu_tool_adapter_t adapter;
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 5000, .expected = &identity};
    mu_local_scope_t scope = {.exec = 1, .jobs = jobs};
    mu_request_t r = {.id = 2, .kind = MU_ACTION_REQUEST};
    mu_tool_output_t out;
    mu_job_page_t page = {.start = 7};
    unsigned char saved[MU_LOCAL_OUTPUT_CAP];
    mu_bytes_t receipt;
    mu_json_t json = {0};
    char text[256], later[2][MU_JOB_HANDLE];
    const char *id;
    yyjson_val *value;
    void *owner;
    size_t i;
    const char *invalid[] = {
        "{}", "{\"argv\":[],\"cwd\":\".\",\"pty\":false}", "{\"argv\":[\"\"],\"cwd\":\".\",\"pty\":false}",
        "{\"argv\":[1],\"cwd\":\".\",\"pty\":false}", "{\"argv\":[\"echo\"],\"cwd\":\"../\",\"pty\":false}",
        "{\"argv\":[\"echo\"],\"cwd\":\"/tmp\",\"pty\":false}",
        "{\"argv\":[\"echo\"],\"cwd\":\".\",\"env\":{},\"pty\":true}",
        "{\"argv\":[\"echo\",\"a\\u0000b\"],\"cwd\":\".\",\"pty\":true}",
        "{\"argv\":[\"echo\"],\"cwd\":\".\"}", "{\"command\":\"echo\",\"cwd\":\".\",\"pty\":false}"
    };
    adapter = mu_local_select(&selection, scope);
    CHECK(!adapter.open(adapter.configuration, &owner));
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        mu_action_t action = {1, bytes("start_process"), bytes(invalid[i])};
        CHECK(adapter.validate(owner, &action));
    }
    r.data.action.action = (mu_action_t){1, bytes("bash"), bytes("{\"command\":"
        "\"head -c 2049 /dev/zero >&2; echo FAIL_AFTER_PREFIX >&2; exit 1\",\"cwd\":\".\"}")};
    CHECK(!adapter.validate(owner, &r.data.action.action));
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    id = mu_json_string(yyjson_obj_get(value, "log_job"));
    CHECK(id && yyjson_is_true(yyjson_obj_get(value, "stderr_truncated")));
#ifndef MU_EXPERIMENT_HEAD_BYTES
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(value, "stderr_tail"), "text"),
                            "\\x00FAIL_AFTER_PREFIX\n"));
    CHECK(!yyjson_obj_get(value, "stdout_tail"));
#endif
    CHECK(snprintf(text, sizeof(text), "{\"job\":\"%s\",\"stream\":\"stderr\",\"offset\":2049,\"limit\":100}", id) > 0);
    mu_json_close(&json);
    r.id = 4;
    r.data.action.action = (mu_action_t){1, bytes("read_job"), bytes(text)};
    CHECK(mu_local_request(bytes("read_job"), scope) == MU_LOCAL_LOG && mu_local_is_reader(bytes("read_job")));
    CHECK(!adapter.validate(owner, &r.data.action.action));
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    value = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(value, "stream"), "stderr"));
    CHECK(strstr(mu_json_string(yyjson_obj_get(value, "escaped_bytes")), "FAIL_AFTER_PREFIX"));
    CHECK(yyjson_get_uint(yyjson_obj_get(value, "exit_code")) == 1);
    mu_json_close(&json);
    CHECK(out.output.size <= sizeof(saved));
    memcpy(saved, out.output.data, out.output.size);
    receipt = (mu_bytes_t){saved, out.output.size};
    /* A command with no missing bytes must not displace the earlier log. */
    r.id = 6;
    r.data.action.action = (mu_action_t){1, bytes("bash"), bytes("{\"command\":\"true\",\"cwd\":\".\"}")};
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    r.id = 8;
    r.data.action.action = (mu_action_t){1, bytes("read_job"), bytes(text)};
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(out.output.size == receipt.size && !memcmp(out.output.data, receipt.data, receipt.size));
    /* Re-reading the first log after the second did not refresh its age. */
    for (i = 0; i < 2; ++i) {
        r.id += 2;
        r.data.action.action = (mu_action_t){1, bytes("bash"),
            bytes("{\"command\":\"head -c 2049 /dev/zero\",\"cwd\":\".\"}")};
        CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
        CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        id = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), "log_job"));
        CHECK(id && strlen(id) == MU_JOB_HANDLE - 1);
        strcpy(later[i], id);
        mu_json_close(&json);
        if (!i) {
            r.id += 2;
            r.data.action.action = (mu_action_t){1, bytes("read_job"), bytes(text)};
            CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
            CHECK(out.output.size == receipt.size && !memcmp(out.output.data, receipt.data, receipt.size));
        }
    }
    r.id += 2;
    r.data.action.action = (mu_action_t){1, bytes("read_job"), bytes(text)};
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(out.output.size == strlen("Expired foreground log") &&
          !memcmp(out.output.data, "Expired foreground log", out.output.size));
    CHECK(strcmp(later[0], later[1]) && !mu_jobs_forget(jobs, later[1]) && !mu_jobs_forget(jobs, later[0]));
    /* The bounded list of recent retirements no longer proves expiry. */
    r.id += 2;
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(out.output.size == strlen("Unknown or expired job handle") &&
          !memcmp(out.output.data, "Unknown or expired job handle", out.output.size));
    CHECK(!adapter.close(owner));
    CHECK(mu_job_page_decode(bytes(text), receipt, NULL));
    CHECK(mu_job_page_decode(bytes("{}"), receipt, &page) && page.start == 7);
    CHECK(mu_job_page_decode(bytes(text), bytes("{}"), &page) && page.start == 7);
    CHECK(!mu_job_page_decode(bytes(text), receipt, &page));
    memset(saved, 0, sizeof(saved));
    CHECK(strlen(page.job) == MU_JOB_HANDLE - 1 && strstr(text, page.job));
    CHECK(page.stream == 1 && !page.pty && !page.incomplete);
    CHECK(page.offset == 2049 && page.start == page.offset && page.next == page.end);
    CHECK(page.end - page.start == strlen("FAIL_AFTER_PREFIX\n"));
}
static int stopped(void *context) { (void)context; return 1; }

static void seek_pages(void)
{
    static const struct {
        const char *offset, *expected;
        uint64_t available, start;
        size_t size;
    } cases[] = {
        {"{\"from\":0,\"find\":\"FAIL\"}", "FAIL-A", 4107, 65534, 6},
        {"{\"from\":65535,\"find\":\"FAIL\"}", "FAIL-B", 65535, 65541, 6},
        {"{\"from\":4107,\"find\":\"\\nF\"}", "\\x0aFAIL-", 4107, 65540, 6},
        {"{\"from\":0,\"find\":\"LOST\"}", "", 4107, 69643, 0},
        {"{\"from\":0,\"find\":\"fail\"}", "", 4107, 69643, 0},
        {"{\"from\":69643,\"find\":\"FAIL\"}", "", 69643, 69643, 0}
    };
    const char *invalid[] = {"{}", "-1", "1.0", "{\"from\":0,\"find\":\"\"}", "{\"from\":-1,\"find\":\"A\"}",
        "{\"from\":0,\"find\":\"1234567\"}", "{\"from\":0,\"find\":\"a\\u0000b\"}", "{\"from\":0,\"find\":\"A\",\"from\":1}",
        "{\"from\":0,\"find\":\"A\",\"extra\":true}", "{\"from\":0,\"find\":\"\\u03bc\\u03bc\\u03bc\\u03bc\"}"};
    mu_local_selection_t selection = {.workspace=root, .expected=&identity, .process_timeout_ms=5000};
    mu_jobs_t *logs = mu_jobs_log_open();
    mu_tool_adapter_t adapter = mu_local_select(&selection, (mu_local_scope_t){.exec=1, .jobs=logs});
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_tool_output_t out;
    mu_job_page_t page;
    mu_json_t json = {0};
    mu_job_status_t status;
    char id[MU_JOB_HANDLE], text[512];
    const char *handle;
    const char *format = "{\"job\":\"%s\",\"stream\":\"stdout\",\"offset\":%s,\"limit\":6}";
    size_t i;
    void *owner;
    CHECK(logs && !mu_jobs_background(logs) && !adapter.open(adapter.configuration, &owner));
    /* The first hit crosses the ring boundary, with binary padding before
     * and after it. Neither the prefix nor the failure tail includes it. */
    r.data.action.action = (mu_action_t){1, bytes("bash"), bytes("{\"command\":\"printf LOST; head -c 65530 /dev/zero; "
        "printf 'FAIL-A\\\\nFAIL-B'; head -c 4096 /dev/zero; exit 7\",\"cwd\":\".\"}")};
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_ERROR);
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    handle = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), "log_job"));
    CHECK(handle && strlen(handle) == sizeof(id)-1);
    strcpy(id, handle);
    mu_json_close(&json);
    CHECK(mu_jobs_stop(logs, id) && mu_jobs_input(logs, id, bytes("replace"), 0));
    r.data.action.action = (mu_action_t){1, bytes("read_job"), {0}};
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        CHECK(snprintf(text, sizeof(text), format, id, invalid[i]) > 0);
        r.data.action.action.arguments = bytes(text);
        CHECK(adapter.validate(owner, &r.data.action.action));
    }
    for (i = 0; i < sizeof(cases)/sizeof(*cases); ++i) {
        yyjson_val *value;
        r.id += 2;
        CHECK(snprintf(text, sizeof(text), format, id, cases[i].offset) > 0);
        r.data.action.action.arguments = bytes(text);
        CHECK(!adapter.validate(owner, &r.data.action.action));
        CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
        CHECK(!mu_job_page_decode(bytes(text), out.output, &page));
        CHECK(page.searched && page.matched == (cases[i].size != 0) && !page.incomplete);
        CHECK(page.available == cases[i].available && page.start == cases[i].start);
        CHECK(page.next == page.start + cases[i].size && page.end == 69643);
        CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        value = yyjson_doc_get_root(json.doc);
        CHECK(yyjson_get_uint(yyjson_obj_get(value, "retained_from")) == 4107);
        CHECK(yyjson_get_uint(yyjson_obj_get(value, "exit_code")) == 7);
        CHECK(yyjson_equals_str(yyjson_obj_get(value, "escaped_bytes"), cases[i].expected));
        mu_json_close(&json);
    }
    for (i = 256; i <= 257; ++i) {
        int n = snprintf(text, sizeof(text), "{\"job\":\"%s\",\"stream\":\"stdout\","
            "\"offset\":{\"from\":0,\"find\":\"%*s\"},\"limit\":4096}", id, (int)i, "");
        CHECK(n > 0 && (size_t)n < sizeof(text));
        r.data.action.action.arguments = bytes(text);
        CHECK(adapter.validate(owner, &r.data.action.action) == (i > 256));
    }
    CHECK(snprintf(text, sizeof(text), "{\"job\":\"%s\",\"stream\":\"stdout\","
        "\"offset\":{\"from\":0,\"find\":\"FAIL\"},\"limit\":4096}", id) > 0);
    r.data.action.action.arguments = bytes(text);
    r.id += 2;
    CHECK(!adapter.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    CHECK(out.output.size > 4096 && out.output.size <= MU_LOCAL_OUTPUT_CAP);
    CHECK(!mu_job_page_decode(bytes(text), out.output, &page) && page.matched && page.next == page.start+4096);
    r.id += 2;
    CHECK(!adapter.execute(owner, &r, &(mu_cancel_t){stopped, NULL}, &out) && out.status == MU_ACTION_ERROR);
    CHECK(!adapter.close(owner));
    CHECK(!mu_jobs_status(logs, id, &status) && status.done);
    CHECK(!mu_jobs_forget(logs, id));
    handle = mu_jobs_status(logs, id, &status);
    CHECK(handle && !strcmp(handle, "Expired foreground log"));
    CHECK(!mu_jobs_close(logs));
}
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
    seek_pages();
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
