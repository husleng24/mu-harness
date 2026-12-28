"""Loopback-only outer HTTP around the real pinned study peers, with deterministic reply loss."""
from contextlib import closing
import http.client
from pathlib import Path
import tempfile
from threading import Barrier, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import channel_test as c
import study_tls as tls


class Segments(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.left, self.right = root/'left', root/'right'
        for path in (self.left, self.right):
            path.mkdir(mode=0o700)
            c.identity(path)
        self.server = c.FixtureServer(('127.0.0.1', 0), c.Handler)
        self.server.maximum = tls.MAX_FLIGHT
        self.server.pin = c.sha((self.left/'endpoint.pem').read_bytes())
        self.server.run_id, self.server.folder = '1234', self.right
        self.handled = []
        self.reply = bytes(range(256))*512
        def handle(body):
            self.handled.append(body)
            return self.reply
        self.server.delivery = SimpleNamespace(handle=handle, flights=8)
        self.enterContext(patch.object(c, 'phase'))
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.enterContext(patch.object(c, 'connection', side_effect=lambda *_: self.conn()))
        self.sent = []
        def send(raw):
            packet = c.packet(raw, (self.left/'endpoint.pem').read_bytes(), tls.MAX_FLIGHT)
            self.sent.append(packet)
            return c.post('test.invalid', packet, tls.MAX_FLIGHT)
        self.client = tls.Client(*c.private(self.left), (self.right/'endpoint.pem').read_bytes(), '1234', send)

    def conn(self):
        return http.client.HTTPConnection(*self.server.server_address, timeout=2)

    def test_concurrent_saved_reads_are_ordered_with_one_recovery_and_one_execution(self):
        original = c._http
        meeting = Barrier(2, timeout=2)
        indexes = []

        def reordered(host, context, maximum, body, headers=None, **kw):
            index = int(headers['X-Mu-Part']) if headers else 0
            indexes.append(index)
            if index >= 3:
                self.assertIsNone(body)
            if index in (3, 4) and indexes.count(index) == 1:
                meeting.wait()
                if index == 3:
                    raise c._LostReply()
            return original(host, context, maximum, body, headers, **kw)

        with patch.object(c, '_http', side_effect=reordered):
            self.assertEqual(self.client.exchange(b'one'), self.reply)
        self.assertEqual(indexes.count(3), 2)
        self.assertEqual(indexes.count(4), 1)
        self.assertEqual(self.handled, [b'one'])
        self.assertEqual(self.client.close(), self.server.peer.receipt())

    def test_parallel_tail_handshakes_do_not_retry_in_lockstep(self):
        # All four first handshakes fail together. A recovery handshake
        # must finish before its peers back off, while GETs still overlap.
        from threading import Event, Lock, local
        ready, reading = Barrier(4, timeout=3), Barrier(4, timeout=3)
        state = local()
        connect, receive, http = c.connection, c._receive, c._http
        retry, active, contested = [], Lock(), Event()

        def segment(host, context, maximum, body, headers=None, **kw):
            state.index = int(headers['X-Mu-Part']) if headers else 0
            state.fail = 3 <= state.index < 7
            return http(host, context, maximum, body, headers, **kw)

        def connection(*args):
            conn = connect(*args)
            if state.fail:
                state.fail = False
                def fail():
                    ready.wait()
                    raise c.ssl.SSLEOFError()
                conn.connect = fail
            elif 3 <= state.index < 7:
                start = conn.connect
                def resume():
                    try:
                        start()
                    finally:
                        active.release()
                conn.connect = resume
            return conn

        def backoff(seconds):
            if not active.acquire(blocking=False):
                contested.set()
                self.fail('concurrent recovery handshake')
            retry.append((state.index, seconds))
            if len(retry) == 1:
                contested.wait(0.15)

        def read(conn, maximum):
            if 3 <= state.index < 7:
                reading.wait()
            return receive(conn, maximum)

        with patch.object(c, '_http', side_effect=segment), patch.object(c, 'connection', side_effect=connection), \
                patch.object(c.time, 'sleep', side_effect=backoff), patch.object(c, '_receive', side_effect=read):
            self.assertEqual(self.client.exchange(b'one'), self.reply)
        self.assertEqual(sorted(retry), [(i, 1) for i in range(3, 7)])
        self.assertEqual(self.handled, [b'one'])
        self.assertEqual(self.client.close(), self.server.peer.receipt())

    def test_all_tail_readers_share_one_loss_allowance(self):
        original = c._http
        indexes = []

        def missing(host, context, maximum, body, headers=None, **kw):
            index = int(headers['X-Mu-Part']) if headers else 0
            indexes.append(index)
            if index >= 3:
                raise c._LostReply()
            return original(host, context, maximum, body, headers, **kw)

        with patch.object(c, '_http', side_effect=missing), self.assertRaises(TimeoutError):
            self.client.exchange(b'one')
        self.assertEqual(indexes.count(0), 2)  # handshake and one application frame
        self.assertEqual(max(indexes), 6)
        self.assertEqual(len(indexes)-len(set(indexes))-1, c.EXTRA_READS)
        self.assertEqual(self.handled, [b'one'])
        with self.assertRaises(ValueError):
            self.client.exchange(b'two')

    def test_mid_response_loss_retrieves_cached_segment_without_replaying_peer(self):
        original = c._receive
        calls = []
        def interrupted(conn, maximum):
            calls.append(conn)
            if len(calls) == 4:
                response = conn.getresponse()
                self.assertTrue(response.read(31))
                response.close()
                raise TimeoutError
            return original(conn, maximum)
        with patch.object(c, '_receive', side_effect=interrupted):
            self.assertEqual(self.client.exchange(b'one'), self.reply)
        self.assertGreater(len(calls), 4)
        prior = self.sent[-1]
        self.assertEqual(self.client.exchange(b'two'), self.reply)
        for key, n in [(c.sha(prior), '0'), (c.sha(self.sent[-1]), '-1'), ('x', '0')]:
            with closing(self.conn()) as conn:
                conn.request('GET', '/reply', headers={'X-Mu-Flight': key, 'X-Mu-Part': n})
                self.assertEqual(conn.getresponse().status, 404)
        self.assertEqual(self.client.close(), self.server.peer.receipt())
        self.assertEqual(self.handled, [b'one', b'two'])
        self.assertEqual(self.server.steps, 4)
        self.assertFalse(self.server.failed)

    def test_lost_first_response_and_exhausted_reads_never_resubmit(self):
        original = c._receive
        counts = []
        def lost(conn, maximum):
            counts.append(1)
            if len(counts) == 1:
                return original(conn, maximum)
            with conn.getresponse() as response:
                response.read(1)
            raise TimeoutError
        with patch.object(c, '_receive', side_effect=lost), self.assertRaises(TimeoutError):
            self.client.exchange(b'one')
        self.assertEqual(len(counts), 5)
        self.assertEqual(self.handled, [b'one'])
        self.assertEqual(self.server.steps, 2)
        with self.assertRaises(ValueError):
            self.client.exchange(b'one')

    def saved_read_eof(self, failures):
        # One pre-send EOF, one submitted request whose headers never
        # arrive, then a broken outer handshake for the saved first part.
        opened = []
        self.reply = b'only result'
        receive = c._receive
        def connection(*_):
            conn = self.conn()
            opened.append(conn)
            if len(opened) == 2 or 4 <= len(opened) < 4+failures:
                def eof():
                    raise c.ssl.SSLEOFError()
                conn.connect = eof
            return conn

        def headers(conn, maximum):
            if len(opened) >= 3 and conn is opened[2]:
                with conn.getresponse() as response:
                    self.assertEqual(response.status, 200)
                raise TimeoutError('response headers')
            return receive(conn, maximum)

        with patch.object(c, 'connection', side_effect=connection), patch.object(c.time, 'sleep'), \
                patch.object(c, '_receive', side_effect=headers):
            self.assertEqual(self.client.exchange(b'one'), self.reply)
        return len(opened)

    def test_saved_part_handshake_loss_does_not_repeat_application_frame(self):
        self.assertEqual(self.saved_read_eof(3), 7)
        self.assertEqual(self.handled, [b'one'])
        self.assertEqual(self.server.steps, 2)
        self.assertEqual(self.client.close(), self.server.peer.receipt())

    def test_exhausted_saved_handshakes_close_the_exchange(self):
        with self.assertRaises(TimeoutError):
            self.saved_read_eof(3*c.EXTRA_READS)
        self.assertEqual(self.handled, [b'one'])
        self.assertEqual(self.server.steps, 2)
        with self.assertRaises(ValueError):
            self.client.exchange(b'two')

    def test_rehearsal_observes_the_interrupted_offset(self):
        import native_desktop
        self.reply = native_desktop.native_link.synthetic_flight()
        proof = native_desktop.interrupted_probe(self.client)
        self.assertEqual(proof['interrupted_after'], 18711)
        self.assertEqual(proof['plaintext_bytes'], 262144)
        self.assertEqual(self.handled, [native_desktop.native_link.PROBE])
        self.assertEqual(self.client.close(), self.server.peer.receipt())

    def test_wrong_segment_identity_stops_before_another_turn(self):
        original = c._receive
        calls = []
        def changed(conn, maximum):
            calls.append(1)
            data = original(conn, maximum)
            if len(calls) == 3:
                return bytes([data[0]^1])+data[1:]
            return data
        with patch.object(c, '_receive', side_effect=changed), self.assertRaises(ValueError):
            self.client.exchange(b'one')
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.handled, [b'one'])


if __name__ == '__main__':
    unittest.main()
