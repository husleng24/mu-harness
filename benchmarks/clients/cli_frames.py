"""Pi and Codex on the existing study link. Each callback runs once per complete message."""
import base64
import hashlib
import json
import re
import struct

if __package__:
    from . import guest
else:
    import guest

# The guest console uses base64. The desktop sends raw bytes in a 1.5 MiB TLS frame.
PART = guest.BODY_BYTES // 2
REPLY = guest.BODY_BYTES
COUNT = struct.Struct('!I')
_HEADER = struct.Struct('!II')
# One opening, 70 bodies with an observation map, up to eight callbacks per body.
MAX_RECORDS = 1 + 70 * (5 + 3 + 8*2)
_MODES = (b'read', b'write', b'execute', b'git', b'deny')


def _check(ok):
    if not ok:
        raise ValueError('invalid CLI exchange')


def key(sequence):
    _check(type(sequence) is int and 1 <= sequence <= MAX_RECORDS)
    return b'cli-%d' % sequence


def _piece(body, offset, capacity):
    return _HEADER.pack(len(body), offset) + body[offset:offset+capacity]


def _part(raw, capacity, limit):
    _check(len(raw) > _HEADER.size)
    total, offset = _HEADER.unpack_from(raw)
    data = raw[_HEADER.size:]
    _check(offset < total <= limit and offset % capacity == 0 and len(data) == min(capacity, total-offset))
    return total, offset, data


def question(sequence, raw):
    """Validate one physical record. Only the desktop reassembles and submits requests."""
    key(sequence)
    _check(type(raw) is bytes and raw)
    kind, payload = raw[:1], raw[1:]
    if sequence == 1:
        _check(kind == b'O' and len(payload) == 32)
    elif kind == b'Q':
        _check(len(payload) == COUNT.size and COUNT.unpack(payload)[0] in (REPLY, 2*REPLY, 3*REPLY))
    else:
        _check(kind in (b'M', b'V'))
        total, offset, data = _part(payload, PART, 2*guest.BODY_BYTES+1 if kind == b'M' else guest.BODY_BYTES)
        if offset+len(data) < total:
            return b'partial'
    return kind


def answer(sequence, kind, payload):
    key(sequence)
    _check(type(payload) is bytes)
    if kind in (b'M', b'Q'):
        total, offset, data = _part(payload, REPLY, guest.STREAM_BYTES)
        _check((offset == 0) == (kind == b'M'))
        return total, offset, data
    _check((kind == b'partial' and payload == b'next') or (kind == b'O' and payload == b'open')
           or (kind == b'V' and payload in _MODES))
    return payload


class Console:
    """Use serially from the trusted guest supervisor. A failed exchange is terminal."""
    def __init__(self, reader, writer):
        self.reader, self.writer, self.count = reader, writer, 0

    def _send(self, raw):
        n, self.count = self.count+1, -1
        kind = question(n, raw)
        payload, digest = guest.relay(key(n), base64.b64encode(raw), self.reader, self.writer, streamed=True)
        _check(hashlib.sha256(payload).hexdigest() == digest)
        result = answer(n, kind, payload)
        self.count = n
        return result

    def _require(self, ok):
        if not ok:
            self.count = -1
            raise ValueError('invalid guest request')

    def open(self, task):
        self._send(b'O'+hashlib.sha256(task).digest())

    def _submit(self, kind, raw):
        for offset in range(0, len(raw), PART):
            result = self._send(kind+_piece(raw, offset, PART))
        return result

    def post(self, body, observations):
        evidence = json.dumps(observations, ensure_ascii=False, separators=(',', ':')).encode()
        self._require(type(body) is bytes and 0 < len(body) <= guest.BODY_BYTES and len(evidence) <= guest.BODY_BYTES)
        size, _, first = self._submit(b'M', evidence+b'\n'+body)
        wire = bytearray(first)
        while len(wire) < size:
            total, offset, data = self._send(b'Q'+COUNT.pack(len(wire)))
            if total != size or offset != len(wire):
                self.count = -1
                raise ValueError('different CLI reply segment')
            wire.extend(data)
        return bytes(wire)

    def vote(self, event):
        self._require(type(event) is bytes and 0 < len(event) <= guest.BODY_BYTES)
        return self._submit(b'V', event)


def _unique(pairs):
    result = dict(pairs)
    _check(len(pairs) == len(result))
    return result


def desktop(request, task, post, vote):
    """Run inside Attempt.serve_cli after opening approval. No retries, no execution."""
    sequence = models = approved = refused = actions = 0

    def exchange(outgoing):
        nonlocal sequence
        message = request(outgoing)
        if message == b'closed':
            return None
        sequence += 1
        tag, raw = message.split(b' ', 1)
        _check(tag == key(sequence))
        question(sequence, raw)
        return raw

    def reply(data):
        return exchange(key(sequence)+b' '+data)

    _check(exchange(b'start') == b'O'+hashlib.sha256(task).digest())
    raw = reply(b'open')
    while raw is not None:
        kind = raw[:1]
        _check(kind in (b'M', b'V'))
        data = bytearray()
        size = None
        while True:
            _check(raw is not None and raw[:1] == kind)
            total, offset, piece = _part(raw[1:], PART, 2*guest.BODY_BYTES+1)
            _check((size is None or total == size) and offset == len(data))
            size = total
            data.extend(piece)
            if len(data) == size:
                break
            raw = reply(b'next')
        if kind == b'V':
            _check(models > 0 and actions < 8)
            mode = vote(bytes(data))
            _check(mode is None or type(mode) is str)
            decision = b'deny' if mode is None else mode.encode()
            _check(decision in _MODES)
            actions += 1
            approved += int(decision != b'deny')
            refused += int(decision == b'deny')
            raw = reply(decision)
            continue

        evidence, body = bytes(data).split(b'\n', 1)
        _check(models < 70 and 0 < len(body) <= guest.BODY_BYTES and len(evidence) <= guest.BODY_BYTES)
        observed = json.loads(evidence.decode(), object_pairs_hook=_unique)
        _check(type(observed) is dict and len(observed) <= 8
               and all(k and type(h) is str and re.fullmatch('[0-9a-f]{64}', h) for k, h in observed.items()))
        wire = post(body, observed)
        _check(type(wire) is bytes and 0 < len(wire) <= guest.STREAM_BYTES)
        models, actions = models+1, 0
        for start in range(0, len(wire), REPLY):
            if start:
                _check(raw == b'Q'+COUNT.pack(start))
            raw = reply(_piece(wire, start, REPLY))
    _check(models > 0)
    return models, approved, refused
