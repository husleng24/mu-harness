"""Fixed four-case synthetic delivery control. No provider or project access."""
import json

import delivery_fixture as fixture
import edit_job as edit
import guest


def _check(ok):
    if not ok:
        raise ValueError('invalid linked delivery')


def _key(name, allow, seq):
    return f'{edit.label(name, allow)}-{seq}'.encode()


def _body(token, data):
    return guest.compact(dict(token=token, data=data)).encode()


def _reply(control, allow, seq, data):
    if seq % 2 == 0:
        _check(type(data) is str)
        return control.exchange(data.encode())
    _check(type(data) is list and len(data) == 6 and data[0] == seq)
    # Fixture.authorize also returns False for an invalid proposal. A
    # deliberate refusal must match the actual commit down to its last byte.
    if seq == 7:
        args = guest.compact(dict(command=fixture.COMMAND, cwd='.'))
        _check(guest.compact(data) == guest.compact([7, 6, 5, 1, 'bash', args]))
    vote = control.authorize(*data[:4], data[4].encode(), data[5].encode())
    _check(vote is (allow if seq == 7 else True))
    return b'true' if vote else b'false'


class LinkedFixture:
    """Guest driver. No frame leaves before local validation or passes without agreement."""

    def __init__(self, name, allow, token, reader, writer):
        _check((name, allow) in edit.CASES)
        self._control = fixture.Fixture(token, allow)
        self._name, self._allow, self._token = name, allow, token
        self._reader, self._writer = reader, writer
        self._seq = 1

    def _forward(self, payload):
        seq, self._seq = self._seq, 0
        _check(1 <= seq <= 8)
        if seq % 2 == 0:
            _check(type(payload) is bytes and 0 < len(payload) <= 262144)
            data = payload.decode()
        else:
            _check(type(payload) is tuple and len(payload) == 6)
            data = [*payload[:4], payload[4].decode(), payload[5].decode()]
        expected = _reply(self._control, self._allow, seq, data)
        wire, _ = guest.relay(_key(self._name, self._allow, seq), _body(self._token, data),
                              self._reader, self._writer, streamed=False)
        _check(wire == expected)
        self._seq = seq+1
        return wire

    def authorize(self, seq, request, model, action, name, args):
        return self._forward((seq, request, model, action, name, args)) == b'true'

    def exchange(self, body):
        return self._forward(body)

    def finish(self):
        seq, self._seq = self._seq, 0
        _check(seq == 9)
        return self._control.finish()


class DeliveryPeer:
    """Independent in-memory peer. A bad, extra or missing frame ends the run permanently."""

    def __init__(self):
        self._count = 0
        self._tokens = set()
        self._results = []

    def exchange(self, key: bytes, body: bytes) -> bytes:
        count, self._count = self._count, -1
        try:
            _check(0 <= count < 8*len(edit.CASES) and type(key) is bytes and
                   type(body) is bytes and 0 < len(body) <= guest.BODY_BYTES)
            case, offset = divmod(count, 8)
            name, allow = edit.CASES[case]
            seq = offset+1
            _check(key == _key(name, allow, seq))
            packet = json.loads(body.decode('ascii'))
            token, data = packet['token'], packet['data']
            # Canonical bytes reject duplicate keys, surplus fields and trailing data.
            _check(body == _body(token, data))
            if seq == 1:
                _check(token not in self._tokens)
                self._control = fixture.Fixture(token, allow)
                self._token = token
                self._tokens.add(token)
            _check(token == self._token)
            wire = _reply(self._control, allow, seq, data)
            if seq == 8:
                self._results.append(self._control.finish())
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError, IndexError):
            raise ValueError('invalid linked delivery') from None
        self._count = count+1
        return wire

    def finish(self) -> list:
        count, self._count = self._count, -1
        _check(count == 8*len(edit.CASES))
        from runner_delivery import facts
        return [facts(edit.label(name, allow), row, allow)
                for (name, allow), row in zip(edit.CASES, self._results, strict=True)]
