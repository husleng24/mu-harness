"""Local, synthetic model channel controls using the relinked mu run command."""
from contextlib import contextmanager
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r67_r71 import model_wire as wire
from r68.trace import analyze, capture, v

NATIVE = False


def encode(obj):
    return json.dumps(obj, separators=(',', ':')).encode()


def completion(text=None):
    choice = dict(role='assistant', content=text)
    if text is None:
        fn = dict(name='read_file', arguments='{"path":"sample","offset":0,"length":40}')
        choice.update(tool_calls=[dict(id='only-id', type='function', function=fn)])
    return encode(dict(id='fixture', choices=[dict(index=0, message=choice,
                  finish_reason='tool_calls' if text is None else 'stop')]))


class Wire(unittest.TestCase):
    def step(self, server, exchange, events, *, deadline=None):
        return wire.step(server, exchange, events, deadline=deadline, native=NATIVE)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.work = root/'case'
        self.work.mkdir()
        self.events = [dict(kind='start', ns=time.monotonic_ns())]
        self.tag = wire.NATIVE_TAG if NATIVE else wire.TAG
        self.limit = wire.NATIVE_REQUEST_BYTES if NATIVE else 262144

    @contextmanager
    def cli(self, *, key='mu-r67-synthetic', requests=4):
        if b'mu-r67-synthetic' not in BINARY.read_bytes():
            self.fail('requires dedicated study transport')
        self.db = Path(tempfile.mkdtemp(dir=self.work.parent))
        server, client = socket.socketpair()
        with server, client:
            server.settimeout(3)
            args = [BINARY, 'run', '--provider', 'deepseek', '--model', 'deepseek-flash', '--workspace', self.work,
                    '--store', self.db, '--allow-read', '--requests', str(requests), '--steps', '12',
                    '--max-tokens', '8192', '--reasoning-effort', 'high',
                    '--memory', 'native' if NATIVE else 'decision', '--', 'Find the line.']
            proc = subprocess.Popen(args, env=dict(HOME='/nonexistent', PATH='/usr/bin:/bin',
                    MU_DEEPSEEK_API_KEY=key, MU_R67_MODEL_FD=str(client.fileno())), pass_fds=(client.fileno(),),
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            client.close()
            try:
                yield server, proc
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate(timeout=3)

    def test_production_chat_feedback(self):
        for token in (b'one', b'two'):
            with self.subTest(token=token), self.cli() as (server, child):
                (self.work/'sample').write_bytes(token)
                self.events = [dict(kind='start', ns=time.monotonic_ns())]

                def exchange(seq, body):
                    self.assertNotIn(b'mu-r67-synthetic', body)
                    packet = json.loads(body)
                    self.assertEqual((packet['model'], packet['reasoning_effort']), ('deepseek-flash','high'))
                    self.assertFalse(packet['stream'])
                    if seq == 1:
                        return 200, completion()
                    self.assertEqual(seq, 2)
                    last = packet['messages'][-1]
                    self.assertEqual(last['tool_call_id'], 'only-id')
                    observed = json.loads(last['content'])
                    self.assertEqual(observed['status'], 'ok')
                    return 200, completion(json.loads(observed['output'])['content'])

                self.assertTrue(self.step(server, exchange, self.events))
                self.assertTrue(self.step(server, exchange, self.events))
                self.assertFalse(self.step(server, exchange, self.events))
                stdout, stderr = child.communicate(timeout=3)
                self.assertEqual((child.returncode, stdout.strip()), (0, token), stderr)
                self.assertIn(b'main_http_attempts=2', stderr)
                trace = capture(self.db/'memory.sqlite3', 1,
                                task_sha256='1'*64, initial_sha256=v.sha(token), events=self.events,
                                review=dict(complete=True, facts=[]))
                result = analyze(trace)
                self.assertTrue(result['complete_capture'])
                self.assertEqual(result['first']['feedback']['shown_request'], 3)
                self.assertEqual(result['requests'], 2)

    def test_http_failure_does_not_retry_or_leak(self):
        with self.cli() as (server, child):
            self.assertTrue(self.step(server, lambda n, b: (500, b'private-error'), self.events))
            out, err = child.communicate(timeout=3)
            self.assertNotEqual(child.returncode, 0)
            self.assertIn(b'main_http_attempts=1', err)
            self.assertIn(b'status=500', err)
            self.assertNotIn(b'private-error', out+err)

    def test_budget(self):
        with self.cli(requests=1) as (server, child):
            self.assertTrue(self.step(server, lambda n, b: (200, completion()), self.events))
            self.assertFalse(self.step(server, lambda n, b: self.fail('repeated'), self.events))
            _, err = child.communicate(timeout=3)
            self.assertNotEqual(child.returncode, 0)
            self.assertIn(b'main_http_attempts=1', err)

    def test_full_wire_response(self):
        reply = completion('bounded').ljust(1048576)
        with self.cli() as (server, child):
            self.assertTrue(self.step(server, lambda n, b: (200, reply), self.events))
            stdout, stderr = child.communicate(timeout=3)
            self.assertEqual((child.returncode, stdout.strip()), (0, b'bounded'), stderr)
            self.assertEqual(self.events[-1]['body'], reply)

    def test_queued_duplicate_rejected_before_dispatch(self):
        server, client = socket.socketpair()
        with server, client, self.assertRaises(ValueError):
            blob = wire.HEADER.pack(self.tag, 1, 0, 4) + b'test'
            client.sendall(blob+blob)
            self.step(server, lambda n, b: self.fail('pipelined'), self.events)

    def test_expired_deadline(self):
        server, client = socket.socketpair()
        with server, client, self.assertRaises(TimeoutError):
            client.sendall(wire.HEADER.pack(self.tag, 1, 0, 4) + b'test')
            self.step(server, lambda n, b: self.fail('after expiry'), self.events, deadline=time.monotonic()-1)

    def test_no_repair_after_exchange_error(self):
        def interrupted(seq, body):
            raise OSError('stopped')

        server, client = socket.socketpair()
        with server, client:
            blob = wire.HEADER.pack(self.tag, 1, 0, 4) + b'test'
            client.sendall(blob)
            with self.assertRaises(OSError):
                self.step(server, interrupted, self.events)
            self.assertEqual([r['kind'] for r in self.events], ['start', 'model'])
            client.sendall(blob)
            with self.assertRaises(ValueError):
                self.step(server, lambda n, b: self.fail('replayed'), self.events)

    def test_frame_failure_and_cancellation(self):
        for mode in ('truncated', 'wrong_sequence', 'oversize', 'cancel'):
            with self.subTest(mode=mode), self.cli() as (server, child):
                end = time.monotonic()+3
                header = wire.HEADER.unpack(wire._read(server, wire.HEADER.size, end))
                self.assertEqual(header[:3], (self.tag, 1, 0))
                self.assertEqual(len(wire._read(server, header[3], end)), header[3])
                if mode == 'cancel':
                    child.send_signal(signal.SIGINT)
                else:
                    size = 1048577 if mode == 'oversize' else 100
                    seq = 2 if mode == 'wrong_sequence' else 1
                    server.sendall(wire.HEADER.pack(self.tag, seq, 200, size))
                    if mode == 'truncated':
                        server.sendall(b'partial')
                        server.shutdown(socket.SHUT_WR)
                out, err = child.communicate(timeout=3)
                self.assertNotEqual(child.returncode, 0)
                self.assertIn(b'main_http_attempts=1', err)
                self.assertNotIn(b'partial', out+err)

    def test_unexpected_placeholder(self):
        with self.cli(key='synthetic-but-other') as (server, child):
            self.assertFalse(self.step(server, lambda n, b: self.fail('unexpected'), self.events))
            _, err = child.communicate(timeout=3)
            self.assertNotEqual(child.returncode, 0)
            self.assertIn(b'main_http_attempts=0', err)

    def test_bad_request_cannot_call_exchange(self):
        for seq, status, size in ((0,0,1), (1,200,1), (1,0,self.limit + 1), (1,0,0)):
            server, client = socket.socketpair()
            with server, client, self.assertRaises(ValueError):
                client.sendall(wire.HEADER.pack(self.tag, seq, status, size))
                self.step(server, lambda n, b: self.fail('unexpected'), self.events)

    def test_channel_does_not_negotiate(self):
        other = wire.TAG if NATIVE else wire.NATIVE_TAG
        server, client = socket.socketpair()
        with server, client, self.assertRaises(ValueError):
            client.sendall(wire.HEADER.pack(other, 1, 0, 1) + b'x')
            self.step(server, lambda n, b: self.fail('wrong protocol'), self.events)

    def test_request_capacity_both_ends(self):
        # The assistant's private field adjusts the second request by exactly
        # one byte per character, without requiring a large tool or user input.
        (self.work/'sample').write_bytes(b'feedback')

        def run(padding, expected):
            self.events = []
            answer = json.loads(completion())
            answer['choices'][0]['message']['reasoning_content'] = 'x' * padding
            with self.cli() as (server, child):
                self.assertTrue(self.step(server, lambda n, b: (200, encode(answer)), self.events))

                def exchange(seq, body):
                    self.assertEqual(seq, 2)
                    self.assertTrue(expected, 'over-budget request arrived')
                    self.assertIn(b'feedback', body)
                    return 200, completion('done')

                self.assertEqual(self.step(server, exchange, self.events), expected)
                stdout, stderr = child.communicate(timeout=3)
                if expected:
                    self.assertEqual((child.returncode, stdout.strip()), (0, b'done'), stderr)
                    return len(self.events[2]['body'])
                self.assertNotEqual(child.returncode, 0)
                self.assertIn(b'main_http_attempts=1', stderr)
                self.assertEqual(len(self.events), 2)

        base = run(0, True)
        self.assertLess(base, 262144)
        for size in (self.limit - 1, self.limit):
            self.assertEqual(run(size - base, True), size)
        run(self.limit + 1 - base, False)


if __name__ == '__main__':
    BINARY = Path(sys.argv.pop(1)).resolve()
    if '--native' in sys.argv:
        NATIVE = True
        sys.argv.remove('--native')
    unittest.main()
