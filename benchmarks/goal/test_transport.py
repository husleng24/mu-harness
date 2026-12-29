"""Private synthetic fixtures. No endpoint, account or system resolver is used."""
from contextlib import redirect_stderr
from functools import partial
import hashlib
import io
import json
import multiprocessing
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import journal, meter, test_meter, transport
from goal.test_goal import experiment
import verify_goal as v

TOKEN = 'synthetic-only'


class Socket:
    """Feed actual http.client parsing and collect the outgoing HTTP bytes."""

    def __init__(self, response):
        self.response = response
        self.wire = bytearray()

    def sendall(self, data):
        self.wire.extend(data)

    def makefile(self, mode):
        return io.BytesIO(self.response)

    def close(self):
        pass


def simulated_worker(link, path, deadline):
    kind = {'/chat/completions': 'chat', '/responses': 'responses'}[path]
    raw = test_meter.payload(test_meter.wire(kind)[1])
    fixture_worker(link, path, deadline, response=b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(raw) + raw)


def fixture_worker(link, path, deadline, *, response):
    peer = Socket(response)
    with patch.object(socket, 'getaddrinfo', side_effect=AssertionError('unexpected resolver')), \
            patch.object(transport.http.client.HTTPSConnection, 'connect', lambda conn: setattr(conn, 'sock', peer)):
        transport._worker(link, path, deadline)
    if peer.wire.count(b'POST ') != 1:
        raise SystemExit(1)


def blocked_worker(link, path, deadline):
    time.sleep(60)


def unconfirmed_worker(link, path, deadline):
    fixture_worker(link, path, deadline, response=b'HTTP/1.1 500 Error\r\nContent-Length: 0\r\n\r\n')
    raise SystemExit(1)


class Wire(unittest.TestCase):
    def post(self, response, path='/chat/completions', **options):
        peer = Socket(response)
        self.peer = peer
        payload = b'{"fixture":"unchanged"}'
        deadline = transport._deadline(time.time_ns()//1_000_000 + 10000)
        with patch.object(socket, 'getaddrinfo', side_effect=AssertionError('unexpected resolver')), \
                patch.object(transport.http.client.HTTPSConnection, 'connect', lambda conn: setattr(conn, 'sock', peer)):
            return transport._post(path, TOKEN, payload, deadline, **options)

    def test_failure_receipts(self):
        body = b'{"error":{"type":"server_error","message":"private body"}}'
        for status, size, outcome in ((500, len(body), 'complete'), (500, len(body)+1, 'interrupted'),
                                      (401, len(body), 'complete'), (403, len(body), 'complete'),
                                      (403, len(body)+1, 'interrupted')):
            head = (b'HTTP/1.1 %d Test\r\nX-Request-Id: private-id\r\n'
                    b'Content-Length: %d\r\n\r\n' % (status, size))
            worker = partial(fixture_worker, response=head + body)
            with patch.object(transport, '_worker', worker):
                facts, raw = self.exchange()
            self.assertEqual(raw, b'')
            self.assertEqual(facts, dict(status=status, outcome=outcome,
                                         request_id_sha256=hashlib.sha256(b'private-id').hexdigest(),
                                         error_type='server_error' if outcome == 'complete' else None))

    def exchange(self, timeout=10000):
        deadline = time.time_ns()//1_000_000 + timeout
        return transport.exchange_once('/chat/completions', TOKEN, b'{}', deadline)

    def test_worker_must_finish(self):
        children = set(multiprocessing.active_children())
        for worker, timeout, outcome in ((blocked_worker, 300, 'timeout'), (unconfirmed_worker, 10000, 'interrupted')):
            with patch.object(transport, '_worker', worker):
                self.assertEqual(self.exchange(timeout),
                                 (dict(status=None, outcome=outcome, error_type=None, request_id_sha256=None), b''))
            self.assertEqual(set(multiprocessing.active_children()), children)

    def test_failure_framing(self):
        chunked = b'Transfer-Encoding: chunked\r\n\r\n'
        for suffix, outcome in (
                (b'Content-Length: 0\r\n\r\n', 'complete'),
                (b'Content-Length: 0\r\n', 'interrupted'),
                (b'Content-Length: 1048577\r\n\r\n', 'oversized'),
                (b'Content-Length: -1\r\n\r\n', 'malformed'),
                (b'Content-Length: 0\r\nContent-Length: 0\r\n\r\n', 'malformed'),
                (b'\r\n', 'malformed'),
                (chunked + b'2\r\n{}\r\n0\r\n\r\n', 'complete'),
                (chunked + b'2\r\n{}\r\n0\r\n', 'interrupted'),
                (chunked + b'2\r\n{}xx0\r\n\r\n', 'malformed'),
                (chunked + b'100001\r\n', 'oversized')):
            with self.subTest(suffix=suffix):
                facts, raw = self.post(b'HTTP/1.1 500 Test\r\n' + suffix, report=True)
                self.assertEqual(self.peer.wire.count(b'POST '), 1)
                self.assertEqual(facts['outcome'], outcome)
                self.assertIsNone(facts['error_type'])
                self.assertEqual(raw, b'')

    def test_http_completion_does_not_decode_success(self):
        head = b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n'
        facts, raw = self.post(head + b'bad', report=True)
        self.assertEqual((facts['status'], facts['outcome'], raw), (200, 'complete', b'bad'))
        facts, raw = self.post(head + b'ba', report=True)
        self.assertEqual((facts['status'], facts['outcome'], raw), (200, 'interrupted', b''))

    def test_unknown_and_sensitive_errors(self):
        for body in (b'raw secret', b'{"error":{"type":"private"}}',
                     b'{"error":{"type":"server_error","type":"server_error"}}',
                     b'{"error":{"type":["server_error"]}}', b'{"error":{"type":"server_error"}}' + b'['*5000):
            head = (b'HTTP/1.1 500 Error\r\nX-Request-ID: private\r\nX-Request-ID: duplicate\r\n'
                    b'Content-Length: %d\r\n\r\n' % len(body))
            self.assertEqual(self.post(head + body, report=True),
                             (dict(status=500, outcome='complete', error_type=None, request_id_sha256=None), b''))

    def test_report_timeout_and_disconnect(self):
        for error, outcome in ((TimeoutError, 'timeout'), (OSError, 'interrupted')):
            with patch.object(Socket, 'sendall', side_effect=error('private')) as send:
                self.assertEqual(self.post(b'', report=True),
                                 (dict(status=None, outcome=outcome, error_type=None, request_id_sha256=None), b''))
                send.assert_called_once()
            with patch.object(transport, '_body', side_effect=error('private')):
                facts, raw = self.post(b'HTTP/1.1 500 Test\r\nContent-Length: 1\r\n\r\n', report=True)
                self.assertEqual((facts['status'], facts['outcome'], raw), (500, outcome, b''))
                self.assertEqual(self.peer.wire.count(b'POST '), 1)

    def test_report_binding(self):
        with patch.object(transport, '_supervise') as start:
            for path, key, body in (('/elsewhere', TOKEN, b'{}'), ('/responses', 'a\nb', b'{}'),
                                    ('/responses', TOKEN, b'x'*1048577)):
                with self.assertRaisesRegex(ValueError, '^invalid request envelope$'):
                    transport.exchange_once(path, key, body, 1)
            start.assert_not_called()

    def test_bytes_and_endpoint(self):
        for path in ('/chat/completions', '/responses'):
            self.assertEqual(self.post(b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nraw', path), (200, b'raw'))
            self.assertTrue(self.peer.wire.startswith(f'POST {path} HTTP/1.1\r\n'.encode()))
            self.assertIn(b'Host: api.deepseek.com\r\n', self.peer.wire)
            self.assertIn(b'Authorization: Bearer synthetic-only\r\n', self.peer.wire)
            self.assertTrue(self.peer.wire.endswith(b'\r\n\r\n{"fixture":"unchanged"}'))

    def test_single_attempt(self):
        for code in (301, 307, 308, 401, 429, 503):
            raw = b'HTTP/1.1 %d Test\r\nLocation: https://unrelated.invalid/\r\nRetry-After: 0\r\n\r\n' % code
            self.assertEqual(self.post(raw), (code, b''))
            self.assertEqual(self.peer.wire.count(b'POST '), 1)

    def test_framing(self):
        head = b'HTTP/1.1 200 OK\r\n'
        chunked = b'Transfer-Encoding: chunked\r\n'
        self.assertEqual(self.post(head + chunked + b'\r\n2\r\nab\r\n1\r\nc\r\n0\r\n\r\n'), (200, b'abc'))
        for invalid in (b'Content-Length: 3\r\n\r\nab', b'Content-Length: -1\r\n\r\n',
                        b'Content-Length: 1048577\r\n\r\n', b'\r\nraw',
                        b'Content-Length: 1\r\nContent-Length: 1\r\n\r\nx',
                        chunked + b'Content-Length: 1\r\n\r\n0\r\n\r\n',
                        chunked + b'\r\n100001\r\n' + b'x'*1048577 + b'\r\n0\r\n\r\n',
                        b'Content-Encoding: gzip\r\nContent-Length: 1\r\n\r\nx'):
            with self.assertRaises(ValueError):
                self.post(head + invalid)
            self.assertEqual(self.peer.wire.count(b'POST '), 1)

    def test_limit_and_failure(self):
        raw = b'x' * 1048576
        self.assertEqual(self.post(b'HTTP/1.1 200 OK\r\nContent-Length: 1048576\r\n\r\n' + raw), (200, raw))
        with patch.object(Socket, 'sendall', side_effect=OSError('offline')) as send:
            with self.assertRaises(OSError):
                self.post(b'')
            send.assert_called_once()

    def test_incomplete_local_request_and_private_failure(self):
        deadline = transport._deadline(time.time_ns()//1_000_000 + 10000)
        for body in (b'{', b'{}'):
            parent, child = socket.socketpair()
            errors = io.StringIO()
            with parent, child, redirect_stderr(errors), patch.object(transport.signal, 'signal'), \
                    patch.object(transport.signal, 'setitimer'), \
                    patch.object(transport, '_post', side_effect=OSError(TOKEN)) as post:
                parent.sendall((2).to_bytes(4, 'big') + TOKEN.encode() + b'\n' + body)
                parent.shutdown(socket.SHUT_WR)
                with self.assertRaises(SystemExit) as stopped:
                    transport._worker(child, '/chat/completions', deadline)
                self.assertEqual(post.call_count, int(len(body) == 2))
                self.assertEqual(stopped.exception.code, 1)
                self.assertEqual(errors.getvalue(), '')
                self.assertEqual(parent.recv(1), b'')

    def test_deadline_clocks(self):
        with patch('time.time_ns', return_value=1000000), patch('time.monotonic_ns', return_value=0):
            with self.assertRaises(TimeoutError):
                transport._deadline(1)
            deadline = transport._deadline(2)
            for wall, mono in ((2000000, 0), (0, 1000000)):
                with patch('time.time_ns', return_value=wall), patch('time.monotonic_ns', return_value=mono):
                    with self.assertRaises(TimeoutError):
                        transport._remaining(deadline)


class Gate(unittest.TestCase):
    def setUp(self):
        resolver = patch.object(socket, 'getaddrinfo', side_effect=AssertionError('unexpected resolver'))
        resolver.start()
        self.addCleanup(resolver.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        manifest = experiment()
        terms = json.loads(meter.APPROVAL.read_bytes())
        now = time.time_ns() // 1_000_000
        manifest['policy'].update({key: terms[key] for key in (
            'model', 'effort', 'rates', 'reserve_rates', 'max_requests', 'trial_units', 'total_units')})
        manifest['policy'].update(service='DeepSeek', authorization_sha256=v.sha(meter.APPROVAL.read_bytes()),
                                  window=dict(start_ms=now-1000, end_ms=now+90000))
        manifest['plan_sha256'] = v.plan_digest(manifest)
        self.book = journal.create(Path(folder.name), manifest)
        self.deadline = now+30000

    def approve(self, position, protocol, rid, outbound):
        stamp = v.sha(outbound)
        return dict(plan_sha256=self.book.plan, position=position, protocol=protocol, id=rid, body_sha256=stamp,
                    model=self.book.policy['model'], effort='high', service='DeepSeek', deadline_ms=self.deadline,
                    input_bound=128, isolated=True, authorized=True, grader_ready=True, price_current=True)

    def gate(self, protocol='chat', token=TOKEN):
        return transport.deepseek_meter(self.book, test_meter.POSITION, protocol, self.approve, token)

    def test_binding(self):
        for bad in ('', 'a\nb', 'a b', None):
            with self.assertRaises(ValueError):
                self.gate(token=bad)
        with self.assertRaises(ValueError):
            self.gate('unverified')
        self.book.policy['service'] = 'other'
        with self.assertRaises(ValueError):
            self.gate()

    def test_synthetic_terms_never_bind_network(self):
        terms = dict(meter.approval(self.book.policy), synthetic=True)
        with patch.object(meter, 'approval', return_value=terms), patch.object(transport, '_exchange') as send:
            with self.assertRaises(ValueError):
                self.gate()
            send.assert_not_called()
        self.assertIsNone(self.book.status()['pending'])

    def test_metered_protocols(self):
        with patch.object(transport, '_worker', simulated_worker):
            for index, kind in enumerate(('chat', 'responses'), 1):
                request, reply = map(test_meter.payload, test_meter.wire(kind))
                self.assertEqual(self.gate(kind).exchange(str(index), request), reply)
                self.assertEqual(self.book.status()['charged'], 1804*index)
                self.assertIsNone(self.book.status()['pending'])
        self.assertNotIn(TOKEN, str(self.book.events(test_meter.POSITION)))

    def test_refused_preflight_does_not_spawn(self):
        self.deadline = 1
        with patch.object(transport, '_exchange') as send, self.assertRaises(meter.Stopped):
            self.gate().exchange('blocked', test_meter.payload(test_meter.wire('chat')[0]))
        send.assert_not_called()
        self.assertIsNone(self.book.status()['pending'])

    def test_explicit_replacement_without_amendment_cannot_spawn_as_trial_one(self):
        def preflight(*args):
            return dict(self.approve(*args), trial=2)

        with patch.object(transport, '_exchange') as send:
            gate = transport.deepseek_meter(self.book, test_meter.POSITION, 'chat', preflight, TOKEN, trial=2)
            with self.assertRaisesRegex(meter.Stopped, 'reservation'):
                gate.exchange('second', test_meter.payload(test_meter.wire('chat')[0]))
            send.assert_not_called()
        self.assertFalse(self.book.events(test_meter.POSITION))
        self.assertFalse(self.book.events(test_meter.POSITION, trial=2))

    def test_capacity_before_process(self):
        request = test_meter.wire('chat')[0]
        request['messages'][0]['content'] = 'x' * 1048576
        with patch.object(transport, '_exchange') as send, self.assertRaises(meter.Stopped):
            self.gate().exchange('oversize', test_meter.payload(request))
        send.assert_not_called()
        self.assertEqual(self.book.status()['pending'], 'oversize')

    def test_hard_stop(self):
        children = set(multiprocessing.active_children())
        now = time.monotonic()
        self.deadline = time.time_ns()//1_000_000 + 500
        gate = self.gate()
        with patch.object(transport, '_worker', blocked_worker):
            with self.assertRaisesRegex(meter.Stopped, '^exchange stopped at transport$'):
                gate.exchange('blocked', test_meter.payload(test_meter.wire('chat')[0]))
        self.assertGreaterEqual(time.monotonic() - now, 0.4)
        self.assertLess(time.monotonic() - now, 5)
        self.assertEqual(self.book.status()['pending'], 'blocked')
        self.assertEqual(self.book.status()['reserved'], test_meter.HOLD)
        self.assertTrue(gate.closed)
        self.assertEqual(set(multiprocessing.active_children()), children)


if __name__ == '__main__':
    unittest.main()
