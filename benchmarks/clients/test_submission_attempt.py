"""Compile an in-memory channel test. No submission, CLI, guest or tool may run."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]

# The test process has no application implementation linked into it. Use
# short memory transfers and simulate EOF, delayed consent and errors locally.
HARNESS = r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static unsigned char input[1048704], output[262240];
static size_t received, available, emitted;
static int premature, dropped, write_error, cancel_after_header;

static int wait_io(struct pollfd *ports, nfds_t count, int ms)
{
    if (count == 2) {
        assert(ms == 0);
        return premature || (emitted && received < available) || (received && dropped);
    }
    assert(count == 1 && ms > 0);
    ports[0].revents = ports[0].events;
    return 1;
}

static ssize_t consume(int fd, void *dst, size_t count)
{
    assert(fd == 0 && received <= available);
    if (count > available-received) count = available-received;
    if (count > 71) count = 71;
    memcpy(dst, input+received, count);
    received += count;
    return (ssize_t)count;
}

static ssize_t produce(int fd, const void *src, size_t count)
{
    assert(fd == 1 && count <= 512 && count <= sizeof(output)-emitted);
    if (write_error) return -1;
    if (count > 19) count = 19;
    memcpy(output+emitted, src, count);
    emitted += count;
    return (ssize_t)count;
}

#define main(...) unused_guest_main(__VA_ARGS__)
#define poll wait_io
#define read consume
#define write produce
#include "attempt.c"
#undef main
#undef poll
#undef read
#undef write

mu_run_options_t mu_run_options_defaults(void) { abort(); }
const char *mu_submission_instructions(const mu_run_options_t *o) { (void)o; abort(); }
mu_model_adapter_t mu_chat_model(mu_chat_config_t *c) { (void)c; abort(); }
const char *mu_submission_open(const mu_run_options_t *o, const mu_submission_policy_t *p,
                               mu_submission_t **s) { (void)o; (void)p; (void)s; abort(); }
const char *mu_submission_run(mu_submission_t *s, const mu_agent_model_t *m,
                             const mu_agent_model_t *a) { (void)s; (void)m; (void)a; abort(); }
const mu_submission_result_t *mu_submission_result(const mu_submission_t *s) { (void)s; abort(); }
const char *mu_submission_close(mu_submission_t **s) { (void)s; abort(); }
const char *mu_chat_failure_code(mu_bytes_t b) { (void)b; abort(); }

static int cancelled(void *ctx)
{
    return stopped(ctx) || (cancel_after_header && emitted);
}

int main(int argc, char **argv)
{
    channel_t ch = {.seq=9, .limit=REQUEST_LIMIT};
    const mu_cancel_t cancel = {cancelled, &ch};
    static const unsigned char name[] = "read_file", args[] = "a\n\0b\377";
    const mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=18,
        .data.action={16, {7, {name, sizeof(name)-1}, {args, sizeof(args)-1}}}};
    static char response[MU_CHAT_WIRE_CAP];
    size_t n = 1234567, before;
    long status = -1;
    const char *result;
    assert(argc >= 2);
    if (!strcmp(argv[1], "limit")) {
        assert(argc == 4);
        printf("%zu %zu\n", number(argv[2], REQUEST_LIMIT), number(argv[3], TOKEN_LIMIT));
        return 0;
    }
    if (!strcmp(argv[1], "inspect")) {
        mu_record_t records[2] = {{.kind=MU_RECORD_OBSERVATION, .request_id=2,
            .data.observation={1, 7, MU_ACTION_DENIED, {args, sizeof(args)-1}}},
            {.kind=MU_RECORD_DECISION, .request_id=3, .data.decision={.kind=MU_DECISION_COMPLETE,
                .text={name, sizeof(name)-1}}}};
        mu_submission_result_t s = {.dispatched=1, .ready=1,
            .session={.main_dispatches=2, .has_main=1, .main={.kind=MU_HOST_KERNEL_FINISH,
            .has_finish=1, .finish=MU_COMPLETED, .context={records, 2}}}};
        ch.posts = ch.replies = 2;
        assert(inspect(&s, &ch));
        s.ready = 0;
        assert(!inspect(&s, &ch));
        return 0;
    }
    available = fread(input, 1, sizeof(input), stdin);
    assert(feof(stdin));
    premature = !strcmp(argv[1], "premature");
    dropped = !strcmp(argv[1], "dropped");
    write_error = !strcmp(argv[1], "write-error");
    cancel_after_header = !strcmp(argv[1], "cancel");
    if (!strcmp(argv[1], "model") || !strcmp(argv[1], "exhausted") || cancel_after_header) {
        mu_http_result_t rc;
        if (!strcmp(argv[1], "exhausted")) ch.posts = ch.limit;
        rc = post(&ch, "{}", &cancel, response, sizeof(response), &n, &status);
        if (rc == MU_HTTP_OK) {
            assert(n <= sizeof(response) && status == 200 && ch.posts == 1 && ch.replies == 1);
            assert(!memcmp(response, input+received-n, n));
            result = "reply";
        } else {
            assert(n == 1234567 && status == -1 && !ch.replies);
            result = rc == MU_HTTP_BUDGET ? "budget" : rc == MU_HTTP_CAPACITY ? "capacity" : "failed";
        }
    } else {
        mu_host_authorization_t vote = authorize(&ch, &r);
        assert(ch.allowed == (size_t)(vote == MU_HOST_AUTH_ALLOW));
        assert(ch.denied == (size_t)(vote == MU_HOST_AUTH_DENY));
        result = ch.allowed ? "yes" : ch.denied ? "no" : "failed";
    }
    if (ch.failed) {
        before = emitted;
        assert(authorize(&ch, &r) == MU_HOST_AUTH_ERROR);
        assert(post(&ch, "{}", &cancel, response, sizeof(response), &n, &status) != MU_HTTP_OK);
        assert(emitted == before);
    } else assert(!strcmp(result, "yes") || !strcmp(result, "no") || !strcmp(result, "reply"));
    printf("%s\n", result);
    assert(fwrite(output, 1, emitted, stdout) == emitted);
    return 0;
}
'''


class SubmissionAttempt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.fixture = Path(work.name) / 'memory'
        flags = ['-I' + str(ROOT / path) for path in
                 ('include', 'app/coding', 'environment', 'adapters', 'third_party/yyjson', 'benchmarks/clients')]
        command = ['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-Wpedantic', *flags]
        subprocess.run([*command, '-fsyntax-only', ROOT / 'benchmarks/clients/attempt.c'], check=True)
        subprocess.run([*command, '-x', 'c', '-', '-o', cls.fixture], input=HARNESS.encode(), check=True)

    def exchange(self, mode, message):
        completed = subprocess.run([self.fixture, mode], input=message, capture_output=True,
                                   cwd=self.fixture.parent, timeout=5, check=True)
        self.assertEqual(completed.stderr, b'')
        outcome, frame = completed.stdout.split(b'\n', 1)
        return outcome, frame

    def test_canonical_grants(self):
        for values, expected in [(('70', '393216'), b'70 393216'), (('1', '1'), b'1 1'),
                                 (('71', '393217'), b'0 0'), (('0', '+1'), b'0 0'),
                                 (('01', '1 '), b'0 0'), (('2' * 90, '-1'), b'0 0')]:
            raw = subprocess.check_output([self.fixture, 'limit', *values], cwd=self.fixture.parent)
            self.assertEqual(raw, expected + b'\n')

    def test_even_reads_need_individual_votes_on_the_exact_bytes(self):
        frame = b'10 approve 18 16 7 9 5\nread_filea\n\x00b\xff'
        for vote in (b'yes', b'no'):
            self.assertEqual(self.exchange('action', b'10 '+vote+b'\n'), (vote, frame))
        for bad in [b'', b'9 yes\n', b'11 yes\n', b'010 yes\n', b'10 model 3\nyes', b'10 yes\x00\n',
                    b'10 yes\n11 yes\n', b'10 yes\r\n', b'10 y', b'10 ' + b'y'*100 + b'\n']:
            self.assertEqual(self.exchange('action', bad), (b'failed', frame))

    def test_channel_loss_stops_before_an_effect(self):
        for mode in ('premature', 'write-error'):
            self.assertEqual(self.exchange(mode, b'10 yes\n'), (b'failed', b''))
        for mode in ('dropped', 'cancel'):
            self.assertEqual(self.exchange(mode, b'10 yes\n')[0], b'failed')

    def test_native_bytes_are_bounded_and_correlated(self):
        frame = b'10 model 2\n{}'
        for body in (b'{\n}', b' ' * (1048576-2) + b'{}'):
            packet = b'10 model '+str(len(body)).encode()+b'\n'+body
            self.assertEqual(self.exchange('model', packet), (b'reply', frame))
        for bad in [b'9 model 2\n{}', b'10 yes\n', b'10 model 0\n', b'10 model 03\nabc',
                    b'10 model 3\nx\x00y', b'10 model 3\n{}', b'10 model 2\n{}1 yes\n']:
            self.assertEqual(self.exchange('model', bad), (b'failed', frame))
        self.assertEqual(self.exchange('model', b'10 model 1048577\n'), (b'capacity', frame))
        self.assertEqual(self.exchange('exhausted', b''), (b'budget', b''))

    def test_diagnostics_omit_text_and_tool_payloads(self):
        run = subprocess.run([self.fixture, 'inspect'], capture_output=True,
                             cwd=self.fixture.parent, timeout=5, check=True)
        self.assertEqual(run.stdout, b'')
        self.assertIn(b'OBS 2 1 7 ', run.stderr)
        self.assertIn(b'DECISION 3 ', run.stderr)
        self.assertNotIn(b'read_file', run.stderr)
        self.assertNotIn(b'a\n\x00b\xff', run.stderr)


if __name__ == '__main__':
    unittest.main()
