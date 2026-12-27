"""Memory-only controls for one synthetic sequence of study records."""
import hashlib
from pathlib import Path
import ssl
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_tls as study
from test_channel_fixture import identity


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.left = identity(root, "client")
        cls.right = identity(root, "server")
        cls.other = identity(root, "other")[0].read_bytes()

    def pair(self, *, run="123", client_pin=None, server_pin=None, handle=None, change=None):
        self.requests, self.flights = [], []

        def process(body):
            self.requests.append(body)
            return handle(body) if handle else body[::-1]

        server = study.Server(*self.right, server_pin or self.left[0].read_bytes(), run, process)

        def wire(raw):
            self.flights.append(raw)
            return change(len(self.flights), raw) if change else raw

        client = study.Client(*self.left, client_pin or self.right[0].read_bytes(), "123",
                              lambda raw: wire(server.step(wire(raw))))
        return client, server

    def test_multiple_rounds_maximum_record_and_mutual_close(self):
        client, server = self.pair()
        bodies = [b"first", bytes(range(256))*6144, b"last"]
        for body in bodies:
            self.assertEqual(client.exchange(body), body[::-1])
            self.assertFalse(server.done)
            with self.assertRaises(ValueError):
                server.receipt()
        self.assertEqual(self.requests, bodies)
        result = client.close()
        self.assertTrue(server.done)
        self.assertEqual(result, server.receipt())
        self.assertEqual(len(self.flights), 2*(len(bodies)+2))
        digest = hashlib.sha256()
        for raw in self.flights:
            self.assertTrue(0 < len(raw) <= study.MAX_FLIGHT)
            digest.update(len(raw).to_bytes(4, "big")+raw)

        def pin(pair):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pair[0].read_text())).hexdigest()
        self.assertEqual(result, dict(run="123", tls="TLSv1.3", exchanges=3,
                                      client_sha256=pin(self.left), server_sha256=pin(self.right),
                                      transcript_sha256=digest.hexdigest()))
        with self.assertRaises(ValueError):
            client.exchange(b"late")
        with self.assertRaises(ValueError):
            server.step(self.flights[-2])

    def test_wrong_peer_or_run_prevents_first_handler_call(self):
        for opts in (dict(client_pin=self.other), dict(server_pin=self.other), dict(run="1234")):
            client, server = self.pair(**opts)
            with self.subTest(options=tuple(opts)), self.assertRaises(ValueError):
                client.exchange(b"first")
            self.assertEqual(self.requests, [])
            self.assertFalse(server.done)
            self.check_stopped(client)

    def check_stopped(self, client):
        count = len(self.flights)
        with self.assertRaises(ValueError):
            client.exchange(b"retry")
        with self.assertRaises(ValueError):
            client.close()
        self.assertEqual(len(self.flights), count)

    def test_each_flight_must_arrive_intact_and_exactly_once(self):
        for index in range(1, 9):
            for case, damage in enumerate((lambda data: data[:-1], lambda data: data+b"!", lambda data: data*2,
                                           lambda data: data[:-1]+bytes([data[-1]^1]))):
                client, server = self.pair(change=lambda n, raw: damage(raw) if n == index else raw)
                with self.subTest(index=index, damage=damage), self.assertRaises(ValueError):
                    client.exchange(b"first")
                    client.exchange(b"second")
                    client.close()
                # A structurally valid modified ClientHello is detected by
                # transcript authentication when processing ServerHello.
                if index == 1 and case == 3:
                    self.assertIn(len(self.flights), (1, 2))
                else:
                    self.assertEqual(len(self.flights), index)
                self.assertEqual(self.requests, [b"first", b"second"][:max(0, min(2, (index-2)//2))])
                self.check_stopped(client)
                if index % 2:
                    with self.assertRaises(ValueError):
                        server.step(self.flights[-1])
                if index < 8:
                    self.assertFalse(server.done)
                    with self.assertRaises(ValueError):
                        server.receipt()

    def test_replay_does_not_redeliver(self):
        client, server = self.pair()
        client.exchange(b"first")
        with self.assertRaises(ValueError):
            server.step(self.flights[2])
        with self.assertRaises(ValueError):
            client.exchange(b"next")
        self.assertEqual(self.requests, [b"first"])
        self.assertFalse(server.done)

    def test_authenticated_invalid_frame_rejected_before_effect(self):
        for kind, run, seq, size in [(b"MU1R", b"123", 0, 1), (b"MU1Q", b"321", 0, 1),
                                      (b"MU1Q", b"123", 1, 1), (b"MU1Q", b"123", 0, 2),
                                      (b"MU1Q", b"123", 0, 0), (b"MU1Q", b"123", 0, study.MAX_FRAME+1)]:
            client, server = self.pair()
            raw = study._HEADER.pack(kind, run, seq, size) + b"x"
            with patch.object(client, "_send", side_effect=lambda *args: client._tls.write(raw)):
                with self.subTest(kind=kind, run=run, seq=seq, size=size), self.assertRaises(ValueError):
                    client.exchange(b"x")
            self.assertEqual(self.requests, [])
            self.assertFalse(server.done)
            self.check_stopped(client)

    def test_limits_on_both_sides(self):
        for body in (b"", bytearray(b"x"), b"x"*(study.MAX_FRAME+1)):
            client, _ = self.pair()
            with self.assertRaises(ValueError):
                client.exchange(body)
            self.assertEqual(self.flights, [])
            self.check_stopped(client)
            client, server = self.pair(handle=lambda _: body)
            with self.assertRaises(ValueError):
                client.exchange(b"x")
            self.check_stopped(client)
            self.assertFalse(server.done)
        for raw in (b"", bytearray(b"x"), b"x"*(study.MAX_FLIGHT+1)):
            client, server = self.pair()
            with self.assertRaises(ValueError):
                server.step(raw)
            with self.assertRaises(ValueError):
                client.exchange(b"x")
            self.assertEqual(self.requests, [])

    def test_authenticated_extra_data_rejected_before_handler(self):
        for separate in (False, True):
            client, server = self.pair()
            client.exchange(b"first")

            def extra(*args):
                raw = study._HEADER.pack(b"MU1Q", b"123", 1, 1) + b"x"
                if separate:
                    client._tls.write(raw)
                    client._tls.write(b"!")
                else:
                    client._tls.write(raw + b"!")

            with patch.object(client, "_send", side_effect=extra), self.assertRaises(ValueError):
                client.exchange(b"x")
            self.assertEqual(self.requests, [b"first"])
            self.assertFalse(server.done)
            self.check_stopped(client)

    def test_no_retry_after_effect_or_transport_failure(self):
        def fail(*args):
            raise RuntimeError("callback stopped")

        for options in (dict(handle=fail), dict(change=fail)):
            client, server = self.pair(**options)
            with self.assertRaisesRegex(RuntimeError, "callback stopped"):
                client.exchange(b"x")
            self.check_stopped(client)
            self.assertFalse(server.done)
            if "handle" in options:
                with self.assertRaises(ValueError):
                    server.step(self.flights[-1])
                self.assertEqual(self.requests, [b"x"])

    def test_no_open_on_close(self):
        client, _ = self.pair()
        with self.assertRaises(ValueError):
            client.close()
        self.check_stopped(client)
        self.assertEqual(self.flights, [])


if __name__ == "__main__":
    unittest.main()
