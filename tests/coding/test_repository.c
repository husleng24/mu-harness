#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "repository.h"
#include "task.h"
#include "submission.h"
#ifdef MU_WITH_STORE
#include "workspace/target.h"
#endif
#include "shared/json.h"
#include "platform/clock.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static mu_cancel_t running;
/* Inject missing acknowledgements, never synthesize log or patch bytes. */
static int incomplete, lost_receipt, fail_sync, fail_cleanup, fail_reap;
static int fail_close;
int __real_mu_env_close(mu_env_t *env);
int __wrap_mu_env_close(mu_env_t *env)
{
    if (env && fail_close) {
        fail_close = 0;
        return 1;
    }
    return __real_mu_env_close(env);
}

pid_t __real_waitpid(pid_t pid, int *status, int options);

pid_t __wrap_waitpid(pid_t pid, int *status, int options)
{
    if (fail_reap) {
        errno = EIO;
        return -1;
    }
    return __real_waitpid(pid, status, options);
}

int __real_fsync(int fd);

int __wrap_fsync(int fd)
{
    struct stat st;
    if (fail_cleanup || (fail_sync && !fstat(fd, &st) && S_ISDIR(st.st_mode))) {
        errno = EIO;
        return -1;
    }
    return __real_fsync(fd);
}

int __real_unlinkat(int fd, const char *path, int flags);

int __wrap_unlinkat(int fd, const char *path, int flags)
{
    if (fail_cleanup) {
        errno = EIO;
        return -1;
    }
    return __real_unlinkat(fd, path, flags);
}

const char *__real_mu_jobs_read(mu_jobs_t *, const char *, int, uint64_t, unsigned char *, size_t, uint64_t *,
                                size_t *, mu_job_status_t *);

const char *__wrap_mu_jobs_read(mu_jobs_t *logs, const char *id, int stream, uint64_t offset,
                                unsigned char *bytes_out, size_t cap, uint64_t *first, size_t *size,
                                mu_job_status_t *status)
{
    const char *error = __real_mu_jobs_read(logs, id, stream, offset, bytes_out, cap, first, size, status);
    if (incomplete && !error) status->incomplete = 1;
    return error;
}

mu_replacement_t __real_mu_env_replace(mu_env_t *, const char *, const char *, const char *,
                                               const mu_cancel_t *);

mu_replacement_t __wrap_mu_env_replace(mu_env_t *env, const char *path, const char *before,
                                               const char *after, const mu_cancel_t *cancel)
{
    mu_replacement_t effect = __real_mu_env_replace(env, path, before, after, cancel);
    if (lost_receipt) {
        CHECK(effect.applied == 1 && effect.durable && !strcmp(path, "changes.patch"));
        effect = (mu_replacement_t){.applied = -1, .error = "acknowledgement lost"};
    }
    return effect;
}

static mu_workspace_id_t identity(const char *path)
{
    struct stat st;
    CHECK(!stat(path, &st));
    return (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
}

static mu_bytes_t bytes(const char *s)
{
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}

static int equal(mu_bytes_t v, const char *s)
{
    return v.size == strlen(s) && !memcmp(v.data, s, v.size);
}

static void show(const mu_execution_t *r)
{
    fprintf(stderr, "launcher started=%d code=%d errno=%d error=%s stderr=%.*s\n", r->started, r->code,
            r->launch_errno, r->error ? r->error : "none", (int)r->streams[1].size, r->streams[1].bytes);
}

static mu_execution_t shell(mu_env_t *env, const char *script)
{
    const char *argv[] = {"/bin/bash", "-ec", script, NULL};
    mu_execution_t r;
    CHECK(!mu_env_run(env, ".", argv, &running, &r));
    if (r.error) show(&r);
    CHECK(!r.error && r.started && !r.code && !r.incomplete);
    return r;
}

static int stop(void *context)
{
    return mu_posix_now_ms() >= *(uint64_t *)context;
}

static int published(void *context)
{
    return !access(context, F_OK);
}

static void selection(mu_env_config_t cfg, int repository)
{
    mu_local_selection_t local = {.workspace = cfg.workspace,
                                  .expected = cfg.identity,
                                  .process_timeout_ms = 5000,
                                  .runtime = repository ? cfg.runtime : NULL};
    mu_tool_adapter_t tools = mu_local_select(&local, (mu_local_scope_t){.write = 1, .exec = 1});
    mu_action_t proposal = {
        1, bytes("bash"),
        bytes("{\"command\":\"true\",\"cwd\":\".\",\"evidence\":{"
              "\"job\":\"0123456789abcdef\",\"stream\":\"stdout\",\"offset\":0,\"length\":1}}")};
    void *state;
    CHECK(!tools.open(tools.configuration, &state));
    CHECK((tools.validate(state, &proposal) == 0) == repository);
    if (repository) {
        mu_json_t json = {0};
        mu_tool_output_t out;
        mu_request_t request = {.id = 1, .kind = MU_ACTION_REQUEST};
        yyjson_val *d;
        request.data.action.action = proposal;
        CHECK(!tools.execute(state, &request, &running, &out) && out.status == MU_ACTION_ERROR);
        CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        d = yyjson_obj_get(yyjson_doc_get_root(json.doc), "disclosure");
        CHECK(yyjson_is_false(yyjson_obj_get(d, "sampled")) && yyjson_is_false(yyjson_obj_get(d, "prepared")));
        CHECK(yyjson_is_null(yyjson_obj_get(d, "end")) && yyjson_is_null(yyjson_obj_get(d, "incomplete")));
        mu_json_close(&json);
    }
    proposal.arguments = bytes("{\"command\":\"true\",\"cwd\":\".\",\"evidence\":{\"job\":\"0123456789abcdef\","
                               "\"stream\":\"stderr\",\"offset\":18446744073709551615,\"length\":2}}");
    CHECK(tools.validate(state, &proposal));
    proposal.arguments = bytes("{\"command\":\"true\",\"cwd\":\".\",\"test\":true}");
    CHECK(tools.validate(state, &proposal));
    CHECK(!tools.close(state));
}

static void interrupted_check(mu_env_config_t cfg, int native)
{
    mu_receipt_t receipt = {.native=native};
    mu_local_selection_t local = {.workspace=cfg.workspace, .expected=cfg.identity,
                                  .process_timeout_ms=3000, .runtime=cfg.runtime};
    mu_tool_adapter_t tools = mu_local_select(&local, (mu_local_scope_t){.write=1, .exec=1, .receipt=&receipt});
    mu_request_t req = {.id=42, .kind=MU_ACTION_REQUEST};
    mu_action_t *action = &req.data.action.action;
    mu_tool_output_t out;
    mu_json_t json = {0};
    yyjson_val *root;
    void *owner;
    CHECK(!tools.open(tools.configuration, &owner));
    action->name = bytes("bash");
    action->arguments = bytes("{\"command\":\"true\",\"cwd\":\".\",\"test\":1}");
    CHECK(tools.validate(owner, action));
    action->arguments = native ?
        bytes("{\"cwd\":\".\",\"command\":\"echo before > /scratch/tag; printf partial; sleep 15\",\"test\":true}") :
        bytes("{\"cwd\":\".\",\"command\":\"echo before > /scratch/tag; printf partial; sleep 15\"}");
    CHECK(!tools.validate(owner, action) && !tools.execute(owner, &req, &running, &out));
    CHECK(out.status == MU_ACTION_ERROR && receipt.confined_request == (native ? 42u : 0u));
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_is_true(yyjson_obj_get(root, "timed_out")) && yyjson_equals_str(yyjson_obj_get(root, "stdout"), "partial"));
    CHECK(native ? yyjson_is_true(yyjson_obj_get(root, "repository_settled")) : !yyjson_obj_get(root, "repository_settled"));
    mu_json_close(&json);
    if (native) {
        mu_receipt_reset_attempt(&receipt);
        ++req.id;
        action->arguments = bytes("{\"cwd\":\".\",\"command\":\"test $(cat /scratch/tag) = before && "
            "echo pass > sample_py.py && python3 -B -m py_compile sample_py.py && "
            "test ! -e __pycache__ && test -d /scratch/pycache/workspace && rm sample_py.py\",\"test\":true}");
        CHECK(!tools.validate(owner, action) && !tools.execute(owner, &req, &running, &out));
        CHECK(out.status == MU_ACTION_OK && !receipt.confined_request);
    }
    CHECK(!tools.close(owner));
}

static void controls(mu_env_config_t cfg, const char *group)
{
    const char *why;
    mu_env_t *env;
    mu_execution_t r;
    mu_log_span_t span = {.offset = 0, .length = 4};
    const char *read[] = {"/bin/bash", "-ec", "if echo bad >>/evidence; then exit 8; fi; cat /evidence", NULL};
    const char *loop[] = {"/bin/sh", "-ec", "setsid sleep 30 & wait", NULL};
    uint64_t deadline;
    char data[16];
    size_t n;
    selection(cfg, 0);
    selection(cfg, 1);
    interrupted_check(cfg, 0);
    interrupted_check(cfg, 1);
    {
        mu_env_config_t reader = cfg;
        reader.timeout_ms = 0;
        CHECK(reader.write && !mu_env_open(&reader));
        reader.write = 0;
        reader.logs = mu_jobs_log_open();
        CHECK(reader.logs && !mu_env_open(&reader) && !mu_jobs_close(reader.logs));
        reader.logs = NULL;
        env = mu_env_open(&reader);
        CHECK(env && !mu_env_run(env, ".", (const char *const[]){"true", NULL}, &running, &r));
        CHECK(!r.started && r.error && !strcmp(r.error, "execution_disabled") && !mu_env_close(env));
    }
    /* Reject a lease that stopped satisfying admission after open. */
    env = mu_env_open(&cfg);
    CHECK(env && !chmod(cfg.workspace, 0755));
    CHECK(!mu_env_run(env, ".", (const char *const[]){"true", NULL}, &running, &r));
    CHECK(!r.started && !r.confined_failure && !r.repository_settled && r.error &&
          strstr(r.error, "no unrestricted fallback"));
    CHECK(!chmod(cfg.workspace, 0700) && !mu_env_close(env));
    CHECK(!mu_runtime_open(cfg.workspace, cfg.workspace, group, 0, &why) && why);
    CHECK(!mu_runtime_open(cfg.workspace, "/tmp/invalid", "/tmp", 0, &why) && why);
    cfg.timeout_ms = 30001;
    CHECK(!mu_env_open(&cfg));
    cfg.timeout_ms = 10000;
    cfg.logs = mu_jobs_open(cfg.workspace, cfg.identity, 1000);
    CHECK(cfg.logs && !mu_env_open(&cfg) && !mu_jobs_close(cfg.logs));
    cfg.logs = mu_jobs_log_open();
    CHECK(cfg.logs && (env = mu_env_open(&cfg)));
    shell(env, "test $(id -u) = 1000; test -z \"${PRIVATE_TOKEN-}\"; test ! -e /proc; test ! -e /sys; "
               "test ! -e /tmp; test ! -e /evidence; test ! -e /workspace/private; test ! -e /workspace/.git; "
               "if touch /outside 2>/dev/null || touch /runtime/extra 2>/dev/null; then exit 5; fi; "
               "ln -s /etc/passwd alias; test ! -e alias; "
               "python3 -IB -c 'import socket; assert set(n for i,n in socket.if_nameindex())=={\"lo\"}'");
    CHECK(mu_env_read(env, "alias", &running, data, sizeof(data), &n, &why) == MU_WORKSPACE_ERROR);
    CHECK(mu_env_replace(env, "alias", NULL, "no", &running).error);
    CHECK(mu_env_replace(env, "../frozen/bad", NULL, "no", &running).error);
    /* No /dev/zero is mounted. Confirm capacity with actual data and errno. */
    shell(env, "rm alias; python3 -IB -c 'import errno\ntry:\n with open(\"/scratch/large\",\"wb\") as f:\n"
               "  for _ in range(33): f.write(bytes(1048576))\nexcept OSError as e: assert e.errno==errno.ENOSPC\n"
               "else: raise AssertionError'; rm /scratch/large");
    shell(env, "python3 -IB -c 'import threading\ne=threading.Event()\ntry:\n"
               " for _ in range(70): threading.Thread(target=e.wait,daemon=True).start()\n"
               "except RuntimeError: pass\nelse: raise AssertionError\nfinally: e.set()'");
    CHECK(!mu_env_analyze(env, NULL, ".", read, &running, &r) && r.error && !r.started);
    strcpy(span.job, "0123456789abcdef");
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && !r.started && r.error &&
          strstr(r.error, "Unknown"));
    CHECK(!r.disclosure.sampled && !r.disclosure.prepared);
    r = shell(env, "printf '%065536dMARK' 0; printf 'err' >&2; echo once >> /scratch/effects");
    CHECK(*r.log);
    strcpy(span.job, r.log);
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started &&
          r.disclosure.retained_from == 4);
    CHECK(r.disclosure.sampled && !r.disclosure.prepared);
    span.offset = 65537;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started &&
          r.disclosure.end == 65540);
    span.offset = UINT64_MAX;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && !r.started &&
          !strcmp(r.error, "invalid_evidence"));
    span.offset = 0;
    span.stream = 1;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started &&
          r.disclosure.end == 3);
    span.length = 3;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && !r.error && r.disclosure.prepared &&
          r.streams[0].size == 3 && !memcmp(r.streams[0].bytes, "err", 3));
    span.stream = 0;
    span.length = 4;
    span.offset = 65536;
    incomplete = 1;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started &&
          r.disclosure.incomplete);
    incomplete = 0;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r));
    if (r.error) show(&r);
    CHECK(!r.error && r.disclosure.prepared && r.disclosure.end == 65540 && r.streams[0].size == 4 &&
          !memcmp(r.streams[0].bytes, "MARK", 4));
    {
        mu_job_status_t status;
        uint64_t first;
        CHECK(!mu_jobs_read(cfg.logs, span.job, 0, span.offset, (unsigned char *)data, sizeof(data), &first, &n,
                            &status));
        CHECK(first == 65536 && n == 4 && !memcmp(data, "MARK", 4) && !status.incomplete);
    }
    shell(env, "test ! -e /evidence; test $(wc -l </scratch/effects) = 1; printf '%04096d' 0");
    shell(env, "printf '%04096d' 0");
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started &&
          strstr(r.error, "Expired"));
    CHECK(!r.disclosure.sampled && !r.disclosure.prepared);
    strcpy(span.job, mu_jobs_handle(cfg.logs, MU_JOB_SLOTS));
    span.stream = 1;
    span.offset = 0;
    CHECK(!mu_env_analyze(env, &span, ".", read, &running, &r) && r.error && !r.started);
    CHECK(r.disclosure.sampled && !r.disclosure.end && !r.disclosure.prepared);
    CHECK(!mu_env_run(env, ".", (const char *const[]){"sh", "-c", "echo X >/scratch/tag; exit 7", NULL},
                              &running, &r) && r.code == 7 && r.confined_failure && r.repository_settled && r.error);
    CHECK(shell(env, "test $(cat /scratch/tag) = X").repository_settled);
    deadline = mu_posix_now_ms() + 150;
    CHECK(!mu_env_run(env, ".", loop, &(mu_cancel_t){stop, &deadline}, &r) && r.started && r.cancelled &&
          !r.confined_failure && !r.repository_settled);
    CHECK(!mu_env_close(env) && !mu_jobs_close(cfg.logs));
    cfg.timeout_ms = 150;
    cfg.logs = NULL;
    env = mu_env_open(&cfg);
    CHECK(env && !mu_env_run(env, ".", loop, &running, &r) && r.started && r.timed_out &&
          !r.confined_failure && r.repository_settled && !mu_env_close(env));
    cfg.timeout_ms = 10000;
    /* The grant is live per invocation. Expiry before launch is a
     * settled timeout only after the usual lease and cleanup checks. */
    deadline = 0;
    cfg.work_deadline_ms = &deadline;
    env = mu_env_open(&cfg);
    CHECK(env && mu_env_matches(env, &cfg));
    cfg.work_deadline_ms = NULL;
    CHECK(!mu_env_matches(env, &cfg));
    CHECK(!mu_env_run(env, ".", loop, &running, &r) && !r.started && r.timed_out &&
          r.error && !strcmp(r.error, "timeout_before_fork") && r.repository_settled);
    deadline = mu_posix_now_ms() + 150;
    CHECK(!mu_env_run(env, ".", (const char *const[]){"sleep", "3", NULL}, &running, &r) &&
          r.started && r.timed_out && !r.confined_failure && r.repository_settled);
    deadline = UINT64_MAX;
    CHECK(shell(env, "true").repository_settled && !mu_env_close(env));
    env = mu_env_open(&cfg);
    fail_reap = 1;
    CHECK(env && mu_env_run(env, ".", (const char *const[]){"true", NULL}, &running, &r));
    CHECK(r.started && r.error && !r.confined_failure && !r.repository_settled && mu_env_close(env));
    CHECK(!mu_runtime_matches(cfg.runtime, cfg.workspace, cfg.identity, 1));
    CHECK(mu_runtime_discard_scratch(cfg.runtime, &running));
    fail_reap = 0;
    CHECK(!mu_env_close(env) && mu_runtime_matches(cfg.runtime, cfg.workspace, cfg.identity, 1));
    deadline = 0;
    CHECK(mu_runtime_discard_scratch(cfg.runtime, &(mu_cancel_t){stop, &deadline}));
}

/* This offline policy sees only the normal model context. Determine both
 * the targets and number of edits from the retained diagnostic, not argv. */
typedef struct {
    int phase, changed, next, approvals, deny, denied, launch_fault;
    int decision, refuse_lookup, read_only, idle, cancel;
    size_t previous;
    char failure[MU_LOCAL_OUTPUT_CAP];
    size_t failure_size;
    mu_action_t actions[2];
    char args[2][512], log[MU_JOB_HANDLE];
} policy_t;

static const char initial[] = "{\"cwd\":\".\",\"command\":\"printf '%s\\\\n' '/^(FAIL|PASS) / { print }' "
                              ">/scratch/filter; make -s -j2 check\"}";
static const char retest[] = "{\"cwd\":\".\",\"command\":\"make -s -B -j2 check | awk -f /scratch/filter\"}";
static const char *const paths[] = {"app/decimal.h", "env/evidence/range.h"};
static const char *const bad[] = {"*p <= '0'", "(end - start + 1)"};
static const char *const good[] = {"*p < '0'", "(end - start)"};

static int open_policy(void *context, void **state)
{
    *state = context;
    return 0;
}

static int commit(void *state)
{
    policy_t *p = state;
    ++p->phase;
    p->changed = p->next;
    return 0;
}

static void discard(void *state)
{
    (void)state;
}

static int done(void *state)
{
    (void)state;
    return 0;
}

static yyjson_val *observation(const mu_context_t *ctx, size_t index, mu_json_t *j, mu_action_status_t status)
{
    const mu_record_t *record;
    mu_bytes_t span;
    CHECK(index && index <= ctx->count);
    record = &ctx->records[ctx->count - index];
    CHECK(record->kind == MU_RECORD_OBSERVATION);
    span = record->data.observation.output;
    if (record->data.observation.status != status)
        fprintf(stderr, "observation: %.*s\n", (int)span.size, span.data);
    CHECK(record->data.observation.status == status && mu_json_read(j, span.data, span.size, MU_LOCAL_OUTPUT_CAP));
    return yyjson_doc_get_root(j->doc);
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *req, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    policy_t *p = state;
    const mu_context_t *ctx = input->context;
    mu_json_t j = {0};
    yyjson_val *v;
    const char *s;
    size_t i;
    int n;
    (void)cancel;
    if (p->read_only || p->idle) {
        CHECK(count == 1 && equal(tools[0].name, "read_file"));
        *out = (mu_model_output_t){.request_id = req->id};
        if (!p->idle && !p->phase) {
            p->actions[0] = (mu_action_t){1, bytes("read_file"),
                bytes("{\"path\":\"app/decimal.h\",\"offset\":0,\"length\":2048}")};
            out->decision = (mu_decision_t){MU_DECISION_ACTIONS, p->actions, 1};
        } else {
            if (!p->idle) {
                v = observation(ctx, 1, &j, MU_ACTION_OK);
                s = mu_json_string(yyjson_obj_get(v, "content"));
                CHECK(s && strstr(s, "Uncommitted user change"));
                mu_json_close(&j);
            }
            out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
            out->text = bytes("No edits requested.");
        }
        return 0;
    }
    CHECK(count == (input->summary.size ? 6u : 5u) && equal(tools[3].name, "bash"));
    CHECK(!!input->summary.size == (p->decision && p->phase > 2));
    if (input->summary.size) CHECK(equal(tools[5].name, "read_evidence"));
    *out = (mu_model_output_t){.request_id = req->id, .decision = {MU_DECISION_ACTIONS, p->actions, 1}};
    switch (p->phase) {
    case 0:
        p->actions[0] = (mu_action_t){1, bytes("bash"), bytes(initial)};
        break;
    case 1:
        v = observation(ctx, 1, &j, MU_ACTION_ERROR);
        if (p->launch_fault) {
            CHECK(yyjson_get_int(yyjson_obj_get(v, "launch_errno")) != 0);
            out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
            out->text = bytes("Launcher failed. No verification.");
            break;
        }
        s = mu_json_string(yyjson_obj_get(v, "log_job"));
        if (!s) fprintf(stderr, "initial command: %s\n", mu_json_string(yyjson_obj_get(v, "stderr")));
        CHECK(s && strlen(s) == 16 && yyjson_get_int(yyjson_obj_get(v, "exit_code")) == 2 &&
              yyjson_is_true(yyjson_obj_get(v, "stdout_truncated")) &&
              !strstr(mu_json_string(yyjson_obj_get(v, "stdout")), "FAIL"));
        strcpy(p->log, s);
        if (p->decision) {
            mu_bytes_t original = ctx->records[ctx->count - 1].data.observation.output;
            CHECK(original.size && original.size <= sizeof(p->failure));
            memcpy(p->failure, original.data, original.size);
            p->failure_size = original.size;
        }
        n = snprintf(p->args[0], 512, "{\"job\":\"%s\",\"stream\":\"stdout\",\"offset\":0,\"limit\":1}", s);
        CHECK(n > 0 && n < 512);
        p->actions[0] = (mu_action_t){1, bytes("read_job"), bytes(p->args[0])};
        break;
    case 2: {
        uint64_t end;
        v = observation(ctx, 1, &j, MU_ACTION_OK);
        end = yyjson_get_uint(yyjson_obj_get(v, "end"));
        CHECK(end > 4096 && end <= MU_JOB_LOG && yyjson_is_false(yyjson_obj_get(v, "incomplete")));
        n = snprintf(p->args[0], 512,
                     "{\"cwd\":\".\",\"command\":\"awk -f /scratch/filter /evidence\","
                     "\"evidence\":{\"job\":\"%s\",\"stream\":\"stdout\",\"offset\":2048,\"length\":%" PRIu64 "}}",
                     p->log, end - 4096);
        CHECK(n > 0 && n < 512);
        p->actions[0] = (mu_action_t){1, bytes("bash"), bytes(p->args[0])};
        break;
    }
    case 3:
        if (p->deny) {
            const mu_record_t *last = &ctx->records[ctx->count - 1];
            CHECK(last->kind == MU_RECORD_OBSERVATION && last->data.observation.status == MU_ACTION_DENIED);
            out->decision = (mu_decision_t){.kind = MU_DECISION_REFUSE};
            out->text = bytes("Log disclosure denied; no repair attempted.");
            break;
        }
        v = observation(ctx, 1, &j, MU_ACTION_OK);
        CHECK(yyjson_is_true(yyjson_obj_get(yyjson_obj_get(v, "disclosure"), "sampled")));
        CHECK(yyjson_is_true(yyjson_obj_get(yyjson_obj_get(v, "disclosure"), "prepared")));
        s = mu_json_string(yyjson_obj_get(v, "stdout"));
        CHECK(s && strstr(s, "FAIL decimal zero\n"));
        p->next = strstr(s, "FAIL range end\n") ? 2 : 1;
        out->decision.count = (size_t)p->next;
        for (i = 0; i < out->decision.count; ++i) {
            n = snprintf(p->args[i], 512, "{\"path\":\"%s\",\"offset\":0,\"length\":2048}", paths[i]);
            CHECK(n > 0 && n < 512);
            p->actions[i] = (mu_action_t){i + 1, bytes("read_file"), bytes(p->args[i])};
        }
        break;
    case 4:
        out->decision.count = (size_t)p->changed;
        for (i = 0; i < out->decision.count; ++i) {
            v = observation(ctx, out->decision.count - i, &j, MU_ACTION_OK);
            s = mu_json_string(yyjson_obj_get(v, "content"));
            CHECK(s && strstr(s, bad[i]));
            n = snprintf(p->args[i], 512, "{\"path\":\"%s\",\"edits\":[{\"old_text\":\"%s\",\"new_text\":\"%s\"}]}",
                         paths[i], bad[i], good[i]);
            CHECK(n > 0 && n < 512);
            p->actions[i] = (mu_action_t){i + 1, bytes("apply_edits"), bytes(p->args[i])};
            mu_json_close(&j);
        }
        break;
    case 5:
        for (i = 1; i <= (size_t)p->changed; ++i) {
            v = observation(ctx, i, &j, MU_ACTION_OK);
            CHECK(yyjson_is_true(yyjson_obj_get(v, "applied")) &&
                  yyjson_is_true(yyjson_obj_get(v, "durability_confirmed")));
            mu_json_close(&j);
        }
        p->previous = input->source_revision;
        p->actions[0] = (mu_action_t){1, bytes("bash"), bytes(retest)};
        break;
    case 6:
        v = observation(ctx, 1, &j, MU_ACTION_OK);
        CHECK(yyjson_equals_str(yyjson_obj_get(v, "stdout"), "PASS public\n") &&
              yyjson_get_int(yyjson_obj_get(v, "exit_code")) == 0);
        if (p->decision) {
            yyjson_val *row;
            uint64_t record;
            mu_json_close(&j);
            CHECK(mu_json_read(&j, input->summary.data, input->summary.size, 65536));
            v = yyjson_doc_get_root(j.doc);
            CHECK(yyjson_equals_str(yyjson_obj_get(v, "kind"), "mu_decision") &&
                  yyjson_get_uint(yyjson_obj_get(v, "source_revision")) == input->source_revision);
            row = yyjson_arr_get_first(yyjson_obj_get(v, "events"));
            CHECK(yyjson_equals_str(yyjson_obj_get(row, "tool"), "bash") &&
                  yyjson_equals_str(yyjson_obj_get(row, "status"), "error"));
            record = yyjson_get_uint(yyjson_obj_get(row, "record"));
            CHECK(record && record < p->previous && p->previous < input->source_revision);
            out->decision.count = 2;
            for (i = 0; i < 2; ++i) {
                n = snprintf(p->args[i], sizeof(p->args[i]), "{\"source_revision\":%zu,\"record\":%" PRIu64 "}",
                             i ? input->source_revision : p->previous, record);
                CHECK(n > 0 && (size_t)n < sizeof(p->args[i]));
                p->actions[i] = (mu_action_t){i + 1, bytes("read_evidence"), bytes(p->args[i])};
            }
            break;
        }
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes("Public checks passed; independent verification pending.");
        break;
    case 7: {
        const mu_record_t *last = &ctx->records[ctx->count - 1];
        mu_bytes_t result;
        CHECK(p->decision && ctx->count > 2 && last[-1].kind == MU_RECORD_OBSERVATION &&
              last[-1].data.observation.status == MU_ACTION_ERROR &&
              equal(last[-1].data.observation.output, "evidence unavailable in this decision"));
        CHECK(last->kind == MU_RECORD_OBSERVATION);
        if (p->refuse_lookup) {
            CHECK(last->data.observation.status == MU_ACTION_DENIED);
            out->decision = (mu_decision_t){.kind = MU_DECISION_REFUSE};
            out->text = bytes("Historical lookup denied.");
            break;
        }
        result = last->data.observation.output;
        CHECK(last->data.observation.status == MU_ACTION_OK && result.size == p->failure_size &&
              !memcmp(result.data, p->failure, result.size));
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes("Original failure confirmed after successful retest.");
    }
        break;
    default:
        CHECK(0);
    }
    mu_json_close(&j);
    return 0;
}

static int approve(void *ctx, const mu_action_t *a)
{
    policy_t *p = ctx;
    mu_json_t j = {0};
    yyjson_val *root, *span;
    int allowed = 0;
    CHECK(mu_json_read(&j, a->arguments.data, a->arguments.size, 4096));
    root = yyjson_doc_get_root(j.doc);
    span = yyjson_obj_get(root, "evidence");
    if (equal(a->name, "bash")) {
        allowed = equal(a->arguments, initial) || equal(a->arguments, retest) ||
                  (yyjson_equals_str(yyjson_obj_get(root, "command"), "awk -f /scratch/filter /evidence") &&
                   yyjson_equals_str(yyjson_obj_get(span, "job"), p->log) &&
                   yyjson_equals_str(yyjson_obj_get(span, "stream"), "stdout") &&
                   yyjson_get_uint(yyjson_obj_get(span, "offset")) == 2048 &&
                   yyjson_get_uint(yyjson_obj_get(span, "length")) <= 10000);
        if (span && allowed && p->deny) {
            ++p->denied;
            allowed = 0;
        }
    } else if (equal(a->name, "read_evidence")) {
        CHECK(p->decision && p->phase == 7 && !span && a->id > 0 && a->id <= 2);
        allowed = !p->refuse_lookup || a->id != 2;
        if (!allowed) ++p->denied;
    } else if (equal(a->name, "read_job"))
        allowed = yyjson_equals_str(yyjson_obj_get(root, "job"), p->log);
    else if (equal(a->name, "read_file") || equal(a->name, "apply_edits"))
        allowed = yyjson_equals_str(yyjson_obj_get(root, "path"), paths[0]) ||
                  yyjson_equals_str(yyjson_obj_get(root, "path"), paths[1]);
    mu_json_close(&j);
    if (allowed) ++p->approvals;
    return allowed;
}

static void repair(mu_env_config_t cfg, int expected)
{
    mu_task_options_t o = mu_task_options_defaults();
    mu_memory_options_t memory = {0};
    mu_session_config_t session = {
        .host = mu_task_host_config(24), .policy = mu_memory_policy(&memory), .model_requests = 8};
    mu_session_result_t result;
    mu_task_t *task;
    policy_t p = {.deny = expected == 0};
    mu_model_adapter_t model = {&p, 2, 4096, open_policy, prepare, commit, discard, done, NULL};
    const char *error;
    session.host.authorize = approve;
    session.host.authorization_context = &p;
    o.workspace = cfg.workspace;
    o.workspace_id = cfg.identity;
    o.runtime = cfg.runtime;
    o.text = "Fix decimal and retained-range boundaries; preserve user edits.";
    o.allow_read = o.scope.exec = o.scope.write = 1;
    o.command_timeout_ms = 10000;
    o.jobs = 1;
    CHECK(mu_task_open(&o, &session.host, &task, &error) == MU_CONTEXT_ERROR && !task);
    o.jobs = 0;
    CHECK(mu_task_open(&o, &session.host, &task, &error) == MU_CONTEXT_OK);
    CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_OK);
    CHECK(!result.error && result.has_main && !result.main.error && result.main.has_finish &&
          !mu_task_settlement(task));
    if (p.deny) {
        CHECK(result.main.finish == MU_REFUSED && p.denied == 1 && p.phase == 4 && p.approvals == 2 && !p.changed);
    } else {
        CHECK(result.main.finish == MU_COMPLETED && p.phase == 7 && p.changed == expected &&
              p.approvals == 4 + 2 * expected);
        printf("completed model=%zu approved=%d failed_build=1 evidence=1 edits=%d\n", result.main_dispatches,
               p.approvals, expected);
    }
    CHECK(mu_task_run(task, &session, &model, NULL, &result) == MU_INVALID_STATE);
    CHECK(!mu_task_close(task));
}

#ifdef MU_WITH_STORE
/* Report a lost acknowledgement only after the actual edit. The second
 * edit in the batch must never be dispatched, even with approval. */
static int lose_edit;
mu_replacement_t __real_mu_target_finish(mu_env_t *, mu_target_t *, const char *);
mu_replacement_t __wrap_mu_target_finish(mu_env_t *env, mu_target_t *target, const char *error)
{
    mu_replacement_t result = __real_mu_target_finish(env, target, error);
    if (lose_edit) {
        CHECK(result.applied == 1 && result.durable);
        lose_edit = 0;
        return (mu_replacement_t){.applied = -1, .error = "acknowledgement lost"};
    }
    return result;
}

/* Fail after the real publication writes, before the transaction commits. */
static int rollback;
int __real_mu_db_receipt_write(mu_store_t *, size_t, const mu_journal_entry_t *);
int __wrap_mu_db_receipt_write(mu_store_t *s, size_t task, const mu_journal_entry_t *e)
{
    int ok = __real_mu_db_receipt_write(s, task, e);
    if (ok && rollback && e && e->phase == MU_JOURNAL_PUBLISHED &&
        e->records.records[0].kind == MU_RECORD_OBSERVATION) {
        rollback = 0;
        return 0;
    }
    return ok;
}

#endif

static mu_host_authorization_t review_command(void *context, const mu_request_t *request)
{
    return approve(context, &request->data.action.action) ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}

static mu_result_t external_read(void *context, const mu_request_t *request, size_t revision,
                                 size_t record, mu_bytes_t *output)
{
    (void)context; (void)request; (void)revision; (void)record; (void)output;
    CHECK(0);
    return MU_INVALID_STATE;
}

static void reject_external_history(mu_run_options_t o, const mu_submission_policy_t *policy)
{
    mu_local_evidence_t external = {.read = external_read};
    mu_host_config_t config = mu_task_host_config(o.task.steps);
    mu_local_selection_t selection = {.workspace = o.task.workspace, .expected = o.task.workspace_id,
        .process_timeout_ms = o.task.command_timeout_ms, .runtime = o.task.runtime};
    mu_workspace_id_t wrong = *o.task.workspace_id;
    mu_tool_adapter_t tools;
    mu_task_t *task;
    mu_submission_t *owner = NULL;
    const char *error;
    void *state = NULL;
    o.task.scope.evidence = &external;
    CHECK(mu_submission_open(&o, policy, &owner) && !mu_submission_close(&owner));
    CHECK(mu_task_open(&o.task, &config, &task, &error) == MU_CONTEXT_ERROR && !task);
    tools = mu_local_select(&selection, o.task.scope);
    CHECK(tools.open(tools.configuration, &state) && !state);
    o.task.scope.evidence = NULL;
    ++wrong.inode;
    o.task.workspace_id = &wrong;
    CHECK(mu_submission_open(&o, policy, &owner) && !mu_submission_close(&owner));
}

static int decision_task(mu_env_config_t cfg, const char *directory, int refuse)
{
    policy_t p = {.decision = 1, .refuse_lookup = refuse};
    mu_run_options_t o = mu_run_options_defaults();
    mu_submission_policy_t policy = {.context = &p, .authorize = review_command};
    mu_agent_model_t model = {.adapter = {&p, 2, 4096, open_policy, prepare, commit, discard, done, NULL}};
    mu_submission_t *owner = NULL;
    const mu_submission_result_t *r;
    const char *error;
    o.task.workspace = cfg.workspace;
    o.task.workspace_id = cfg.identity;
    o.task.runtime = cfg.runtime;
    o.task.text = "Fix decimal and retained-range boundaries; preserve user edits.";
    o.task.allow_read = o.task.scope.exec = o.task.scope.write = 1;
    o.task.steps = 24;
    o.task.requests = 8;
    o.directory = directory;
    o.task.require_runtime = 1;
    CHECK(o.task.command_timeout_ms == 120000 && mu_submission_open(&o, &policy, &owner));
    CHECK(!mu_submission_close(&owner));
    o.task.command_timeout_ms = cfg.timeout_ms;
    reject_external_history(o, &policy);
    error = mu_submission_open(&o, &policy, &owner);
    if (error) fprintf(stderr, "decision admission: %s\n", error);
    CHECK(!error && !p.phase && !p.approvals && mu_submission_result(owner)->scope.evidence);
    CHECK(!mu_submission_run(owner, &model, NULL));
    r = mu_submission_result(owner);
    CHECK(r->api == MU_OK && r->session.has_main && !r->settlement && r->session.main.has_finish);
    CHECK(!r->archive_error && !r->pending_unknown && !r->pending.run && r->run == (size_t)!!directory);
    CHECK(r->ready == !refuse && r->session.main.finish == (refuse ? MU_REFUSED : MU_COMPLETED));
    CHECK(p.phase == 8 && p.changed == 2 && p.approvals == 10 - refuse && p.denied == refuse);
    CHECK(r->receipt->budget.charged == 8 && !mu_budget_left(r->receipt->budget));
    CHECK(!mu_submission_close(&owner));
    return !refuse;
}

#ifdef MU_WITH_STORE
static int recorded(mu_env_config_t cfg, const char *mode, const char *directory, const char *slot)
{
    policy_t p = {.launch_fault = !strcmp(mode, "launch-fault")};
    mu_run_options_t o = mu_run_options_defaults();
    mu_submission_policy_t policy = {.context = &p, .authorize = review_command};
    mu_agent_model_t model = {.adapter = {&p, 2, 4096, open_policy, prepare, commit, discard, done, NULL}};
    mu_submission_t *owner = NULL;
    const mu_submission_result_t *r;
    mu_store_t *store;
    mu_store_pending_t pending;
    char scratch[2048];
    const char *error;
    int success = !strcmp(mode, "recorded"), unknown = !strcmp(mode, "edit-fault");
    rollback = !strcmp(mode, "publish-fault");
    o.task.workspace = cfg.workspace;
    o.task.workspace_id = cfg.identity;
    o.task.runtime = cfg.runtime;
    o.task.text = "Fix decimal and retained-range boundaries; preserve user edits.";
    o.task.allow_read = o.task.scope.exec = o.task.scope.write = 1;
    o.task.steps = 24;
    o.task.requests = 8;
    o.task.command_timeout_ms = cfg.timeout_ms;
    o.memory = (mu_memory_options_t){.mode = MU_MEMORY_KEEP};
    CHECK(snprintf(scratch, sizeof(scratch), "%s/scratch", slot) > 0);
    CHECK(mu_runtime_external(cfg.runtime, directory) && !mu_runtime_external(cfg.runtime, "/usr/bin") &&
          !mu_runtime_external(cfg.runtime, scratch) && !mu_runtime_external(cfg.runtime, cfg.workspace));
    o.directory = scratch;
    CHECK(mu_submission_open(&o, &policy, &owner) && !mu_submission_close(&owner));
    o.directory = directory;
    o.parent = 1;
    CHECK(mu_submission_open(&o, &policy, &owner) && !mu_submission_close(&owner));
    o.parent = 0;
    error = mu_submission_open(&o, &policy, &owner);
    if (error) fprintf(stderr, "recorded admission: %s\n", error);
    lose_edit = unknown;
    CHECK(!error && !p.phase && !p.approvals && !mu_submission_run(owner, &model, NULL));
    r = mu_submission_result(owner);
    CHECK(r->api == MU_OK && r->run == 1 && r->session.has_main && !r->settlement);
    if (success) {
        if (!r->ready) fprintf(stderr, "phase=%d host=%d pending=%zu blocked=%zu\n", p.phase,
                               r->session.main.error, r->pending.request, r->pending.blocked_request);
        CHECK(r->ready && !r->archive_error && !r->pending_unknown && !r->pending.run && !r->receipt->uncertain);
        CHECK(r->session.main.finish == MU_COMPLETED && p.phase == 7 && p.changed == 2 && p.approvals == 8);
        CHECK(r->receipt->budget.charged == 7 && mu_budget_left(r->receipt->budget) == 1);
    } else if (unknown) {
        CHECK(!lose_edit && !r->ready && r->archive_error && !r->pending_unknown && r->receipt->uncertain);
        CHECK(r->pending.request == 11 && r->pending.published && r->pending.blocked_request == 12);
        CHECK(r->session.main.error == MU_HOST_JOURNAL && p.phase == 5 && p.approvals == 7);
    } else if (p.launch_fault) {
        CHECK(!r->ready && !r->archive_error && r->pending.request == 2 && r->pending.published);
        CHECK(r->session.main.finish == MU_COMPLETED && p.phase == 2 && p.approvals == 1);
    } else {
        CHECK(!rollback && !r->ready && r->archive_error && r->pending_unknown && r->receipt->uncertain);
        CHECK(p.phase == 1 && p.approvals == 1);
        CHECK(r->session.main.error == MU_HOST_JOURNAL && !r->session.main.has_finish);
    }
    CHECK(!mu_submission_close(&owner));
    /* An ordinary handoff cannot turn this disposable candidate into a
     * host workspace even while its complete original identity still exists. */
    CHECK(mu_store_open_checked(directory, cfg.workspace, cfg.identity, 0, &store));
    CHECK(!mu_store_open(directory, NULL, 0, &store) && !mu_store_pending(store, &pending));
    if (success) CHECK(!pending.run && mu_store_review(store, 1, 2));
    else if (unknown) CHECK(pending.run == 1 && pending.request == 11 && pending.observed && pending.published);
    else CHECK(pending.run == 1 && pending.request == 2 && pending.observed && pending.published == p.launch_fault);
    CHECK(!mu_store_close(store));
    return success;
}
#endif

static int cancelled(void *context)
{
    return ((policy_t *)context)->cancel;
}

static void owned_task(const mu_repository_config_t *config, const char *mode, const char *directory,
                       const char *const *verify, const char *expected)
{
    policy_t p = {.decision = 1, .read_only = !strcmp(mode, "owned-read"), .idle = !strcmp(mode, "owned-idle"),
                  .refuse_lookup = !strcmp(mode, "owned-deny")};
    mu_run_options_t o = mu_run_options_defaults();
    mu_submission_policy_t policy = {.context = &p, .authorize = review_command, .cancel = {cancelled, &p}};
    mu_agent_model_t model = {.adapter = {&p, 2, 4096, open_policy, prepare, commit, discard, done, NULL}};
    mu_submission_t *owner = NULL;
    mu_repository_t *review = NULL;
    const mu_submission_result_t *r;
    mu_execution_t facts;
    mu_replacement_t effect;
    const char *patch, *why;
    int wrong_expectation = !strcmp(mode, "owned-bad-check");
    o.repository = config;
    o.task.text = p.idle ? "Finish without actions." : p.read_only ? "Read the user line." :
        "Fix decimal and retained-range boundaries; preserve user edits.";
    o.task.allow_read = o.task.require_runtime = 1;
    o.task.steps = 24;
    o.task.requests = 8;
    o.directory = directory;
    o.task.command_timeout_ms = 10000;
    o.task.scope.exec = 1;
    CHECK(mu_submission_open(&o, &policy, &owner) && !mu_submission_close(&owner));
    o.task.scope.write = 1;
    o.task.workspace = config->source;
    CHECK(mu_submission_open(&o, &policy, &owner) && !mu_submission_close(&owner));
    o.task.workspace = NULL;
    o.task.skill = "outside";
    why = mu_submission_open(&o, &policy, &owner);
    CHECK(why && !strcmp(why, "Invalid coding submission") && !mu_submission_close(&owner));
    o.task.skill = NULL;
    o.task.scope.exec = o.task.scope.write = 0;
    o.check_feedback = 1;
    o.actual = paths[0];
    o.reference = paths[1];
    why = mu_submission_open(&o, &policy, &owner);
    CHECK(why && !strcmp(why, "Incompatible task requirements") && !mu_submission_close(&owner));
    o.check_feedback = 0;
    o.actual = o.reference = NULL;
    o.task.scope.exec = o.task.scope.write = !p.read_only && !p.idle;
    CHECK(!mu_submission_open(&o, &policy, &owner) && !p.phase && !p.approvals);
    CHECK(!mu_submission_run(owner, &model, NULL));
    r = mu_submission_result(owner);
    CHECK(r->api == MU_OK && !r->archive_error && r->ready == !p.refuse_lookup && !r->settlement);
    if (p.read_only || p.idle) {
        CHECK(!r->scope.exec && !r->scope.write && !r->scope.jobs && p.approvals == p.read_only);
        CHECK(p.phase == 1 + p.read_only && !mu_submission_close(&owner));
        return;
    }
    CHECK(r->run == (size_t)!!directory && p.phase == 8 && p.changed == 2);
    if (!strcmp(mode, "owned-close")) {
        fail_close = 1;
        CHECK(mu_submission_close(&owner) && !fail_close && owner && !mu_submission_result(owner));
        CHECK(mu_submission_review_repository(&owner, verify, expected, &facts, &patch, &review));
        CHECK(!facts.started && !review && !patch && !mu_submission_close(&owner));
        return;
    }
    if (!strcmp(mode, "owned-discard")) {
        CHECK(!mu_submission_close(&owner));
        return;
    }
    p.cancel = !strcmp(mode, "owned-cancel");
    why = mu_submission_review_repository(&owner, verify, wrong_expectation ? "wrong" : expected, &facts, &patch, &review);
    if (p.cancel || p.refuse_lookup || wrong_expectation) {
        CHECK(why && !review && !patch && facts.started == wrong_expectation && owner && !mu_submission_result(owner));
        CHECK(mu_submission_review_repository(&owner, verify, expected, &facts, &patch, &review));
        CHECK(!facts.started && !review && !patch && !mu_submission_close(&owner));
        return;
    }
    CHECK(!why && !owner && review && patch && facts.started && !facts.code);
    CHECK(!mu_repository_reconcile(config->destination, &config->destination_id, "review", patch, &running));
    CHECK(!mu_repository_publish(review, &running, &effect) && effect.applied == 1 && effect.durable);
    CHECK(mu_repository_publish(review, &running, &effect) && !effect.applied);
    CHECK(!mu_repository_close(review));
}

static void append(const char *root, const char *name, const char *text)
{
    char path[2048];
    FILE *f;
    CHECK(snprintf(path, sizeof(path), "%s/%s", root, name) > 0);
    f = fopen(path, "a");
    CHECK(f && fputs(text, f) >= 0 && !fclose(f));
}

static const char read_one[] = "{\"path\":\"one\",\"offset\":0,\"length\":128}";
static const char change[] =
    "{\"cwd\":\".\",\"command\":\"set -e; umask 077; echo changed >> one; printf edited > two; "
    "mkdir added; : > added/blank; printf tail > added/new; rm gone empty; mv old renamed; "
    "mv draft final; printf last > final; cat one\"}";

static int mixed_prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                         const mu_request_t *req, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    policy_t *p = state;
    mu_json_t j = {0};
    yyjson_val *v;
    (void)cancel;
    CHECK(count == 5 && equal(tools[0].name, "read_file") && equal(tools[3].name, "bash"));
    *out = (mu_model_output_t){.request_id = req->id, .decision = {MU_DECISION_ACTIONS, p->actions, 1}};
    if (!p->phase) {
        p->actions[0] = (mu_action_t){1, bytes("read_file"), bytes(read_one)};
        return 0;
    }
    v = observation(input->context, 1, &j, MU_ACTION_OK);
    if (p->phase == 1) {
        CHECK(yyjson_equals_str(yyjson_obj_get(v, "content"), "user\n"));
        p->actions[0] = (mu_action_t){1, bytes("bash"), bytes(change)};
    } else {
        CHECK(p->phase == 2 && yyjson_get_int(yyjson_obj_get(v, "exit_code")) == 0 &&
              yyjson_equals_str(yyjson_obj_get(v, "stdout"), "user\nchanged\n"));
        out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
        out->text = bytes("User line retained. Ready for review.");
    }
    mu_json_close(&j);
    return 0;
}

static mu_host_authorization_t mixed_approve(void *context, const mu_request_t *req)
{
    const mu_action_t *a = &req->data.action.action;
    policy_t *p = context;
    if (p->approvals++ == 0)
        CHECK(equal(a->name, "read_file") && equal(a->arguments, read_one));
    else
        CHECK(p->approvals == 2 && equal(a->name, "bash") && equal(a->arguments, change));
    return MU_HOST_AUTH_ALLOW;
}

static int name_matches(const char *a, const char *b)
{
    return a && b ? !strcmp(a, b) : a == b;
}

static void mixed(mu_repository_config_t config, const char *mode)
{
    const mu_repository_input_t files[] = {{"one", 1}, {"old", 0}, {"two", 1}, {"gone", 0},
                                            {"draft", 1}, {"empty", 0}, {"keep", 0}};
    const mu_repository_path_t paths_allowed[] = {
        {"old", "renamed"}, {"gone", NULL}, {"empty", NULL}, {"draft", "final"},
        {NULL, "added/blank"}, {NULL, "added/new"}, {NULL, "unused"}
    };
    const mu_repository_path_t expected[] = {
        {"one", "one"}, {"old", "renamed"}, {"two", "two"}, {"gone", NULL},
        {"draft", "final"}, {"empty", NULL}, {NULL, "added/blank"}, {NULL, "added/new"}
    };
    const char *check[] = {"/bin/sh", "-ec", "test ! -e gone; test ! -e old; test ! -e empty; "
        "test ! -e draft; test ! -e private; test -f added/blank; test ! -s added/blank; "
        "cat one two renamed final added/new keep", NULL};
    const char *stdout_text = "user\nchanged\neditedmovelasttailkeep\n";
    const char *patch, *why;
    const mu_repository_path_t *ops;
    size_t i;
    mu_repository_t *repo = NULL;
    mu_execution_t facts;
    mu_replacement_t effect;
    policy_t p = {0};
    mu_run_options_t o = mu_run_options_defaults();
    mu_submission_policy_t policy = {.context = &p, .authorize = mixed_approve, .cancel = {cancelled, &p}};
    mu_agent_model_t model = {.adapter = {&p, 2, 4096, open_policy, mixed_prepare, commit, discard, done, NULL}};
    mu_submission_t *owner = NULL;
    config.files = files;
    config.count = sizeof(files)/sizeof(*files);
    config.transitions = paths_allowed;
    config.transition_count = sizeof(paths_allowed)/sizeof(*paths_allowed);
    config.version_bytes = 36;
    if (!strncmp(mode, "mixed-bad-", 10)) {
        mu_env_config_t cfg = {.write = 1, .timeout_ms = 5000};
        mu_env_t *env;
        const char *fault = mode + 10;
        why = mu_repository_open(&config, &running, &repo);
        if (!strcmp(fault, "occupied") || !strcmp(fault, "case") || !strcmp(fault, "prefix")) {
            CHECK(why && !mu_repository_close(repo));
            return;
        }
        CHECK(!why && (cfg.runtime = mu_repository_candidate(repo, &cfg.workspace, &cfg.identity)));
        env = mu_env_open(&cfg);
        CHECK(env);
        if (!strcmp(fault, "link")) shell(env, "ln -s keep unused");
        else if (!strcmp(fault, "extra")) shell(env, "umask 077; : > private");
        else if (!strcmp(fault, "remove")) shell(env, "rm keep");
        else if (!strcmp(fault, "half")) shell(env, "rm old");
        else if (!strcmp(fault, "copy")) shell(env, "cp old renamed");
        else if (!strcmp(fault, "edit")) shell(env, "mv old renamed; echo x > renamed");
        else if (!strcmp(fault, "limit")) shell(env, "umask 077; printf 123456789012 > unused");
        else CHECK(0);
        CHECK(!mu_env_close(env));
        CHECK(mu_repository_review(repo, check, stdout_text, &running, &facts, &patch) && !facts.started && !patch);
        CHECK(!mu_repository_operations(repo, &ops) && !ops);
        CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
        return;
    }
    o.repository = &config;
    o.task.workspace = NULL;
    o.task.text = "Update one and two, move old and draft, retire gone and empty and add two files.";
    o.task.allow_read = o.task.require_runtime = o.task.scope.exec = o.task.scope.write = 1;
    o.task.steps = 16;
    o.task.requests = 5;
    o.task.command_timeout_ms = 10000;
    why = mu_submission_open(&o, &policy, &owner);
    if (why) fprintf(stderr, "mixed open: %s\n", why);
    CHECK(!why);
    CHECK(!mu_submission_run(owner, &model, NULL) && mu_submission_result(owner)->ready && p.approvals == 2);
    why = mu_submission_review_repository(&owner, check, stdout_text, &facts, &patch, &repo);
    if (why) fprintf(stderr, "mixed review: %s\n", why);
    CHECK(!why && !owner && repo && patch && facts.started && !facts.code);
    CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, "review", patch, &running));
    CHECK(mu_repository_operations(repo, &ops) == sizeof(expected)/sizeof(*expected));
    for (i = 0; i < sizeof(expected)/sizeof(*expected); ++i)
        CHECK(name_matches(ops[i].before, expected[i].before) && name_matches(ops[i].after, expected[i].after));
    if (!strcmp(mode, "mixed-refuse")) {
        CHECK(!mu_repository_close(repo));
        return;
    }
    if (!strcmp(mode, "mixed-source")) append(config.source, "renamed", "user");
    if (!strcmp(mode, "mixed-drift")) append(config.slot, "workspace/added/blank", "x");
    if (!strcmp(mode, "mixed-frozen")) append(config.slot, "frozen/renamed", "x");
    if (!strcmp(mode, "mixed-conflict")) append(config.destination, config.patch, "user");
    p.cancel = !strcmp(mode, "mixed-cancel");
    lost_receipt = !strcmp(mode, "mixed-unknown");
    why = mu_repository_publish(repo, &policy.cancel, &effect);
    if (!strcmp(mode, "mixed")) CHECK(!why && effect.applied == 1 && effect.durable);
    else if (lost_receipt) CHECK(why && effect.applied == -1 && effect.error);
    else CHECK(why && !effect.applied);
    CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
}

/* A frozen diff can be reconstructible without passing a verifier. */
static void autonomous_cases(mu_repository_config_t config, const char *mode)
{
    const mu_repository_input_t files[] = {{"input", 1}, {"blob", 0}, {"empty/0", 1}};
    const char *verify[] = {"/bin/sh", "-ec", "test ! -e /scratch/build; touch /scratch/ran; "
                            "test ! -e input && cat new/file", NULL};
    const char *patch, *why;
    const mu_repository_path_t *ops;
    mu_repository_t *repo = NULL;
    mu_env_config_t cfg = {.write = 1, .timeout_ms = 5000};
    mu_env_t *env;
    mu_execution_t facts;
    mu_replacement_t effect;
    int changed_source = !strcmp(mode, "build-auto-skip-source");
    int changed_work = !strcmp(mode, "build-auto-skip-work");
    int extra = !strcmp(mode, "build-auto-skip-extra");
    int drift = changed_source || changed_work || extra;
    int skip = !strcmp(mode, "build-auto-skip") || drift;
    int pass = !strcmp(mode, "build-auto-pass");
    config.full_build = config.autonomous = 1;
    config.files = files;
    config.count = sizeof(files) / sizeof(*files);
    CHECK(!mu_repository_open(&config, &running, &repo));
    CHECK(!mu_repository_verified(repo) && (cfg.runtime = mu_repository_candidate(repo, &cfg.workspace, &cfg.identity)));
    env = mu_env_open(&cfg);
    CHECK(env);
    shell(env, "mkdir /scratch/build; echo original > /scratch/build/result; "
               "rm empty/0; mkdir new; mv input new/file; chmod 644 new/file; touch another");
    if (!strcmp(mode, "build-auto-link")) shell(env, "ln -s new/file alias");
    if (!strcmp(mode, "build-auto-blob")) shell(env, "rm blob");
    if (!strcmp(mode, "build-auto-case")) shell(env, "touch New");
    if (!strcmp(mode, "build-auto-binary")) shell(env, "printf '\\0' >binary");
    CHECK(!mu_env_close(env));
    if (!strcmp(mode, "build-auto-scratch-link")) {
        /* Removing this alias before validation would hide a multi-link candidate. */
        int slot = open(config.slot, O_RDONLY | O_DIRECTORY);
        CHECK(slot >= 0 && !linkat(slot, "workspace/new/file", slot, "scratch/alias", 0) && !close(slot));
    } else if (!strcmp(mode, "build-auto-scratch-replaced")) {
        /* Same parent, permissions and device, different directory identity. */
        int slot = open(config.slot, O_RDONLY | O_DIRECTORY);
        CHECK(slot >= 0 && !renameat(slot, "scratch", slot, "original") &&
              !mkdirat(slot, "scratch", 0700) && !close(slot));
        append(config.slot, "scratch/result", "replacement");
    }
    why = mu_repository_review(repo, skip ? NULL : verify, skip ? NULL : pass ? "start\n" : "wrong\n",
                               &running, &facts, &patch);
    if (!skip && !pass && strcmp(mode, "build-auto-fail")) {
        CHECK(why && !patch && !facts.started && !mu_repository_verified(repo));
        CHECK(facts.error && !strcmp(facts.error, "not_executed"));
        CHECK(!mu_repository_operations(repo, &ops) && !ops);
    } else {
        CHECK(!why && patch && mu_repository_verified(repo) == pass);
        CHECK(skip ? (!facts.started && !strcmp(facts.error, "not_executed")) : (facts.started && !facts.code));
        CHECK(mu_repository_operations(repo, &ops) == 4);
        CHECK(!strcmp(ops[0].before, "input") && !ops[0].after);
        CHECK(!strcmp(ops[1].before, "empty/0") && !ops[1].after);
        CHECK(!ops[2].before && !strcmp(ops[2].after, "another"));
        CHECK(!ops[3].before && !strcmp(ops[3].after, "new/file"));
        if (changed_source) append(config.source, "input", "later");
        if (changed_work) append(config.slot, "workspace/new/file", "later");
        if (extra) append(config.slot, "frozen/unexpected", "later");
        if (drift) {
            CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied);
        } else {
            CHECK(!mu_repository_publish(repo, &running, &effect) && effect.applied == 1 && effect.durable);
        }
    }
    CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
}

/* One binary dependency at the raw limit, 64 extra empty inputs and one
 * editable text file. A late byte differs without changing text or length. */
static void build_cases(mu_repository_config_t config, const char *mode)
{
    mu_repository_input_t files[66] = {{"blob", 0}, {"input", 1}};
    char names[64][16];
    size_t i;
    mu_repository_t *repo = NULL;
    const mu_repository_path_t *operations;
    const char *why, *patch;
    const char *check[] = {"/bin/sh", "-ec", "test $(wc -c < blob) -eq 1048576; cat input", NULL};
    mu_env_config_t cfg = {.write = 1, .timeout_ms = 5000};
    mu_env_t *env;
    mu_execution_t facts;
    mu_replacement_t effect;
    int edit = !strcmp(mode, "build-edit") || !strcmp(mode, "build-drift");
    if (!strncmp(mode, "build-auto-", 11)) {
        autonomous_cases(config, mode);
        return;
    }
    for (i = 0; i < 64; ++i) {
        CHECK(snprintf(names[i], sizeof(names[i]), "empty/%zu", i) > 0);
        files[i + 2].path = names[i];
    }
    config.full_build = 1;
    config.files = files;
    config.count = sizeof(files)/sizeof(*files);
    config.version_bytes = 1048576 + 6;
    if (!strcmp(mode, "build-total")) --config.version_bytes;
    if (!strcmp(mode, "build-oversize")) ++config.version_bytes;
    if (!strcmp(mode, "build-text")) files[0].editable = 1;
    if (!strcmp(mode, "build-clean")) {
        policy_t p = {.idle=1};
        mu_run_options_t o = mu_run_options_defaults();
        mu_submission_policy_t policy = {.context=&p, .authorize=review_command, .cancel={cancelled, &p}};
        mu_agent_model_t model = {.adapter={&p, 2, 4096, open_policy, prepare, commit, discard, done, NULL}};
        mu_submission_t *owner = NULL;
        config.version_bytes = 0;
        o.repository = &config;
        o.task.text = "Validate the unchanged build.";
        o.task.allow_read = o.task.require_runtime = 1;
        o.task.requests = 2;
        o.task.command_timeout_ms = 180001;
        why = mu_submission_open(&o, &policy, &owner);
        CHECK(why && !strcmp(why, "Invalid coding submission") && !mu_submission_close(&owner));
        o.task.command_timeout_ms = 180000;
        CHECK(!mu_submission_open(&o, &policy, &owner));
        CHECK(!mu_submission_run(owner, &model, NULL) && mu_submission_result(owner)->ready);
        CHECK(!mu_submission_review_repository(&owner, check, "start\n", &facts, &patch, &repo));
        CHECK(!owner && repo && !patch && facts.started && !facts.code);
        CHECK(!mu_repository_operations(repo, &operations) && !operations);
        CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
        return;
    }
    why = mu_repository_open(&config, &running, &repo);
    if (!strcmp(mode, "build-total") || !strcmp(mode, "build-oversize") ||
        !strcmp(mode, "build-text") || !strcmp(mode, "build-missing")) {
        CHECK(why && !strcmp(why, "Cannot capture repository inputs") && !mu_repository_close(repo));
        return;
    }
    if (why) fprintf(stderr, "build admission: %s\n", why);
    CHECK(!why && (cfg.runtime = mu_repository_candidate(repo, &cfg.workspace, &cfg.identity)));
    env = mu_env_open(&cfg);
    CHECK(env);
    if (edit) shell(env, "echo fixed >input");
    if (!strcmp(mode, "build-binary")) shell(env, "printf X | dd of=blob seek=1 bs=1 conv=notrunc 2>/dev/null");
    CHECK(!mu_env_close(env));
    why = mu_repository_review(repo, check, edit ? "fixed\n" : "start\n", &running, &facts, &patch);
    if (!strcmp(mode, "build-binary")) {
        CHECK(why && !patch && !facts.started);
    } else if (edit) {
        CHECK(!why && patch && facts.started && !facts.code);
        CHECK(mu_repository_operations(repo, &operations) == 1 && !strcmp(operations[0].before, "input"));
        CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, "review", patch, &running));
        if (!strcmp(mode, "build-drift")) append(config.source, "blob", "x");
        else CHECK(!mu_repository_publish(repo, &running, &effect) && effect.applied == 1 && effect.durable);
    } else CHECK(0);
    CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
}

/* Keep the version limit independent of how many files are empty. */
static void patch_edges(mu_repository_config_t config, const char *mode)
{
    mu_repository_input_t files[] = {{"blank", 1}, {"remove", 1}, {"last", 1}, {"pad", 0},
                                     {"second", 0}, {"empty", 0}};
    int large = strcmp(mode, "edges") && strcmp(mode, "oversized");
    const char *check[] = {"/bin/sh", "-ec", "test ! -s remove; cat blank last", NULL};
    const char *why, *patch;
    mu_repository_t *repo;
    mu_env_config_t cfg = {.write = 1, .timeout_ms = 5000};
    mu_env_t *env;
    mu_execution_t facts;
    mu_replacement_t result;
    config.files = files;
    config.count = large ? sizeof(files) / sizeof(*files) : 4;
    if (large) config.version_bytes = 524288;
    if (!strcmp(mode, "patch-over")) files[3].editable = 1;
    why = mu_repository_open(&config, &running, &repo);
    if (!strcmp(mode, "oversized") || !strcmp(mode, "large-over") || !strcmp(mode, "file-over")) {
        CHECK(why && !strcmp(why, "Cannot capture repository inputs") && !mu_repository_close(repo));
        return;
    }
    CHECK(!why && (cfg.runtime = mu_repository_candidate(repo, &cfg.workspace, &cfg.identity)));
    env = mu_env_open(&cfg);
    CHECK(env);
    shell(env, "echo hi >blank; : >remove; printf new >last");
    if (!strcmp(mode, "large-grow")) shell(env, "printf x >>last");
    if (!strcmp(mode, "patch-over")) shell(env, "printf y | dd of=pad conv=notrunc 2>/dev/null");
    CHECK(!mu_env_close(env));
    if (!strcmp(mode, "large-grow") || !strcmp(mode, "patch-over")) {
        CHECK(mu_repository_review(repo, check, "hi\nnew", &running, &facts, &patch) && !facts.started && !patch);
        CHECK(mu_repository_publish(repo, &running, &result) && !result.applied && !mu_repository_close(repo));
        return;
    }
    CHECK(!mu_repository_review(repo, check, "hi\nnew", &running, &facts, &patch));
    CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, "review", patch, &running));
    if (!strcmp(mode, "large-drift")) {
        append(cfg.workspace, "empty", "x");
        CHECK(mu_repository_publish(repo, &running, &result) && !result.applied);
    } else CHECK(!mu_repository_publish(repo, &running, &result) && result.applied == 1 && result.durable);
    CHECK(!mu_repository_close(repo));
}

int main(int argc, char **argv)
{
    static const mu_repository_input_t files[] = {{"app/decimal.h", 1},
                                                  {"env/evidence/range.h", 1},
                                                  {"env/evidence/log.h", 0},
                                                  {"include/mu_cancel.h", 0},
                                                  {"include/mu_workspace_id.h", 0},
                                                  {"Makefile", 0},
                                                  {"main.c", 0},
                                                  {"range.c", 0}};
    const char *verify[] = {
        "/bin/bash", "-ec",
        "test ! -e /scratch/filter; if (echo bad >> app/decimal.h) 2>/dev/null; then exit 9; fi; test ! -e "
        "/evidence; "
        "cc -Iinclude -I. -x c -o /scratch/probe - <<'CHECK'\n"
        "#include <stdio.h>\n#include \"app/decimal.h\"\n#include \"env/evidence/range.h\"\n"
        "int main(void){size_t n=81;const char *a[]={\"0\",\"90\",\"-1\",\"\",\"18446744073709551616\"};"
        "for(int i=0;i<5;i++){int ok=mu_decimal(a[i],&n);printf(\"%d:%zu \",ok,n);}"
        "for(int i=0;i<7;i++)printf(\"%zu \",mu_job_length(i,6,4));return 0;}\nCHECK\n/scratch/probe",
        NULL};
    const char *expected = "1:0 1:90 0:90 0:90 0:90 4 4 4 3 2 1 0 ";
    mu_repository_t *repo;
    mu_env_config_t cfg = {.write = 1, .timeout_ms = 10000};
    mu_execution_t facts;
    mu_replacement_t effect;
    const char *patch, *why, *mode;
    char target[2048];
    if (argc == 4 && !strcmp(argv[1], "reconcile")) {
        /* A new process has neither the owner nor its publication receipt. */
        char *saved = malloc(MU_LOCAL_FILE_CAP + 1);
        size_t size;
        mu_workspace_id_t id = identity(argv[2]);
        char key[64];
        CHECK(snprintf(key, sizeof(key), "%ju:%ju", id.device, id.inode) > 0 && !strcmp(argv[3], key));
        CHECK(saved &&
              mu_workspace_read_text(argv[2], &id, "review", &running, saved, MU_LOCAL_FILE_CAP + 1, &size, NULL,
                                     &why) == MU_WORKSPACE_OK &&
              size);
        CHECK(!mu_repository_reconcile(argv[2], &id, "changes.patch", saved, &running));
        CHECK(mu_repository_reconcile(argv[2], &id, "changes.patch", NULL, &running));
        free(saved);
        return 0;
    }
#ifdef MU_WITH_STORE
    CHECK(argc == 6 || argc == 7);
#else
    CHECK(argc == 6);
#endif
    mode = argv[1];
    mu_repository_config_t config = {
        .source = argv[4], .source_id = identity(argv[4]),
        .destination = argv[5], .destination_id = identity(argv[5]), .patch = "changes.patch",
        .slot = argv[3], .group = argv[2], .files = files, .count = sizeof(files) / sizeof(*files)
    };
    if (!strncmp(mode, "build-", 6)) {
        build_cases(config, mode);
        return 0;
    }
    if (!strncmp(mode, "mixed", 5)) {
        mixed(config, mode);
        return 0;
    }
    if (!strncmp(mode, "owned-", 6)) {
        owned_task(&config, mode, argc == 7 ? argv[6] : NULL, verify, expected);
        return 0;
    }
    if (!strcmp(mode, "edges") || !strcmp(mode, "oversized") || !strncmp(mode, "large", 5) ||
        !strcmp(mode, "file-over") || !strcmp(mode, "patch-over")) {
        patch_edges(config, mode);
        return 0;
    }
    why = mu_repository_open(&config, &running, &repo);
    if (!strcmp(mode, "bad-limit") || !strcmp(mode, "bad-disk") || !strcmp(mode, "not-leaf")) {
        CHECK(why && strstr(why, "no unrestricted fallback") && !mu_repository_close(repo));
        return 0;
    }
    if (why) fprintf(stderr, "open: %s\n", why);
    CHECK(!why && (cfg.runtime = mu_repository_candidate(repo, &cfg.workspace, &cfg.identity)));
    CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied);
    if (!strcmp(mode, "no-join")) {
        const char *probe[] = {"/bin/sh", "-c", "touch unauthorized", NULL};
        mu_env_t *env = mu_env_open(&cfg);
        CHECK(env && !mu_env_run(env, ".", probe, &running, &facts));
        CHECK(facts.error && facts.launch_errno && !mu_env_close(env));
        CHECK(!chdir(cfg.workspace) && access("unauthorized", F_OK) && !mu_repository_close(repo));
        return 0;
    }
    if (!strcmp(mode, "controls")) {
        controls(cfg, config.group);
        CHECK(!mu_repository_close(repo));
        return 0;
    }
    if (!strcmp(mode, "deny")) {
        repair(cfg, 0);
        CHECK(mu_repository_review(repo, verify, expected, &running, &facts, &patch) && !facts.started && !patch);
        CHECK(!mu_repository_close(repo));
        return 0;
    }
    if (!strncmp(mode, "decision-", 9)) {
        if (!decision_task(cfg, argc == 7 ? argv[6] : NULL, !strcmp(mode, "decision-deny"))) {
            CHECK(!mu_repository_close(repo));
            return 0;
        }
    } else
#ifdef MU_WITH_STORE
    if (argc == 7) {
        if (!recorded(cfg, mode, argv[6], config.slot)) {
            CHECK(!mu_repository_close(repo));
            return 0;
        }
    } else
#endif
    if (!strcmp(mode, "one") || !strcmp(mode, "two"))
        repair(cfg, !strcmp(mode, "one") ? 1 : 2);
    else {
        mu_env_t *env = mu_env_open(&cfg);
        CHECK(env);
        shell(env, "sed 's/(end - start + 1)/(end - start)/' env/evidence/range.h >/scratch/out; cat "
                   "/scratch/out >env/evidence/range.h");
        if (!strcmp(mode, "forged"))
            shell(env, "echo PASS public");
        else
            shell(env, "sed 's/\\*p <=/*p </' app/decimal.h >/scratch/out; cat /scratch/out >app/decimal.h");
        if (!strcmp(mode, "tamper")) shell(env, "echo 'int main(void){return 0;}' >main.c");
        if (!strcmp(mode, "extra")) shell(env, "touch .unexpected");
        if (!strcmp(mode, "mode")) shell(env, "chmod 700 app/decimal.h");
        CHECK(!mu_env_close(env));
    }
    why = mu_repository_review(repo, verify, expected, &running, &facts, &patch);
    if (!strcmp(mode, "forged") || !strcmp(mode, "tamper") || !strcmp(mode, "extra") || !strcmp(mode, "mode")) {
        CHECK(why && !patch && mu_repository_publish(repo, &running, &effect) && !effect.applied);
        CHECK(facts.started == (!strcmp(mode, "forged")));
        CHECK(!mu_repository_close(repo));
        return 0;
    }
    if (why) {
        fprintf(stderr, "review: %s\n", why);
        show(&facts);
    }
    CHECK(!why && patch && strstr(patch, "Uncommitted user change") && !strstr(patch, "private"));
    CHECK(!mu_repository_candidate(repo, &cfg.workspace, &cfg.identity));
    CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, "review", patch, &running));
    if (!strcmp(mode, "refuse")) {
        CHECK(!mu_repository_close(repo));
        return 0;
    }
    if (!strcmp(mode, "drift")) append(cfg.workspace, paths[0], "later");
    if (!strcmp(mode, "source")) append(config.source, paths[0], "later");
    if (!strcmp(mode, "conflict")) append(config.destination, config.patch, "existing");
    CHECK(snprintf(target, sizeof(target), "%s/%s", config.destination, config.patch) > 0);
    fail_sync = !strcmp(mode, "sync");
    fail_cleanup = !strcmp(mode, "cleanup");
    lost_receipt = !strcmp(mode, "unknown");
    why = mu_repository_publish(repo, !strcmp(mode, "cancel-after") ? &(mu_cancel_t){published, target} : &running,
                                &effect);
    if (!strcmp(mode, "drift") || !strcmp(mode, "source") || !strcmp(mode, "conflict")) {
        CHECK(why && !effect.applied);
    } else if (fail_cleanup) {
        CHECK(why && !effect.applied && effect.pending && effect.cleanup_error &&
              !strcmp(effect.error, "file_sync"));
        CHECK(mu_repository_close(repo));
        fail_cleanup = 0;
        CHECK(!mu_repository_close(repo));
        return 0;
    } else if (lost_receipt || fail_sync) {
        CHECK(why && effect.applied == (lost_receipt ? -1 : 1) && !effect.durable);
        if (fail_sync) CHECK(!strcmp(effect.error, "directory_sync"));
    } else {
        CHECK((why != NULL) == (!strcmp(mode, "cancel-after")) && effect.applied == 1 && effect.durable);
        CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, config.patch, patch, &running));
        CHECK(mu_repository_reconcile(config.destination, &config.destination_id, config.patch, "unrelated",
                                      &running));
    }
    CHECK(mu_repository_publish(repo, &running, &effect) && !effect.applied && !mu_repository_close(repo));
    return 0;
}
