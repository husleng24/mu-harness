"""Correlate CLI tool callbacks with a settled stream. No grant, execution or transport."""
from . import native_scope, streaming
from .journal import v


def _check(ok):
    if not ok:
        raise ValueError('unmatched CLI action')


def check_open(client, body, task):
    """Match the initial native task before authorizing any disclosure.

    The supervisor still checks the complete request, including any client
    instructions and environment context, at the meter's preflight.
    """
    try:
        _check(type(body) is bytes and 0 < len(body) <= 1048576)
        packet = v.parse(body.decode())
        items = packet['messages' if client == 'pi' else 'input']
        last = items[-1]
        _check(last['role'] == 'user' and all(item.get('role') in ('system', 'developer', 'user')
                                              for item in items[:-1]))
        content = last['content']
        if type(content) is list:
            part, = content
            _check(part['type'] == ('text' if client == 'pi' else 'input_text'))
            content = part['text']
        _check(content.encode() == task)
    except (KeyError, IndexError, AttributeError, ValueError, TypeError, RecursionError):
        raise ValueError('different CLI task') from None


def _calls(client, wire, receipt):
    # Parse only the two exact local renderings. The caller owns the trusted
    # ClientExchange receipt, never accept it from the client or the project.
    _check(type(wire) is bytes and 0 < len(wire) <= streaming._STREAM and v.sha(wire) == receipt['wire_sha256'])
    if client == 'pi':
        _check(receipt['protocol'] == 'chat')
        first, last, done, tail = wire.split(b'\n\n')
        _check(first.startswith(b'data: ') and last.startswith(b'data: ') and done == b'data: [DONE]' and not tail)
        choice, = v.parse(first[6:])['choices']
        for call in choice['delta'].get('tool_calls', []):
            yield call['id'], call['function']['name'], call['function']['arguments'], False
    else:
        _check(client == 'codex' and receipt['protocol'] == 'responses')
        _, delimiter, last = wire.rpartition(b'event: response.completed\ndata: ')
        _check(delimiter and last.endswith(b'\n\n'))
        for item in v.parse(last[:-2])['response']['output']:
            if item['type'] in ('function_call', 'custom_tool_call'):
                custom = item['type'] == 'custom_tool_call'
                yield item['call_id'], item['name'], item['input' if custom else 'arguments'], custom


def _target(path):
    # Pi can expand home paths and file URLs. The guest must still compare
    # each actual target with the literal path before allowing any access.
    return (native_scope._path(path) and path == path.strip()
            and not path.startswith(('~', '@')) and not path.lower().startswith('file:'))


def _patch(text):
    # Inspect the envelope only. The client's parser owns hunk validity.
    # Renames and removals are outside the registered file primitives.
    rows = text.removesuffix('\n').split('\n')
    if rows[0] != '*** Begin Patch' or rows[-1] != '*** End Patch' or '\r' in text or '\0' in text:
        return 'deny'
    targets = set()
    for row in rows[1:-1]:
        if row.startswith(('*** Add File: ', '*** Update File: ')):
            path = row.partition(': ')[2]
            if not _target(path) or path in targets:
                return 'deny'
            targets.add(path)
        elif (not targets or (row.lstrip().startswith('***') and row != '*** End of File')
              or not row.startswith(('+', '-', ' ', '@@', '*** End of File'))):
            return 'deny'
    return 'write' if targets else 'deny'


def _pi(name, args):
    if name == 'bash' and args.keys() <= {'command', 'timeout'}:
        timeout = args.get('timeout', 120)
        if type(timeout) is int and 0 < timeout <= 120:
            return _command(args.get('command'))
    if not _target(args.get('path')):
        return 'deny'
    if name == 'read' and args.keys() <= {'path', 'offset', 'limit'}:
        # Pi takes line numbers. Validate the native input without changing
        # its units or inventing a byte range for this path.
        if all(type(n) is int and n > 0 for n in (args.get('offset', 1), args.get('limit', 1))):
            return 'read'
    if name == 'write' and args.keys() == {'path', 'content'}:
        return 'write' if native_scope._text(args['content']) else 'deny'
    if name == 'edit' and args.keys() == {'path', 'edits'} and type(args['edits']) is list:
        edits = args['edits']
        if (1 <= len(edits) <= 8 and all(type(e) is dict and e.keys() == {'oldText', 'newText'}
                and native_scope._text(e['oldText']) and e['oldText'] and native_scope._text(e['newText'])
                for e in edits)):
            return 'write'
    return 'deny'


def _command(command):
    # Classification only. Never execute the translated object.
    args = v.canonical(dict(command=command, cwd='.')).encode()
    return native_scope.classify(b'bash', args)


def _classify(client, name, raw, custom):
    if len(name.encode())+len(raw) > 65536:
        return 'deny'
    if custom:
        return _patch(raw.decode()) if client == 'codex' and name == 'apply_patch' else 'deny'
    args = v.parse(raw.decode())
    if client == 'pi':
        return _pi(name, args)
    if (name == 'exec_command' and args.keys() <= {'cmd', 'workdir', 'yield_time_ms', 'max_output_tokens', 'tty'}
            and args.get('workdir', '.') in ('.', '/src') and args.get('tty', False) is False
            and all(type(args[k]) is int and args[k] >= 0 for k in ('yield_time_ms', 'max_output_tokens') if k in args)):
        return _command(args.get('cmd'))
    return 'deny'


class Batch:
    """Observe one exact (wire, receipt) pair returned by ClientExchange.

    Match the client's tool ID, name and native input before a separate vote.
    A function callback may reserialize a JSON object. Patch bytes must match
    exactly. Order of callbacks need not equal proposal order. Any mismatch
    closes this batch. Consuming a proposal never proves that a vote, effect
    or observation occurred. The supervisor must verify those independently.
    """

    def __init__(self, client, request_id, body, wire, receipt):
        self._client = client
        self._pending, self._expected = {}, {}
        try:
            _check(v.label(request_id) == receipt['id'] and type(body) is bytes
                   and 0 < len(body) <= 1048576 and v.sha(body) == receipt['client_sha256'])
            tools = v.parse(body)['tools']
            if client == 'pi':
                offered = {(tool['function']['name'], False) for tool in tools}
            else:
                offered = {(t['name'], t['type'] == 'custom') for t in tools if t['type'] in ('function', 'custom')}
            for index, (key, name, text, custom) in enumerate(_calls(client, wire, receipt), 1):
                _check(index <= 8 and v.label(key) not in self._pending and v.label(name))
                _check((name, custom) in offered)
                raw = text.encode()
                match = v.sha(raw) if custom else v.object_digest(v.parse(text))
                scope = _classify(self._client, name, raw, custom)
                self._pending[key] = (index, name, match, custom, raw, scope)
                self._expected[key] = (name, match, custom)
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            raise ValueError('invalid CLI batch') from None

    @property
    def consumed(self):
        return self._pending == {}

    def callback(self, event):
        """Correlate one native top-level event, returning the complete proposal for approval.

        A Codex Bash hook projects only cmd. The settled arguments still
        determine permitted workdir, tty and limits. The caller separately
        measures the local guest and enforces each action before execution.
        """
        try:
            _check(type(event) is bytes and 0 < len(event) <= 1048576)
            item = v.parse(event.decode())
            if self._client == 'pi':
                _check(set(item) == {'type', 'toolCallId', 'toolName', 'input'}
                       and item['type'] == 'tool_call' and type(item['input']) is dict)
                key, name = item['toolCallId'], item['toolName']
                arguments = v.canonical(item['input']).encode()
            else:
                _check(item['hook_event_name'] == 'PreToolUse' and item['cwd'] == '/src'
                       and item['model'] == 'deepseek-flash' and item.get('review_only', False) is False
                       and not {'agent_id', 'agent_type', 'parent_tool_use_id', 'workspace_cwd'} & item.keys())
                key = item['tool_use_id']
                _, name, _, custom, raw, _ = self._pending[key]
                remote = item.get('tool_target_is_remote')
                if custom:
                    _check(name == 'apply_patch' and item['tool_name'] == name and remote is False)
                    command, arguments = raw.decode(), raw
                else:
                    # This release omits the marker for ordinary local shell calls.
                    _check(name == 'exec_command' and item['tool_name'] == 'Bash'
                           and (remote is False or 'tool_target_is_remote' not in item))
                    proposal = v.parse(raw)
                    command, arguments = proposal['cmd'], v.canonical(proposal).encode()
                _check(type(command) is str and item['tool_input'] == {'command': command})
            facts = self.match(key, name, arguments)
            return key, name, arguments, dict(facts, callback_sha256=v.sha(event))
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            self._pending = None
            raise ValueError('unmatched native CLI callback') from None

    def match(self, key, name, arguments):
        pending, self._pending = self._pending, None
        try:
            _check(pending and type(arguments) is bytes and 0 < len(arguments) <= 1048576)
            index, expected, digest, custom, source, scope = pending.pop(key)
            _check(name == expected)
            observed = v.sha(arguments) if custom else v.object_digest(v.parse(arguments.decode()))
            _check(observed == digest)
            facts = dict(action=index, call_sha256=v.sha(key.encode()), name_sha256=v.sha(name.encode()),
                         proposed_sha256=v.sha(source), arguments_sha256=v.sha(arguments),
                         scope=scope)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
            raise ValueError('unmatched CLI action') from None
        self._pending = pending
        return facts

    def check_feedback(self, body, observations):
        """Compare the next native body with independent tool-output digests keyed by call ID.

        Use only after all proposals have been matched. Digest the client's
        rendered content field with v.object_digest, before sending the next
        request. Verification consumes this opportunity, including on failure.
        """
        expected, self._expected = self._expected, None
        pending, self._pending = self._pending, None
        try:
            _check(pending == {} and expected and type(observations) is dict
                   and expected.keys() == observations.keys() and type(body) is bytes and 0 < len(body) <= 1048576)
            fields = v.parse(body.decode())
            active = set()

            def decision(key, name, text, custom):
                if key in expected:
                    digest = v.sha(text.encode()) if custom else v.object_digest(v.parse(text))
                    _check(key not in active and expected[key] == (name, digest, custom))
                    active.add(key)

            def result(key, content, custom):
                if key in expected:
                    _check(key in active and custom == expected[key][2] and key in remaining
                           and v.object_digest(content) == observations[key])
                    remaining.remove(key)

            remaining = set(expected)
            if self._client == 'pi':
                for item in fields['messages']:
                    if item['role'] == 'assistant':
                        for call in item.get('tool_calls', []):
                            fn = call['function']
                            decision(call['id'], fn['name'], fn['arguments'], False)
                    elif item['role'] == 'tool':
                        result(item['tool_call_id'], item['content'], False)
            else:
                for item in fields['input']:
                    kind = item['type']
                    if kind in ('function_call', 'custom_tool_call'):
                        custom = kind == 'custom_tool_call'
                        decision(item['call_id'], item['name'], item['input' if custom else 'arguments'], custom)
                    elif kind in ('function_call_output', 'custom_tool_call_output'):
                        result(item['call_id'], item['output'], kind == 'custom_tool_call_output')
            _check(not remaining)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
            raise ValueError('unmatched CLI feedback') from None
