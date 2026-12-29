"""Trusted R71 adapter. No network client, credentials, prompts or inherited grants."""
import json

from goal import cli_request, cli_scope, meter, streaming
from goal.journal import v


def _check(ok):
    if not ok:
        raise ValueError('native R71 protocol mismatch')


def _upstream(client, raw, limit):
    """Use the protocol parsers, without consulting any historical study authorization."""
    _check(type(raw) is bytes and 0 < len(raw) <= 1048576)
    packet = v.parse(raw.decode())
    _check(packet['stream'] is True and type(packet['tools']) is list)
    if client == 'pi':
        protocol = 'chat'
        request = cli_request._chat(packet, limit)
    else:
        protocol = 'responses'
        request = cli_request._responses(packet, limit)
        if not any(t['type'] == 'custom' and t['name'] == 'apply_patch' for t in request['tools']):
            raise ValueError('Codex did not expose native apply_patch')
    request.update(model=packet['model'], tool_choice='auto', stream=False)
    if 'parallel_tool_calls' in packet:
        _check(type(packet['parallel_tool_calls']) is bool)
        request['parallel_tool_calls'] = packet['parallel_tool_calls']
    body = json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    _check(len(body) <= 1048576)
    meter.request_limit(protocol, body, dict(api_model='deepseek-flash', effort='high', max_output=limit))
    return protocol, body


def _mode(name, args, facts):
    # There is only one shell capability. Even a Git-looking command has
    # no access to a persistent checkout or delivery. The literal script
    # and every client option are reviewed before entering the common lease.
    if name in ('bash', 'exec_command'):
        if name == 'bash':
            command = args.get('command')
            timeout = args.get('timeout', 120)
            ok = args.keys() <= {'command', 'timeout'} and type(timeout) is int and 0 < timeout <= 120
        else:
            command = args.get('cmd')
            ok = (args.keys() <= {'cmd', 'workdir', 'yield_time_ms', 'max_output_tokens', 'tty'}
                  and args.get('workdir', '.') in ('.', '/src') and args.get('tty', False) is False
                  and all(type(args[k]) is int and args[k] >= 0
                          for k in ('yield_time_ms', 'max_output_tokens') if k in args))
        if ok and type(command) is str and 0 < len(command.encode()) <= 65536 and '\0' not in command:
            return 'execute'
        return 'deny'
    return facts['scope'] if facts['scope'] in ('read', 'write') else 'deny'


class Console:
    """One client in one trusted guest, over Session.exchange and Session.authorize.

    The external meter reviews each immutable upstream body, returning
    (200, settled_bytes) once. An approval is a separate boolean decision
    on the complete native proposal and the current snapshot digest.
    No retry or new proposal after a failed exchange.
    """
    def __init__(self, client, task, exchange, authorize, *, max_tokens, requests=70):
        _check(client in ('pi', 'codex') and type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task)
        task.decode()
        _check(type(max_tokens) is int and 1 <= max_tokens <= 393216
               and type(requests) is int and 1 <= requests <= 70)
        self.client, self.task = client, task
        self.max_tokens, self.requests = max_tokens, requests
        self.exchange, self.authorize = exchange, authorize
        self.batch, self.ready = None, True
        self.models, self.votes, self.seen = [], [], set()
        self.next_id = 1

    def post(self, body, observations):
        ready, self.ready = self.ready, False
        seq = len(self.models)+1
        _check(ready and seq <= self.requests)
        if self.batch is None:
            _check(observations == {})
            cli_scope.check_open(self.client, body, self.task)
        else:
            self.batch.check_feedback(body, observations)
        protocol, upstream = _upstream(self.client, body, self.max_tokens)
        status, response = self.exchange(seq, upstream)
        _check(type(status) is int and status == 200)
        wire = streaming.frames(protocol, response)
        receipt = dict(id=str(seq), request=self.next_id, client_sha256=v.sha(body), protocol=protocol,
                       upstream_sha256=v.sha(upstream), reply_sha256=v.sha(response), wire_sha256=v.sha(wire))
        self.batch = cli_scope.Batch(self.client, str(seq), body, wire, receipt)
        for row in reversed(self.votes):
            if 'observed_sha256' in row:
                break
            row['observed_sha256'] = observations[row['key']]
        self.models.append(receipt)
        self.next_id += 1
        self.ready = True
        return wire

    def vote(self, event, digest):
        ready, self.ready = self.ready, False
        _check(ready and self.batch is not None and len(self.votes) < self.requests*8)
        v.fingerprint(digest)
        key, name, arguments, facts = self.batch.callback(event)
        _check(key not in self.seen)
        self.seen.add(key)
        args = dict(input=arguments.decode()) if name == 'apply_patch' else v.parse(arguments)
        mode = _mode(name, args, facts)
        item = dict(request=self.next_id, model=self.models[-1]['request'], action=facts['action'],
                    tool=name, args=args)
        # A reviewer cannot expand the local capability. Even unsupported
        # requests receive an explicit negative decision in the audit trail.
        allowed = self.authorize(item, digest)
        _check(type(allowed) is bool and (not allowed or mode != 'deny'))
        if not allowed:
            mode = 'deny'
        self.votes.append(dict(request=self.next_id, model=item['model'], action=facts['action'],
                               key=key, name=name, mode=mode, callback_sha256=facts['callback_sha256'],
                               call_sha256=facts['call_sha256'], arguments_sha256=facts['arguments_sha256'],
                               proposed_sha256=facts['proposed_sha256'], before_sha256=digest))
        self.next_id += 1
        self.ready = True
        return mode.encode()

    def finish(self, session, report):
        ready, self.ready = self.ready, False
        _check(ready and self.batch is not None and self.batch.consumed and
               len(self.models) == report['counts'][0] and len(self.votes) == len(session.actions))
        for vote, actual in zip(self.votes, session.actions):
            _check(vote['mode'] == actual['mode'] and vote['callback_sha256'] == actual['callback_sha256']
                   and vote['model'] == self.models[actual['turn']-1]['request'])
            for field in ('observed_sha256', 'before_sha256'):
                if field in vote and field in actual:
                    _check(vote[field] == actual[field])
            if report['returncode'] == 0:
                _check('observed_sha256' in vote)
        report.update(models=self.models, votes=[{k: val for k, val in r.items() if k != 'key'} for r in self.votes])
