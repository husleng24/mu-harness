"""Single-use synthetic TLS 1.3 peers. No sockets, commands or application payload input."""
import hashlib
from pathlib import Path
import re
import ssl

MAX_FLIGHT = 16384  # One complete flight, ample for the short P-256 leaf fixtures.
_CERT_BYTES = 4096
_NAME = "mu-test.invalid"


def _check(condition):
    if not condition:
        raise ValueError("invalid synthetic TLS exchange")


def _leaf(raw):
    _check(type(raw) is bytes and 0 < len(raw) <= _CERT_BYTES)
    der = ssl.PEM_cert_to_DER_cert(raw.decode("ascii"))
    _check(ssl.DER_cert_to_PEM_cert(der).encode() == raw)
    return der


class PinnedTLS:
    """One in-memory TLS 1.3 connection with a dedicated leaf pinned at each end."""

    def __init__(self, cert: Path, key: Path, other_pem: bytes, run: str, *, server: bool):
        _check(type(server) is bool and type(run) is str and re.fullmatch("[1-9][0-9]{0,19}", run))
        with cert.open("rb") as f:
            own = _leaf(f.read(_CERT_BYTES+1))
        self._peer = _leaf(other_pem)
        _check(own != self._peer)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cadata=self._peer)
        context.load_cert_chain(cert, key, password=b"")
        if server:
            context.num_tickets = 0
        self._incoming, self._outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self._tls = context.wrap_bio(self._incoming, self._outgoing, server_side=server,
                                     server_hostname=None if server else _NAME)
        self._run = run
        self._client, self._server = (self._peer, own) if server else (own, self._peer)
        self._digest = hashlib.sha256()

    def _frame(self, raw):
        self._digest.update(len(raw).to_bytes(4, "big"))
        self._digest.update(raw)

    def _start(self):
        try:
            self._tls.do_handshake()
        except ssl.SSLWantReadError:
            return
        raise ValueError("unexpected handshake completion")

    def _authenticate(self):
        self._tls.do_handshake()
        _check(self._tls.version() == "TLSv1.3" and self._tls.getpeercert(binary_form=True) == self._peer)

    def _proof(self, **facts):
        return dict(run=self._run, **facts, tls="TLSv1.3",
                    client_sha256=hashlib.sha256(self._client).hexdigest(),
                    server_sha256=hashlib.sha256(self._server).hexdigest(),
                    transcript_sha256=self._digest.hexdigest())


class Peer(PinnedTLS):
    """Exchange six complete flights, alternating from the client. Never retry a failed step.

    Only the initiating client supplies b'' to start. The server's last flight
    acknowledges the client's authenticated close. Deliver it before comparing
    receipts. The client's final step returns b'' and needs no further transport.
    """

    def __init__(self, cert: Path, key: Path, other_pem: bytes, run: str, *, server: bool):
        super().__init__(cert, key, other_pem, run, server=server)
        self._phase = int(server)

    @property
    def done(self) -> bool:
        return self._phase == 7

    def _advance(self, phase):
        if phase < 2:
            return self._start()
        if phase in (2, 3):
            self._authenticate()
        if phase < 6:
            frames = [f"mu-test-v1 {self._run} {label}\n".encode() for label in ("probe", "reply", "confirm")]
            if phase > 2:
                expected = frames[phase-3]
                _check(self._tls.read(len(expected)+1) == expected)
            if phase < 5:
                outgoing = frames[phase-2]
                _check(self._tls.write(outgoing) == len(outgoing))
        if phase == 4:
            # Send close_notify after the confirmation. Only the server's own
            # authenticated close in phase 6 can finish the client.
            try:
                self._tls.unwrap()
            except ssl.SSLWantReadError:
                return
            raise ValueError("premature peer closure")
        if phase >= 5:
            self._tls.unwrap()

    def step(self, raw: bytes) -> bytes:
        """Consume one complete flight. Reject partial or surplus bytes permanently."""
        phase, self._phase = self._phase, -1
        try:
            _check(0 <= phase <= 6 and type(raw) is bytes and len(raw) <= MAX_FLIGHT and bool(raw) == (phase != 0))
            if raw:
                self._frame(raw)
                _check(self._incoming.write(raw) == len(raw))
            self._advance(phase)
            _check(not self._incoming.pending and not self._tls.pending())
            out = self._outgoing.read()
            _check(len(out) <= MAX_FLIGHT and bool(out) == (phase != 6))
            if out:
                self._frame(out)
        except (ssl.SSLError, ValueError):
            raise ValueError("synthetic TLS exchange stopped") from None
        self._phase = min(7, phase+2)
        return out

    def receipt(self) -> dict:
        """Identical redacted proof on both peers after complete mutual shutdown."""
        _check(self.done)
        return self._proof(synthetic=True)
