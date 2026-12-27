"""Loopback-only outer HTTP around the real pinned study peers, with deterministic reply loss."""
from contextlib import closing
import http.client
from pathlib import Path
import tempfile
from threading import Thread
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
