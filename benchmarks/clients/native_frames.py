"""Restricted envelopes for one diagnostic μ client, between the meter and the offline guest."""
import base64
import hashlib
import re

if __package__:
    from . import native_channel as native
else:
    import native_channel as native

# One open, then no more than 70 model exchanges and eight actions each.
MAX_RECORDS = 1 + 70 * 9


def check(ok):
    if not ok:
        raise ValueError('unexpected diagnostic envelope')


def key(sequence):
    check(type(sequence) is int and 1 <= sequence <= MAX_RECORDS)
    return b'native-%d' % sequence


def question(sequence, raw):
    """Return the exchange class. The native pipe parser at either end validates the fields."""
    check(type(raw) is bytes and 0 < len(raw) <= native.MAX_REQUEST)
    header, payload = raw.split(b'\n', 1)
    check(len(header) < 160 and re.fullmatch(rb'[1-9][0-9]* (open|model|approve)( [1-9][0-9]*)+', header))
    number, kind, *sizes = header.split()
    check(number == str(sequence).encode() and (kind == b'open') == (sequence == 1))
    if kind == b'approve':
        check(len(sizes) == 5 and int(sizes[-1])+int(sizes[-2]) == len(payload) <= 65536)
        if payload[:int(sizes[-2])] == b'bash':
            return b'execute'
    else:
        check(len(sizes) == (3 if kind == b'open' else 1)
              and int(sizes[-1]) == len(payload) <= (16384 if kind == b'open' else 262144))
    return kind


def answer(sequence, kind, payload):
    """A Git decision is carried outside the native bool. No executable text travels with a vote."""
    check(type(payload) is bytes and 0 < len(payload) <= native.MAX_RESPONSE+8)
    mode, raw = payload.split(b' ', 1)
    prefix = str(sequence).encode()+b' '
    if kind == b'model':
        head, body = raw.split(b'\n', 1)
        check(mode == kind and head == prefix+b'model %d' % len(body) and 0 < len(body) <= 1048576
              and b'\0' not in body)
    elif mode == b'deny':
        check(kind in (b'open', b'execute', b'approve') and raw == prefix+b'no\n')
    else:
        check(kind in (b'open', b'execute', b'approve') and raw == prefix+b'yes\n'
              and (mode == kind or (kind == b'execute' and mode == b'git')))
    return mode, raw


class Console:
    """Guest peer. Use only on the supervisor's exclusive console and one fresh Submission."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.count = 0
        self.mode = None

    def turn(self, raw):
        import guest
        n, self.count = self.count+1, -1
        tag = key(n)
        kind = question(n, raw)
        # The console is line oriented. Both the native header and body may contain LF.
        payload, digest = guest.relay(tag, base64.b64encode(raw), self.reader, self.writer, streamed=True)
        check(hashlib.sha256(payload).hexdigest() == digest)
        self.mode, reply = answer(n, kind, payload)
        self.count = n
        return reply


class Desktop:
    """Adapt a verified TLS exchange to native.supervise. Unconfirmed EOF never closes the pipe.

    request(message) returns one checked peer record, after any idle polls.
    authorize receives the original native proposal and must choose an
    explicit mode. No confusion between permission to execute and deliver.
    """
    def __init__(self, request, authorize, *, capture=None):
        self.request = request
        self.review = authorize
        self.capture = capture
        self.kind = self.mode = None
        self.count = 0
        self.ended = False

    def authorize(self, *fields):
        check(not self.ended and self.mode is None and self.kind in (b'open', b'execute', b'approve')
              and fields[0] == self.count)
        self.mode = self.review(*fields)
        check(type(self.mode) is bytes and (self.mode in (self.kind, b'deny')
              or (self.mode == b'git' and self.kind == b'execute')))
        return self.mode != b'deny'

    def turn(self, reply):
        check(not self.ended and self.count >= 0)
        n, self.count = self.count, -1
        if n == 0:
            check(reply == b'')
            outgoing = b'start'
        else:
            check(type(self.mode) is bytes)
            body = self.mode+b' '+reply
            answer(n, self.kind, body)
            if self.capture is not None:
                self.capture.response(reply)
            outgoing = key(n)+b' '+body
        message = self.request(outgoing)
        if message == b'closed':
            check(n > 0)
            self.ended, self.count = True, n
            return None
        tag, raw = message.split(b' ', 1)
        check(tag == key(n+1))
        self.kind = question(n+1, raw)
        if self.capture is not None:
            self.capture.request(raw)
        self.mode = b'model' if self.kind == b'model' else None
        self.count = n+1
        return raw
