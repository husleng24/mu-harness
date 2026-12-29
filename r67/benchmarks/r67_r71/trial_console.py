"""Single-use serial adapter between a disconnected trial guest and its trusted runner."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import select
import struct
import termios
import time
import tty

SOURCES = (
    'benchmarks/clients/attempt_capture.py', 'benchmarks/clients/attempt_wire.py',
    'benchmarks/clients/native_channel.py', 'benchmarks/clients/native_result.py',
    'benchmarks/diagnosis/diagnose.py', 'benchmarks/goal/journal.py', 'benchmarks/goal/native_feedback.py',
    'benchmarks/live/deep_swe.py', 'benchmarks/live/preflight.py', 'benchmarks/live/runner.py',
    'benchmarks/verify_goal.py', 'benchmarks/r68/store.py', 'benchmarks/r68/trace.py',
    'benchmarks/r67_r71/cases.py', 'benchmarks/r67_r71/cases_assets.py', 'benchmarks/r67_r71/calibration_guest.py',
    'benchmarks/r67_r71/model_post.c', 'benchmarks/r67_r71/model_wire.py', 'benchmarks/r67_r71/guest_controls.py',
    'benchmarks/r67_r71/trial_console.py', 'benchmarks/r67_r71/trial_guest.py',
)
JOB = b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/r67_r71/trial_guest.py\n'
FRAME = struct.Struct('!4sIcI32s')
LIMIT = 1024*1024
RECEIPT = 16*LIMIT
# One admission, up to 70 model exchanges and 8 votes each, one export and one private receipt.
COUNT = 1 + 70*9 + 2


def _require(ok):
    if not ok:
        raise ValueError('incomplete guest exchange')


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def _bound(kind):
    return RECEIPT if kind == b'r' else LIMIT


class _Stream:
    def __init__(self, reader, writer, deadline):
        self.reader, self.writer, self.deadline = reader, writer, deadline

    def _ready(self, read):
        left = self.deadline-time.monotonic()
        if left <= 0 or not any(select.select([self.reader] if read else [], [] if read else [self.writer], [], left)):
            raise TimeoutError('trial console deadline')

    def _read(self, size):
        raw = bytearray()
        while len(raw) < size:
            self._ready(True)
            chunk = os.read(self.reader, min(size-len(raw), 65536))
            _require(chunk)
            raw.extend(chunk)
        return bytes(raw)

    def receive(self, seq, kinds):
        tag, received, kind, size, pin = FRAME.unpack(self._read(FRAME.size))
        _require(tag == b'mut1' and seq == received and kind in kinds and 0 < size <= _bound(kind))
        data = self._read(size)
        _require(sha256(data).digest() == pin)
        return kind, data

    def send(self, seq, kind, data):
        _require(type(data) is bytes and 0 < len(data) <= _bound(kind))
        for raw in (FRAME.pack(b'mut1', seq, kind, len(data), sha256(data).digest()), data):
            view = memoryview(raw)
            while view:
                self._ready(False)
                written = os.write(self.writer, view[:4096])
                _require(written > 0)
                view = view[written:]


class _Guest:
    def __init__(self, stream):
        self.stream, self.seq, self.models = stream, 1, 0

    def _call(self, kind, raw):
        seq, self.seq = self.seq, 0
        _require(1 <= seq <= COUNT and (seq == 1) == (kind == b'a'))
        self.stream.send(seq, kind, raw)
        _, reply = self.stream.receive(seq, kind.upper())
        if kind != b'm':
            _require(reply in ((b'yes', b'no') if kind in (b'v', b'e') else (b'yes',)))
        self.seq = seq+1 if kind != b'r' else 0
        return reply

    def admit(self, launch):
        return self._call(b'a', launch) == b'yes'

    def exchange(self, seq, body):
        _require(type(seq) is int and seq == self.models+1 <= 70)
        self.models = seq
        return 200, self._call(b'm', body)

    def authorize(self, item, digest):
        return self._call(b'v', _canonical(dict(item=item, digest=digest))) == b'yes'

    def export(self, diff):
        return self._call(b'e', diff) == b'yes'

    def finish(self, receipt):
        self._call(b'r', receipt)


@contextmanager
def open_peer(deadline):
    """Only the trusted supervisor can open the second serial port, never a client or a lease."""
    import supervisor
    supervisor.require_guest()
    fd = os.open('/dev/ttyS1', os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o600)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        attrs[4] = attrs[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        yield _Guest(_Stream(fd, fd, deadline))
    finally:
        os.close(fd)


def _answer(value):
    _require(type(value) is bool)
    return b'yes' if value else b'no'


def serve(reader, writer, session, deadline):
    """Use dedicated, unbuffered QEMU pipes. The caller must still verify guest cleanup and poweroff."""
    wire = _Stream(reader.fileno(), writer.fileno(), deadline)
    os.set_blocking(wire.reader, False)
    os.set_blocking(wire.writer, False)
    models = 0
    allowed = b'a'
    for seq in range(1, COUNT+1):
        kind, data = wire.receive(seq, allowed)
        if kind == b'a':
            _require(session.admit(data) is True)
            allowed = b'm'
            reply = b'yes'
        elif kind == b'm':
            models += 1
            _require(models <= 70)
            status, reply = session.exchange(models, data)
            _require(type(status) is int and status == 200)
            allowed = b'mver'
        elif kind == b'v':
            vote = json.loads(data)
            _require(type(vote) is dict and set(vote) == {'item', 'digest'} and _canonical(vote) == data)
            reply = _answer(session.authorize(vote['item'], vote['digest']))
        elif kind == b'e':
            reply = _answer(session.export(data))
            allowed = b'r'
        else:
            wire.send(seq, b'R', b'yes')
            return data
        wire.send(seq, kind.upper(), reply)
    raise ValueError('too many guest messages')
