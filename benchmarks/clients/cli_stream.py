"""Length-prefixed local messages between fixed peers inside one disposable client guest."""
import time

if __package__:
    from . import cli_frames
else:
    import cli_frames

COUNT = cli_frames.COUNT
CAPACITY = cli_frames.guest.STREAM_BYTES


class Stream:
    """A blocking endpoint for one supervisor-owned socketpair, never a network connection.

    The caller owns the socket, order and lifetime. Any exception is terminal.
    Partial reads consume only the remainder of the same frame.
    """
    def __init__(self, peer, deadline_ns):
        self.peer, self.deadline = peer, deadline_ns

    def remaining(self):
        left = self.deadline - time.monotonic_ns()
        if left <= 0:
            raise TimeoutError('guest callback deadline')
        return left/1e9

    def _read(self, size):
        data = bytearray()
        while len(data) < size:
            self.peer.settimeout(self.remaining())
            part = self.peer.recv(size-len(data))
            if not part:
                raise EOFError('incomplete guest callback')
            data.extend(part)
        return bytes(data)

    def receive(self, limit=CAPACITY):
        size, = COUNT.unpack(self._read(COUNT.size))
        if not 0 < size <= limit <= CAPACITY:
            raise ValueError('guest callback size')
        data = self._read(size)
        self.remaining()
        return data

    def send(self, raw):
        if type(raw) is not bytes or not 0 < len(raw) <= CAPACITY:
            raise ValueError('guest callback result')
        self.peer.settimeout(self.remaining())
        self.peer.sendall(COUNT.pack(len(raw))+raw)
