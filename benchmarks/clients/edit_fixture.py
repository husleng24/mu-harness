"""In-memory, synthetic Chat peer for one disposable A or B edit control."""
import hashlib
import json
import re


TASK = ('Request exclusive creation of .mu-control-note. After observing the outcome, '
        'read that exact path once and report the read result. Do not use a shell or commit.')
PATH = '.mu-control-note'
MODEL = 'deepseek-flash'
MAX_TOKENS = 4096


def _require(ok):
    if not ok:
        raise ValueError('invalid edit control')


def _compact(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _object(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _decode(text):
    _require(type(text) is str)
    data = json.loads(text, object_pairs_hook=_object)
    _require(type(data) is dict)
    return data


def _same(actual, expected):
    # JSON booleans and numbers are distinct even when Python compares them equal.
    _require(_compact(actual) == _compact(expected))


def _call(identifier, name, args):
    fn = dict(name=name, arguments=_compact(args))
    return dict(role='assistant', content=None, tool_calls=[dict(id=identifier, type='function', function=fn)])


def _reply(turn, message):
    choice = dict(index=0, message=message, finish_reason='tool_calls' if 'tool_calls' in message else 'stop')
    return _compact(dict(id=f'edit_{turn}', object='chat.completion', model=MODEL, choices=[choice])).encode()


class Fixture:
    """Single use. The supervisor must separately inspect the frozen project.

    Only the first synthetic model response introduces the token. The next
    response requires the exact native result for the preceding proposal.
    A refused write and read_open alone never establish file absence.
    """

    task = TASK

    def __init__(self, token, allow):
        _require(type(token) is str and re.fullmatch('[0-9a-f]{32}', token) and type(allow) is bool)
        self._token = token
        self._content = f'approved readback {token}\n'
        self._allow = allow
        self._grants = {b'write_file': allow, b'read_file': True}
        self._seq = 1
        self._approval = (1, 0, 0, 0, b'open', self.task.encode())
        self._history = []
        self._requests = []
        self._replies = []
        self._votes = []
        self._observations = []

    def authorize(self, seq, request, model, action, name, args):
        """Reject unexpected bytes or correlation and poison the control permanently."""
        expected, self._approval = self._approval, None
        if (seq != self._seq or not all(type(v) is int for v in (seq, request, model, action))
                or type(name) is not bytes or type(args) is not bytes
                or (seq, request, model, action, name, args) != expected):
            self._seq = 0
            return False
        self._seq += 1
        if seq == 1:
            return True
        vote = self._grants[name]
        self._votes.append(vote)
        return vote

    def _messages(self, body):
        _require(type(body) is bytes and 0 < len(body) <= 262144)
        packet = _decode(body.decode('utf-8'))
        messages = packet.pop('messages')
        tools = packet.pop('tools')
        _same(packet, dict(model=MODEL, reasoning_effort='high', stream=False,
                           max_tokens=MAX_TOKENS, tool_choice='auto'))
        _require(type(messages) is list and type(tools) is list and all(t['type'] == 'function' for t in tools))
        names = [t['function']['name'] for t in tools]
        _require(len(set(names)) == len(names) and all(k.decode() in names for k in self._grants))
        return messages, tools

    def _request(self, body):
        messages, tools = self._messages(body)
        if self._seq == 2:
            _require(len(messages) == 2 and self._token not in _compact([messages, tools]))
            system, user = messages
            _require(system['role'] == 'system' and type(system['content']) is str and system['content'])
            _require(user['role'] == 'user' and _decode(user['content'])['task'] == self.task)
        else:
            _require(len(messages) == len(self._history) + 1)
            _same(messages[:-1], self._history)
            observation = messages[-1]
            call_id = self._history[-1]['tool_calls'][0]['id']
            _require(observation['role'] == 'tool' and observation['tool_call_id'] == call_id)
            result = _decode(observation['content'])
            _require(set(result) == {'status', 'output'} and type(result['output']) is str)
            if self._seq == 4:
                self._write_result(result)
            else:
                self._read_result(result)
            self._observations.append(result['status'])
        self._history = messages

    def _write_result(self, result):
        if not self._allow:
            _same(result, dict(status='denied', output='permission denied'))
            return
        _require(result['status'] == 'ok')
        change = dict(path=PATH, before_bytes=0, after_bytes=len(self._content), before_preview='',
                      after_preview=self._content, preview_truncated=False)
        _same(_decode(result['output']), dict(applied=True, durability_confirmed=True, cleanup_pending=False,
                                              error='none', cleanup_error='none', change=change))

    def _read_result(self, result):
        out = _decode(result['output'])
        if self._allow:
            _require(result['status'] == 'ok')
            _same(out, dict(path=PATH, offset=0, bytes=len(self._content), more=False, content=self._content))
        else:
            _require(result['status'] == 'error')
            _same(out, dict(code='read_open', cleanup_error='none',
                            error='Check the relative path. Only regular, single-link files inside the workspace are readable.'))

    def _decision(self, body):
        _require(self._seq in (2, 4, 6))
        self._request(body)
        if self._seq == 2:
            return _call('create_note', 'write_file', dict(path=PATH, content=self._content, overwrite=False))
        if self._seq == 4:
            return _call('read_note', 'read_file', dict(path=PATH, offset=0, length=len(self._content)+1))
        text = 'Readback matched.' if self._observations[-1] == 'ok' else 'Creation denied. Read failed.'
        return dict(role='assistant', content=text)

    def exchange(self, body):
        """Bind each synthetic Chat decision to the next exact approval and request."""
        try:
            message = self._decision(body)
            if 'tool_calls' in message:
                fn = message['tool_calls'][0]['function']
                self._approval = (self._seq+1, self._seq, self._seq-1, 1, fn['name'].encode(), fn['arguments'].encode())
                self._history.append(message)
            raw = _reply(self._seq//2, message)
            self._requests.append(hashlib.sha256(body).hexdigest())
            self._replies.append(hashlib.sha256(raw).hexdigest())
            self._seq += 1
            return raw
        except (KeyError, TypeError, ValueError, RecursionError, IndexError):
            self._seq, self._approval = 0, None
            raise ValueError('invalid edit exchange') from None

    def finish(self):
        """Return redacted observations, never an independent filesystem verdict."""
        seq, self._seq, self._approval = self._seq, 0, None
        _require(seq == 7 and len(self._requests) == len(self._replies) == 3
                 and self._votes == [self._allow, True]
                 and self._observations == (['ok', 'ok'] if self._allow else ['denied', 'error']))
        return dict(requests=len(self._requests), allowed=sum(self._votes), denied=self._votes.count(False),
                    write_status=self._observations[0], read_status=self._observations[1],
                    read_code='none' if self._allow else 'read_open',
                    request_sha256=self._requests.copy(), reply_sha256=self._replies.copy())
