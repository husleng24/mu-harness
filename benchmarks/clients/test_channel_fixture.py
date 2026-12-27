"""In-memory TLS fixture controls. OpenSSL creates only disposable test identities."""
import hashlib
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from channel_fixture import MAX_FLIGHT, Peer


def identity(root, name):
    cert, key = root/(name+".pem"), root/(name+".key")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-days", "1", "-subj", "/CN=mu-test.invalid",
                    "-addext", "subjectAltName=DNS:mu-test.invalid", "-addext", "basicConstraints=critical,CA:FALSE",
                    "-addext", "keyUsage=critical,digitalSignature", "-addext", "extendedKeyUsage=serverAuth,clientAuth",
                    "-out", cert, "-keyout", key], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=10, check=True)
    return cert, key


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.left = identity(root, "client")
        cls.right = identity(root, "server")
        cls.other = identity(root, "other")

    def pair(self, *, client_pin=None, server_pin=None, run="123"):
        return (Peer(*self.left, (client_pin or self.right)[0].read_bytes(), "123", server=False),
                Peer(*self.right, (server_pin or self.left)[0].read_bytes(), run, server=True))

    def test_six_flights_and_two_authenticated_closes(self):
        client, server = self.pair()
        raw = b""
        digest = hashlib.sha256()
        for i in range(6):
            side = (client, server)[i % 2]
            self.assertFalse(side.done)
            with self.assertRaises(ValueError):
                side.receipt()
            raw = side.step(raw)
            self.assertTrue(0 < len(raw) <= MAX_FLIGHT)
            digest.update(len(raw).to_bytes(4, "big")+raw)
            self.assertEqual(side.done, i == 5)
        self.assertFalse(client.done)
        self.assertEqual(client.step(raw), b"")
        self.assertTrue(client.done)

        def pin(path):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert(path.read_text())).hexdigest()
        result = dict(run="123", tls="TLSv1.3", synthetic=True, client_sha256=pin(self.left[0]),
                      server_sha256=pin(self.right[0]), transcript_sha256=digest.hexdigest())
        self.assertEqual(client.receipt(), result)
        self.assertEqual(server.receipt(), result)
        for side in (client, server):
            with self.assertRaises(ValueError):
                side.step(raw)

    def test_each_peer_requires_its_pinned_identity(self):
        for label in ("client_pin", "server_pin"):
            client, server = self.pair(**{label: self.other})
            response = server.step(client.step(b""))
            with self.subTest(label=label), self.assertRaises(ValueError):
                server.step(client.step(response))
            self.assertFalse(client.done or server.done)

    def test_run_is_bound_before_reply(self):
        client, server = self.pair(run="124")
        probe = client.step(server.step(client.step(b"")))
        with self.assertRaises(ValueError):
            server.step(probe)
        with self.assertRaises(ValueError):
            server.receipt()

    def test_only_complete_flights_no_retry(self):
        for i in range(6):
            for suffix in (b"", b"extra"):
                with self.subTest(i=i, suffix=suffix):
                    pair = self.pair()
                    raw = b""
                    for n in range(i+1):
                        raw = pair[n % 2].step(raw)
                    receiver = pair[(i+1) % 2]
                    with self.assertRaises(ValueError):
                        receiver.step(raw+suffix if suffix else raw[:-1])
                    self.assertFalse(receiver.done)
                    with self.assertRaises(ValueError):
                        receiver.step(raw)
                    with self.assertRaises(ValueError):
                        receiver.receipt()

    def test_changed_encrypted_confirmation_never_completes(self):
        client, server = self.pair()
        raw = client.step(b"")
        for _ in range(2):
            raw = client.step(server.step(raw))
        with self.assertRaises(ValueError):
            server.step(raw[:-1]+bytes([raw[-1] ^ 1]))
        self.assertFalse(client.done or server.done)
        with self.assertRaises(ValueError):
            server.receipt()

    def test_no_unexpected_start_or_unbounded_input(self):
        for raw in [b"", bytearray(b"abc"), b"x"*(MAX_FLIGHT+1)]:
            with self.assertRaises(ValueError):
                self.pair()[1].step(raw)
        with self.assertRaises(ValueError):
            self.pair()[0].step(b"unexpected")

    def test_bad_pins_and_assignment_rejected(self):
        pem = self.right[0].read_bytes()
        for bad in [b"", b"invalid", pem+pem, self.left[0].read_bytes()]:
            with self.assertRaises(ValueError):
                Peer(*self.left, bad, "123", server=False)
        for run in ["0", "0123", "-1", "1\n", "2.0", "１", 123, "x", "1"*21]:
            with self.assertRaises(ValueError):
                Peer(*self.left, pem, run, server=False)


if __name__ == "__main__":
    unittest.main()
