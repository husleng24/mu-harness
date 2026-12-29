"""Local human review of one native Submission. No execution, isolation or model disclosure."""
import json
import re
import secrets
import time

from .journal import v

# One model request and at most eight actions per native batch.
_REQUESTS = 70 * (1 + 8)


def _check(ok):
    if not ok:
        raise ValueError('native review stopped')


class NativeReview:
    """Pass this single-use callback as Attempt.serve_submission(authorize=...).

    Bind the trusted run ID, registered position, original task bytes and
    absolute UTC deadline in milliseconds. The caller owns the channel and
    must close this callback on cancellation or teardown.

    reviewer(display, ticket, deadline_ms) is a trusted local interaction.
    Show the entire ASCII JSON display verbatim as data, never as terminal
    markup or instructions. Collect a fresh human choice on a separate input.
    Only after that choice return b'yes '+ticket+b'\\n' or b'no '+ticket+b'\\n'.
    The ticket is the ASCII SHA-256 of this exact display, including a fresh
    nonce. Bound the reply to 69 bytes and interrupt blocked I/O at the
    deadline or on cancellation. Do not log the display or send it to a model.

    False means an explicit refusal. Any malformed or lost interaction stops
    the callback permanently. Approval covers one proposal. A Git commit
    needs its own proposal and vote. The reviewer must decline bundled effects
    requiring separate permission. Only the execution environment can enforce
    which effects actually occur inside a command.
    """

    def __init__(self, run, position, task, reviewer, *, deadline_ms):
        _check(type(run) is str and re.fullmatch('[1-9][0-9]{0,18}', run))
        _check(type(position) is str and position in v.ORDER and not position.endswith(('/Pi', '/Codex')))
        _check(type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task and callable(reviewer))
        _check(type(deadline_ms) is int and 0 < deadline_ms < 2**63)
        self._run, self._position, self._task = run, position, task
        self._reviewer, self._deadline = reviewer, deadline_ms
        start = time.monotonic_ns()
        self._wall = time.time_ns()
        self._end = start + deadline_ms*1_000_000 - self._wall
        self._last = (0, 0, 0)
        self._closed = self._waiting = False
        self._check_time()

    def _check_time(self):
        now = time.time_ns()
        _check(not self._closed and self._wall <= now < self._deadline*1_000_000 and time.monotonic_ns() < self._end)
        self._wall = now

    def close(self):
        """Revoke outstanding and future decisions. The transport owns interruption."""
        self._closed = True

    def _display(self, seq, request, model, action, name, arguments):
        _check(all(type(n) is int for n in (seq, request, model, action)))
        _check(type(name) is bytes and type(arguments) is bytes and name and arguments)
        previous, last, origin = self._last
        if not previous:
            _check((seq, request, model, action, name, arguments) == (1, 0, 0, 0, b'open', self._task))
            scope = ('Open this task for the initial workspace read and submission to the model, '
                     'subject to separate disclosure review. No tool action is authorized.')
        else:
            # A Host guard can reject proposals without consulting us. Only
            # the Submission wire and Attempt see all intervening requests.
            _check(previous < seq <= 1+_REQUESTS and last < request <= _REQUESTS and 1 <= action <= 8
                   and model > 0 and request == model+action and name != b'open'
                   and len(name)+len(arguments) <= 65536)
            _check(model == origin if seq == previous+1 else model > last)
            scope = 'Only this action. A Git commit requires a separate proposal and vote.'
        # Keep arguments as the original UTF-8 string, including whitespace
        # and escapes. Parsing shell text or reformatting nested JSON would
        # change the object the reviewer sees.
        card = dict(run=self._run, position=self._position, seq=seq, request=request, model=model,
                    action=action, deadline_ms=self._deadline, scope=scope,
                    task=self._task.decode(), name=name.decode(), arguments=arguments.decode(),
                    nonce=secrets.token_hex(16))
        return json.dumps(card, ensure_ascii=True, indent=2).encode('ascii')

    def __call__(self, seq, request, model, action, name, arguments):
        try:
            _check(not self._closed and not self._waiting)
            self._waiting = True
            display = self._display(seq, request, model, action, name, arguments)
            ticket = v.sha(display).encode('ascii')
            self._check_time()
            reply = self._reviewer(display, ticket, self._deadline)
            self._check_time()
            _check(type(reply) is bytes and reply in (b'yes '+ticket+b'\n', b'no '+ticket+b'\n'))
        except Exception:
            self.close()
            raise ValueError('native review stopped') from None
        allowed = reply.startswith(b'yes ')
        self._last = (seq, request, model)
        if seq == 1 and not allowed:
            self.close()
        self._waiting = False
        return allowed
