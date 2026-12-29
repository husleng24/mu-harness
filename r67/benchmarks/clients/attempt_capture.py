"""Observe a native_channel study stream in memory and reconcile its redacted R39 turns."""
from diagnosis import diagnose
from goal import native_feedback
from goal.journal import v
from clients import native_channel, native_result


def _check(ok):
    if not ok:
        raise ValueError('inconsistent native capture')


def _content(message):
    # A transport-generated ID is needed for correlation but should not
    # cause a cross-version divergence when the model content is identical.
    row = message.copy()
    row.pop('tool_call_id', None)
    if type(row.get('tool_calls')) is list:
        row['tool_calls'] = [{k: val for k, val in call.items() if k != 'id'}
                             if type(call) is dict else call for call in row['tool_calls']]
    return row


def admitted_calls(message):
    """Fingerprint an admitted Chat batch in proposal order, without retaining private IDs."""
    # Interpret only batches known to have been admitted. An invalid Chat
    # response may itself be the last decision's input to the adapter.
    batch = message['tool_calls']
    _check(type(batch) is list and 1 <= len(batch) <= 8)
    result = []
    for i, call in enumerate(batch, 1):
        result.append(dict(action=i, tool_id=v.sha(v.label(call['id']).encode()),
                           proposal_sha256=v.object_digest(call['function']), observation=None, status='unknown'))
    _check(len({call['tool_id'] for call in result}) == len(result))
    return result


def _visible(packet, prior, request):
    # native_feedback.check already correlated the entire previous batch,
    # including locally rejected proposals, against these exact request bytes.
    history = packet['messages'][2:]
    calls = prior['calls']
    if len(history) == 1 and history[0]['role'] == 'user':
        reports = v.parse(history[0]['content'])['records'][-len(calls):]
    else:
        reports = [v.parse(item['content']) for item in history[-len(calls):]]
    for call, row in zip(calls, reports, strict=True):
        output = row['output'].encode()
        call.update(shown_request=request, visible_output_sha256=v.sha(output),
                    status=row['status'], output_bytes=len(output))


def _attach(call, proof):
    _check(type(proof) is dict and proof and set(proof) <= {'before_sha256', 'after_sha256', 'retest_sha256'}
           and ('before_sha256' in proof) == ('after_sha256' in proof))
    for digest in proof.values():
        v.fingerprint(digest)
    if call.get('approved') is not True or call['status'] == 'denied':
        _check('retest_sha256' not in proof and proof['before_sha256'] == proof['after_sha256'])
    call.update(proof)


def _terminal(raw, native, turns, changes):
    lines = raw.decode('ascii').splitlines()
    if len(lines) == 1:
        _check(not turns and not changes)
        return None

    # native_result owns syntax, order, status ranges and exit reconciliation.
    def fields(line):
        return {key: int(value) for key, value in (pair.split('=') for pair in line.split()[1:])}

    submission, session, host = map(fields, lines[:3])
    by_request = {t['request']: t for t in turns}
    seen = set()
    last = 0
    for line in lines[3:-1]:
        tag, *parts = line.split()
        if tag == 'DECISION':
            request, kind, size = map(int, parts[:3])
            if request in by_request:
                last = request
                turn = by_request[request]
                turn['decision'] = kind
                _check((kind == 0) == bool(turn['calls']))
            elif parts[-1] == 'request_capacity':
                _check(size == len(diagnose.CAPACITY))
            continue
        request, origin, action, status, size = map(int, parts)
        last = request
        call = by_request[origin]['calls'][action-1]
        outcome = ('ok', 'error', 'denied')[status]
        if 'shown_request' in call:
            _check((outcome, size) == (call['status'], call['output_bytes']))
        call.update(observation=request, status=outcome, output_bytes=size)
        if request in changes:
            _attach(call, changes[request])
            seen.add(request)
    _check(seen == changes.keys() and all('shown_request' not in c or c['observation'] is not None
                                          for t in turns for c in t['calls']))
    stop = dict(kind='other', attempts=len(turns), dispatches=session['dispatches'], request=host['request'],
                finish=host['finish'], host_error=host['error'], host_api=submission['api'],
                memory_error='none' if not session['error'] else 'unknown')
    if native['state'] == 'completed':
        stop['kind'] = 'complete'
    elif native['state'] == 'failed' and native['failure'] == 'request_capacity':
        stop.update(kind='request_capacity', error_sha256=v.sha(diagnose.CAPACITY))
    diagnose.termination(stop, turns, last)
    return stop


class AttemptCapture:
    """One passive observer for one native_channel.supervise call on the desktop.

    Feed each nonempty request and response exactly once in wire order, including
    open and votes. No transport, authority or persistence. Only the task, one
    pending request and latest reply need plaintext between calls. A failure
    closes the observer. Never resend a frame to repair missing evidence.

    finish takes the same trusted inputs as native_result.check plus optional
    changes keyed by integer observation request ID. Only supply independently
    measured before_sha256/after_sha256 pairs or retest_sha256 for an actual
    test. The result contains native, turns and stop. The caller owns live vs
    synthetic labeling, facts, independent delivery evidence and ledger binding.
    tool_id is SHA-256 of the exact provider ID, which stays private.
    """

    def __init__(self, task, *, requests, max_tokens, extended=False):
        _check(type(task) is bytes and 0 < len(task) <= 16384 and b'\0' not in task
               and 1 <= v.integer(requests) <= 70 and 1 <= v.integer(max_tokens) <= 393216)
        self._extended = extended
        self._task, self._requests, self._limit = task, requests, max_tokens
        self._intents, self._turns, self._votes = [], [], {}
        self._pending = self._previous = None
        self._closed = False

    def request(self, frame):
        self._accept(frame, False)

    def response(self, frame):
        self._accept(frame, True)

    def _accept(self, frame, reply):
        _check(not self._closed)
        self._closed = True
        try:
            limit = native_channel.MAX_RESPONSE if reply else native_channel.MAX_REQUEST
            _check(reply == (self._pending is not None) and type(frame) is bytes and 0 < len(frame) <= limit
                   and len(self._intents) < 1+9*self._requests)
            if reply:
                self._intents.append(self._pair(self._pending, frame))
                self._pending = None
            else:
                self._pending = frame
            self._closed = False
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
            self._pending = self._previous = self._task = None
            raise ValueError('invalid native capture') from None

    def _pair(self, frame, reply):
        seq = len(self._intents)+1
        if seq == 1:
            _check(frame == b'1 open %d %d %d\n' % (self._requests, self._limit, len(self._task))+self._task)
            request = origin = action = 0
            name, args = b'open', self._task
        else:
            _check(self._intents[0]['allowed'])
            header, payload = frame.split(b'\n', 1)
            _check(len(header) < 160)
            if header == b'%d model %d' % (seq, len(payload)):
                head, wire = reply.split(b'\n', 1)
                _check(head == b'%d model %d' % (seq, len(wire)) and 0 < len(wire) <= 1048576)
                return self._model(payload, wire)
            action = int(header.split(b' ')[4])
            origin = self._turns[-1]['request']
            _check(max(self._votes, default=0) < action <= 8 and len(payload) <= 65536)
            request = origin+action
            fn = self._previous['tool_calls'][action-1]['function']
            name, args = fn['name'].encode(), fn['arguments'].encode()
            _check(header == b'%d approve %d %d %d %d %d' % (seq, request, origin, action, len(name), len(args))
                   and payload == name+args)
        _check(reply in (b'%d yes\n' % seq, b'%d no\n' % seq))
        allowed = reply == b'%d yes\n' % seq
        if action:
            self._votes[action] = allowed
        return dict(kind='authorization', seq=seq, request=request, model=origin, action=action,
                    name_sha256=v.sha(name), arguments_sha256=v.sha(args), allowed=allowed)

    def _admit(self):
        prior = self._turns[-1]
        prior['calls'] = admitted_calls(self._previous)
        for action, vote in self._votes.items():
            prior['calls'][action-1]['approved'] = vote
        return prior['request']+len(prior['calls'])+1

    def _model(self, body, wire):
        _check(len(self._turns) < self._requests)
        prior = self._turns[-1] if self._turns else None
        native_feedback.check(body, self._task, self._previous, prior['request'] if prior else 0, self._votes,
                              extended=self._extended)
        packet = v.parse(body)
        request = 1
        if prior:
            request = self._admit()
            _visible(packet, prior, request)
        packet['messages'] = [_content(m) for m in packet['messages']]
        choice, = v.parse(wire)['choices']
        self._previous = choice['message']
        self._votes = {}
        output = dict(message=_content(self._previous), finish_reason=choice['finish_reason'])
        self._turns.append(dict(request=request, bytes=len(body), input_sha256=v.object_digest(packet),
                                response_sha256=v.object_digest(output), calls=[]))
        return dict(kind='model', request=request, client_sha256=v.sha(body), wire_sha256=v.sha(wire))

    def finish(self, raw, returncode, counts, rows, *, position, stream, changes=None, trial=1):
        _check(not self._closed)
        self._closed = True
        try:
            native = native_result.check(raw, returncode, counts, rows, position=position, stream=stream,
                                         requests=self._requests, task_sha256=v.sha(self._task), trial=trial,
                                         extended=self._extended)
            _check(self._pending is None)
            turns = iter(self._turns)
            for recorded, captured in zip(rows, self._intents, strict=True):
                item = recorded['intent']
                _check(all(item[k] == val for k, val in captured.items()))
                if item['kind'] == 'model':
                    next(turns)['event_id'] = item['id']
            if self._turns:
                last = self._turns[-1]['request']
                if b'DECISION %d 0 ' % last in raw:
                    self._admit()
                else:
                    _check(not self._votes)
            if changes is None:
                changes = {}
            _check(type(changes) is dict and all(type(k) is int for k in changes))
            stop = _terminal(raw, native, self._turns, changes)
            return dict(native=native, turns=self._turns, stop=stop)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RecursionError):
            raise ValueError('invalid native capture evidence') from None
        finally:
            self._task = self._previous = self._pending = None
