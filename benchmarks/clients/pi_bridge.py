"""Receive one complete callback per Pi operation, never a project-supplied command."""
import json
import time

if __package__:
    from . import cli_frames
else:
    import cli_frames

COUNT = cli_frames.COUNT
CAPACITY = cli_frames.guest.STREAM_BYTES


class Bridge:
    """Own one authenticated socketpair endpoint and one Pi session.

    Only the intended Pi process inherits the other endpoint. Call once per
    readable event. Any exception, including a lost acknowledgement, is
    terminal. The supervisor owns teardown and all execution deadlines.
    """
    def __init__(self, peer, session, deadline_ns):
        self.peer, self.session, self.deadline = peer, session, deadline_ns
        self.installed = False
        self.ready = True

    def _limit(self):
        left = self.deadline - time.monotonic_ns()
        if left <= 0:
            raise TimeoutError('Pi callback deadline')
        self.peer.settimeout(left/1e9)

    def _read(self, size):
        data = bytearray()
        while len(data) < size:
            self._limit()
            part = self.peer.recv(size-len(data))
            if not part:
                raise EOFError('incomplete Pi callback')
            data.extend(part)
        return bytes(data)

    def handle(self):
        if not self.ready:
            raise ValueError('Pi bridge stopped')
        self.ready = False
        size, = COUNT.unpack(self._read(COUNT.size))
        if not 0 < size <= CAPACITY:
            raise ValueError('Pi callback size')
        body = self._read(size)
        self._limit()
        if not self.installed:
            if body != b'{"type":"installed"}':
                raise ValueError('Pi extension unavailable')
            reply = dict(ok=True)
        else:
            reply = self.session.handle(body)
        raw = json.dumps(reply, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        if not 0 < len(raw) <= CAPACITY:
            raise ValueError('Pi return size')
        self._limit()
        self.peer.sendall(COUNT.pack(len(raw))+raw)
        self.ready = self.installed = True

    def post(self, body):
        self._limit()
        if not self.installed or not self.ready:
            self.ready = False
            raise ValueError('Pi endpoint unavailable')
        self.ready = False
        reply = self.session.post(body)
        self.ready = True
        return reply
