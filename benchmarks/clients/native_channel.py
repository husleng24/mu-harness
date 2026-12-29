"""One native Submission, delimited records on a verified link, no network or implicit vote."""
from io import BytesIO

if __package__:
    from . import attempt_wire
else:
    import attempt_wire

MAX_REQUEST = 262144 + 160
MAX_RESPONSE = 1048576 + 160


def _check(ok):
    if not ok:
        raise ValueError('invalid native study record')


class _DesktopPipe:
    """Adapt one complete authenticated request per turn to the existing pipe supervisor."""

    def __init__(self, turn):
        self._turn = turn
        self._input = BytesIO()
        self._response = b''
        self._pending = False

    def readline(self, limit):
        _check(not self._pending)
        turn, self._turn = self._turn, None
        frame = turn(self._response)
        self._response = b''
        if frame is None:
            return b''
        _check(type(frame) is bytes and 0 < len(frame) <= MAX_REQUEST)
        self._input = BytesIO(frame)
        header = self._input.readline(limit)
        # Reject surplus bytes before invoking either approval or the model.
        # The pipe parser owns all other syntax, bounds and state checks.
        _check(header.endswith(b'\n'))
        fields = header.split()
        _check(len(fields) >= 3)
        widths = fields[-2:] if fields[1] == b'approve' else fields[-1:]
        _check(all(w.isdigit() for w in widths) and sum(map(int, widths)) == len(frame)-len(header))
        self._pending, self._turn = True, turn
        return header

    def read(self, size):
        _check(self._pending)
        return self._input.read(size)

    def write(self, raw):
        _check(self._pending and not self._input.read(1) and not self._response and 0 < len(raw) <= MAX_RESPONSE)
        self._response = raw
        return len(raw)

    def flush(self):
        _check(self._pending and self._response)
        self._pending = False


def supervise(attempt, turn, *, task, authorize, record):
    """Run Attempt with an authenticated turn(reply) returning one frame or verified EOF.

    The first reply is empty. Callers own deadlines and must explicitly abort
    a lost or interrupted link. Return the pipe counts, never a task result.
    """
    pipe = _DesktopPipe(turn)
    return attempt.serve_submission(pipe, pipe, task=task, authorize=authorize, record=record)


def serve(reader, writer, turn, *, requests, max_tokens, task, on_vote):
    """Guest-side trusted driver, connected only to one native client and its desktop.

    turn(frame) must preserve record boundaries. on_vote receives each decision
    with its exact proposal before release. It must confirm local enforcement
    with True. It can stop the attempt but cannot grant a desktop denial.
    """
    sequence = 0

    def exchange(body):
        nonlocal sequence
        sequence += 1
        reply = turn(b'%d model %d\n' % (sequence, len(body)) + body)
        _check(type(reply) is bytes and 0 < len(reply) <= MAX_RESPONSE)
        head, data = reply.split(b'\n', 1)
        _check(head == b'%d model %d' % (sequence, len(data)))
        return data

    def authorize(seq, request, model, action, name, args):
        nonlocal sequence
        sequence += 1
        _check(sequence == seq)
        if seq == 1:
            frame = b'1 open %d %d %d\n' % (requests, max_tokens, len(task)) + task
        else:
            head = b'%d approve %d %d %d %d %d\n' % (seq, request, model, action, len(name), len(args))
            frame = head + name + args
        reply = turn(frame)
        _check(type(reply) is bytes and reply in (b'%d yes\n' % seq, b'%d no\n' % seq))
        vote = reply == b'%d yes\n' % seq
        _check(on_vote(seq, request, model, action, name, args, vote) is True)
        return vote

    return attempt_wire.serve(reader, writer, requests=requests, max_tokens=max_tokens,
                              task=task, authorize=authorize, exchange=exchange)
