"""Serialize Pi's authenticated tool callbacks inside one disconnected trial guest."""
import base64
import hashlib
import json

if __package__:
    from . import cli_frames
else:
    import cli_frames


def _check(ok):
    if not ok:
        raise ValueError('invalid Pi operation')


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(value):
    return _sha(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())


_MODES = {'read': (b'read',), 'write': (b'write',), 'edit': (b'write',), 'bash': (b'execute', b'git')}


class Pi:
    """One live console and one exclusively owned project.

    The caller verifies the client identity, deadline and cleanup, and sends
    only its serialized native callbacks. A missing result, unrecognized
    operation, or uncertain effect permanently stops further releases.
    """
    def __init__(self, console, project):
        self.console, self.project = console, project
        self.turn, self.ready = 0, True
        self.actions, self.observed = [], {}
        self.active = None

    def post(self, body):
        _check(self.ready)
        self.ready = False
        _check(self.active is None and self.turn < 70)
        reply = self.console.post(body, self.observed)
        self.observed = {}
        self.turn += 1
        self.ready = True
        return reply

    def handle(self, raw):
        _check(self.ready)
        self.ready = False
        _check(self.turn and type(raw) is bytes and 0 < len(raw) <= cli_frames.guest.STREAM_BYTES)
        event = json.loads(raw.decode(), object_pairs_hook=cli_frames._unique)
        _check(type(event) is dict)
        if event['type'] == 'tool_call':
            _check(len(raw) <= cli_frames.guest.BODY_BYTES)
            result = self._review(event, raw)
        else:
            _check(self.active is not None and event['id'] == self.active['toolCallId'])
            if event['type'] == 'observed':
                result = self._observe(event)
            else:
                result = self._operation(event)
        self.ready = True
        return result

    def _review(self, event, raw):
        name, key = event['toolName'], event['toolCallId']
        _check(self.active is None and key not in self.observed and len(self.observed) < 8
               and name in _MODES and type(key) is str and key and type(event['input']) is dict)
        mode = self.console.vote(raw)
        _check(mode == b'deny' or mode in _MODES[name])
        self.active = event
        self.mode, self.used, self.failed = mode, set(), False
        record = dict(turn=self.turn, call_sha256=_sha(key.encode()), callback_sha256=_sha(raw),
                      mode=mode.decode(), name=name)
        if mode in (b'write', b'execute', b'git'):
            record['before_sha256'] = self.project.revision()
        self.actions.append(record)
        return dict(mode=mode.decode())

    def _operation(self, event):
        op = event['type']
        _check(not self.failed and self.mode != b'deny' and op not in self.used
               and set(event) == ({'type', 'id', 'content'} if op == 'writeFile' else {'type', 'id'}))
        name, args = self.active['toolName'], self.active['input']
        self.used.add(op)
        if name == 'bash':
            _check(op == 'exec')
            timeout = args.get('timeout', 120)
            _check(type(timeout) is int and 0 < timeout <= 120)
            status, data = self.project.run(args['command'], timeout*1000, delivery=self.mode == b'git')
            _check(type(status) is int and 0 <= status <= 255 and type(data) is bytes and len(data) <= 131072)
            self.actions[-1].update(status=status, bytes=len(data), output_sha256=_sha(data))
            return dict(status=status, data=base64.b64encode(data).decode())

        if op in ('readFile', 'access'):
            _check(name in ('read', 'edit'))
        elif op == 'mkdir':
            _check(name == 'write')
        else:
            _check(op == 'writeFile' and type(event['content']) is str
                   and ((name == 'edit' and 'readFile' in self.used)
                        or (name == 'write' and args['content'] == event['content'])))
        # The file service resolves only this literal target, never a path
        # supplied by the later operation. It owns independent filesystem checks.
        result = self.project.file(op, args['path'], event.get('content'))
        self.failed = 'error' in result
        return result

    def _observe(self, event):
        error, parts = event['error'], event['content']
        _check(set(event) == {'type', 'id', 'error', 'content'} and type(error) is bool
               and type(parts) is list and parts and all(type(part) is str for part in parts))
        name = self.active['toolName']
        last = {'bash':'exec', 'read':'readFile', 'write':'writeFile', 'edit':'writeFile'}[name]
        _check(error or (not self.failed and last in self.used and self.mode != b'deny'))
        record = self.actions[-1]
        if 'before_sha256' in record:
            record['after_sha256'] = self.project.revision()
        # The desktop still compares this independent digest to the next
        # actual chat message and rejects changed or missing observations.
        digest = _digest('\n'.join(parts))
        self.observed[event['id']] = digest
        record.update(error=error, observed_sha256=digest, operations=sorted(self.used))
        self.active = None
        return dict(ok=True)
