"""One serial exchange of approved μ study records. No sockets or authorization.

Callers own application validation, deadlines and the transport of complete TLS
flights. A failure permanently stops that peer. Do not retry an uncertain effect.
"""
from contextlib import contextmanager
import ssl
import struct

if __package__:
    from .channel_fixture import PinnedTLS
else:
    from channel_fixture import PinnedTLS

MAX_FRAME = 1536 * 1024  # One study record, including its application envelope.
MAX_FLIGHT = 2 * 1024 * 1024  # Also accommodates TLS records and the client handshake.
_HEADER = struct.Struct("!4s20sQI")  # Protocol and role, run, exchange index, byte count.


def _check(ok):
    if not ok:
        raise ValueError("study TLS exchange stopped")


def _payload(raw):
    _check(type(raw) is bytes and 0 < len(raw) <= MAX_FRAME)


class _Channel(PinnedTLS):
    def __init__(self, cert, key, other_pem, run, *, server):
        super().__init__(cert, key, other_pem, run, server=server)
        self._id = run.encode("ascii").ljust(20, b"\x00")
        self._count = 0
        self._state = "ready"

    @contextmanager
    def _operation(self):
        before, self._state = self._state, "failed"
        _check(before == "ready")
        self._state = "busy"
        try:
            yield
        except ssl.SSLError:
            raise ValueError("study TLS exchange stopped") from None
        _check(self._state == "busy")
        self._state = "ready"

    def _input(self, raw):
        _check(type(raw) is bytes and 0 < len(raw) <= MAX_FLIGHT)
        self._frame(raw)
        _check(self._incoming.write(raw) == len(raw))

    def _consumed(self):
        _check(not self._incoming.pending and not self._tls.pending())

    def _output(self):
        _check(0 < self._outgoing.pending <= MAX_FLIGHT)
        raw = self._outgoing.read()
        self._frame(raw)
        return raw

    def _send(self, kind, body):
        header = _HEADER.pack(kind, self._id, self._count, len(body))
        _check(self._tls.write(header + body) == len(header) + len(body))

    def _read(self, size):
        # One frame spans many TLS records. WantRead here is truncation.
        data = bytearray(size)
        remaining = memoryview(data)
        while remaining:
            count = self._tls.read(len(remaining), remaining)
            _check(count)
            remaining = remaining[count:]
        return bytes(data)

    def _receive(self, expected):
        kind, run, index, size = _HEADER.unpack(self._read(_HEADER.size))
        _check(run == self._id and index == self._count)
        if kind == b"MU1Z":
            _check(expected == b"MU1Q" and self._count > 0 and size == 0)
            self._finish()
            return None
        _check(kind == expected and 0 < size <= MAX_FRAME)
        body = self._read(size)
        self._consumed()
        return body

    def _finish(self):
        # Only close_notify may follow the last frame. MemoryBIO never signals EOF.
        try:
            _check(self._tls.read(1) == b"")
        except ssl.SSLZeroReturnError:
            # OpenSSL can report the same clean shutdown as an exception
            # when we have already sent our own close_notify.
            pass
        self._tls.unwrap()
        self._consumed()


class Client(_Channel):
    """post takes one complete TLS flight and returns exactly one complete flight."""

    def __init__(self, cert, key, other_pem, run, post):
        super().__init__(cert, key, other_pem, run, server=False)
        self._post = post

    def _turn(self):
        self._input(self._post(self._output()))

    def exchange(self, body: bytes) -> bytes:
        """Send one checked record. Only the first call also exchanges hellos."""
        with self._operation():
            _payload(body)
            if not self._count:
                self._start()
                self._turn()
                self._authenticate()
                self._consumed()
            self._send(b"MU1Q", body)
            self._turn()
            reply = self._receive(b"MU1R")
            self._count += 1
            return reply

    def close(self) -> dict:
        """Require a completed round and both close alerts before giving a receipt."""
        with self._operation():
            _check(self._count > 0)
            self._send(b"MU1Z", b"")
            try:
                self._tls.unwrap()
            except ssl.SSLWantReadError:
                self._turn()
            else:
                raise ValueError("premature study TLS close")
            self._finish()
            _check(not self._outgoing.pending)
        self._state = "closed"
        return self._proof(exchanges=self._count)


class Server(_Channel):
    """handle validates and processes a single record, returning a checked reply."""

    def __init__(self, cert, key, other_pem, run, handle):
        super().__init__(cert, key, other_pem, run, server=True)
        self._handle = handle
        self._started = False

    def step(self, raw: bytes) -> bytes:
        """Deliver the returned flight even when done becomes true."""
        with self._operation():
            self._input(raw)
            if not self._started:
                # Our initial ClientHello occupies one TLSPlaintext record.
                # do_handshake can consume a partial next header into SSL's
                # private buffer before requesting the next flight.
                _check(len(raw) == 5 + int.from_bytes(raw[3:5], "big"))
                self._start()
                self._consumed()
                self._started = True
                return self._output()
            if not self._count:
                self._authenticate()
            request = self._receive(b"MU1Q")
            if request is not None:
                reply = self._handle(request)
                _payload(reply)
                self._send(b"MU1R", reply)
                self._count += 1
                return self._output()
            final = self._output()
        self._state = "closed"
        return final

    @property
    def done(self) -> bool:
        return self._state == "closed"

    def receipt(self) -> dict:
        """Compare against the client's receipt to confirm both peers finished."""
        _check(self.done)
        return self._proof(exchanges=self._count)
