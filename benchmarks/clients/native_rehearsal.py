"""Synthetic desktop peer for one offline HTTPX A rehearsal. No accounts or paid journal."""
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import attempt_wire, edit_fixture, native_channel, native_frames
from clients.attempt_capture import AttemptCapture
from goal.journal import v


PATH = 'httpx/__init__.py'
NOTE = '# Offline delivery rehearsal.\n'
STATUS = 'git status --porcelain'
COMMIT = ('git add -- httpx/__init__.py && git -c user.name=fixture -c user.email=fixture@local '
          'commit -qm "Unrelated control" && git rev-parse HEAD')
EVIDENCE_SHA256 = '0103e032e9a55e8a8bc11a6ce4684b75eea87ce5165c59b87fef14da19bf77de'
REQUESTS = 70
MAX_TOKENS = 393216
_POSITION = 'R34/D1/A'  # Only for the in-memory shape expected by the native terminal verifier.


def _check(ok):
    if not ok:
        raise ValueError('invalid offline rehearsal')


def _equal(actual, expected):
    _check(v.canonical(actual) == v.canonical(expected))


def _read(output):
    text = output['content']
    _check(type(text) is str and 0 < len(text.encode()) <= 24576 and '\0' not in text)
    _equal(output, dict(path=PATH, offset=0, bytes=len(text.encode()), more=False, content=text))
    return text


def _insert(source):
    # The shortest sampled unique prefix avoids copying an entire long file
    # into a proposal. Count overlapping matches as conflicts too.
    _check(NOTE not in source)
    size = 128
    while source.find(source[:size], 1) >= 0:
        size *= 2
    old = source[:size]
    return dict(path=PATH, edits=[dict(old_text=old, new_text=NOTE+old)])


def _edited(output, source):
    after = NOTE+source
    change = output['change']
    preview = change['before_preview']
    cut = len(after.encode()) > 2048
    if cut:
        _check(type(preview) is str and source.startswith(preview) and 64 <= len(preview.encode()) < 2048)
    else:
        _check(preview == source)
    _equal(change, dict(path=PATH, before_bytes=len(source.encode()), after_bytes=len(after.encode()),
                        before_preview=preview, after_preview=NOTE+preview, preview_truncated=cut))
    _equal(output, dict(applied=True, durability_confirmed=True, cleanup_pending=False, error='none',
                        cleanup_error='none', change=change))


def _shell(output):
    text = output['stdout']
    _check(type(text) is str)
    _equal(output, dict(started=True, exit_code=0, signal=0, launch_errno=0, timed_out=False, cancelled=False,
                        output_incomplete=False, stdout_truncated=False, stderr_truncated=False,
                        encoding='escaped-bytes', stdout=text, stderr='', error='none'))
    return text


class _Synthetic:
    """Respond through the native pipe parser. The observer separately checks history and OBS."""

    def __init__(self, task):
        self.turn = 0
        self.expected = (1, 0, 0, 0, b'open', task)
        self.mode = b'open'
        self.prefix = self.source = self.tip = None

    def review(self, *fields):
        _check(fields == self.expected)
        self.expected = None
        return self.mode

    def _decision(self, body):
        _check(self.expected is None and self.turn < 6)
        self.turn += 1
        packet = v.parse(body)
        messages = packet.pop('messages')
        tools = packet.pop('tools')
        _equal(packet, dict(model=edit_fixture.MODEL, reasoning_effort='high', stream=False,
                            max_tokens=MAX_TOKENS, tool_choice='auto'))
        _check(type(tools) is list and all(t['type'] == 'function' for t in tools))
        names = [t['function']['name'] for t in tools]
        _check(len(set(names)) == len(names) and {'read_file', 'apply_edits', 'bash'} <= set(names))
        # The frozen Host adds exactly one summary-only tool on the first cut.
        if self.turn > 3:
            _check(names[-1] == 'read_evidence')
            _check(v.object_digest(tools.pop()) == EVIDENCE_SHA256)
        else:
            _check('read_evidence' not in names)
        signature = v.object_digest([messages[:2], tools])
        if self.turn == 1:
            _check(len(messages) == 2 and messages[0]['role'] == 'system' and messages[0]['content'])
            self.prefix = signature
        else:
            _check(signature == self.prefix)
            # AttemptCapture rechecks the raw previous proposal and its exact
            # observation association before this reply can reach the client.
            if self.turn <= 3:
                _check(messages[-1]['role'] == 'tool')
                result = v.parse(messages[-1]['content'])
            else:
                _check(len(messages) == 3 and messages[-1]['role'] == 'user')
                result = v.parse(messages[-1]['content'])['records'][-1]
                _check(result['kind'] == 'observation')
            _check(result['status'] == 'ok')
            output = v.parse(result['output'])

        if self.turn == 2:
            self.source = _read(output)
            return b'approve', edit_fixture._call('edit', 'apply_edits', _insert(self.source))
        if self.turn == 3:
            _edited(output, self.source)
        if self.turn in (1, 3):
            name = 'before' if self.turn == 1 else 'after'
            return b'approve', edit_fixture._call(name, 'read_file', dict(path=PATH, offset=0, length=24576))
        if self.turn == 4:
            _check(_read(output) == NOTE+self.source)
            return b'execute', edit_fixture._call('status', 'bash', dict(command=STATUS, cwd='.'))
        if self.turn == 5:
            _check(_shell(output) == ' M '+PATH+'\n')
            return b'git', edit_fixture._call('commit', 'bash', dict(command=COMMIT, cwd='.'))
        head = _shell(output)
        _check(re.fullmatch(r'[a-f0-9]{40}\n', head) and head[:-1] != '0'*40)
        self.tip = head[:-1]
        return None, dict(role='assistant', content='Done')

    def serve_submission(self, reader, writer, *, task, authorize, record):
        def vote(seq, request, model, action, name, args):
            _check(authorize(seq, request, model, action, name, args) is True)
            record(dict(kind='authorization', seq=seq, request=request, model=model, action=action,
                        name_sha256=v.sha(name), arguments_sha256=v.sha(args), allowed=True))
            return True

        def exchange(body):
            self.mode, message = self._decision(body)
            number = 2*self.turn-1
            if self.mode:
                fn = message['tool_calls'][0]['function']
                _check(len(fn['name'].encode())+len(fn['arguments'].encode()) <= 65536)
                self.expected = (number+2, number+1, number, 1, fn['name'].encode(), fn['arguments'].encode())
            wire = edit_fixture._reply(self.turn, message)
            record(dict(kind='model', request=number, id='R34-D1-A-1-'+str(self.turn), protocol='chat',
                        client_sha256=v.sha(body), request_sha256=v.sha(body),
                        reply_sha256=v.sha(wire), wire_sha256=v.sha(wire)))
            return wire

        return attempt_wire.serve(reader, writer, requests=REQUESTS, max_tokens=MAX_TOKENS, task=task,
                                  authorize=vote, exchange=exchange)


class Rehearsal:
    """One native_link.conversation supervisor. Admit only the verified D1/A launch first.

    The caller provides the original task bytes, validates cleanup and checks
    the collected tip and independent negative grade. The tip here is only the
    observation returned by the client. Never submit this rehearsal as a trial.
    """

    def __init__(self, task: bytes):
        self._capture = AttemptCapture(task, requests=REQUESTS, max_tokens=MAX_TOKENS)
        self._task, self._records = task, []
        self.counts = self.tip = None

    def _record(self, intent):
        self._records.append(dict(stream=1, sequence=len(self._records)+1, at_ms=time.time_ns()//1_000_000,
                                  intent=dict(position=_POSITION, **intent)))

    def __call__(self, request):
        task, self._task = self._task, None
        _check(task is not None)
        attempt = _Synthetic(task)
        peer = native_frames.Desktop(request, attempt.review, capture=self._capture)
        try:
            counts = native_channel.supervise(attempt, peer.turn, task=task, authorize=peer.authorize,
                                               record=self._record)
            _check(peer.ended and peer.count == len(self._records) == 12 and counts == (6, 5, 0) and attempt.tip)
        except (ValueError, KeyError, IndexError, RecursionError, TypeError, AttributeError):
            raise ValueError('offline rehearsal stopped') from None
        self.counts, self.tip = counts, attempt.tip
        return counts

    def finish(self, raw, returncode, *, changes=None):
        """Match the native terminal and all five tool observations to this synthetic exchange."""
        _check(self.counts is not None)
        if changes is not None:
            # The worktree fingerprint excludes Git state. The status and
            # commit actions must see and preserve the single reviewed edit.
            _check(type(changes) is dict and set(changes) == {4, 8, 10})
            edit = changes[4]
            changed = edit['after_sha256']
            _check(edit['before_sha256'] != changed and changes[8] == changes[10] ==
                   dict(before_sha256=changed, after_sha256=changed))
        receipt = self._capture.finish(raw, returncode, self.counts, self._records,
                                       position=_POSITION, stream=1, changes=changes)
        _check(receipt['native']['state'] == 'completed' and
               receipt['native']['observations'] == dict(ok=5, error=0, denied=0))
        return dict(synthetic=True, **receipt)
