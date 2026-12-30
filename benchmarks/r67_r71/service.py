"""Mac-only R67–R71 DeepSeek binding. No automatic key lookup, registration, retries or HTTP on import."""
import http.client
import multiprocessing
import re
import signal
import socket
import ssl
import time

from clients.exchange import protocol_for
from goal import cli_request, cli_scope, meter, mu_chat, native_feedback, streaming, transport
from verify_goal import (canonical, check_time, fingerprint, integer, object_digest, parse, require, sha)
from . import ledger
from .verify import _audit

_READS = ('/models', '/user/balance')
_READ_LIMIT = 65536
_TOOLS = {'read_file', 'apply_edits', 'write_file', 'find_paths', 'search_text', 'bash',
          'read_job', 'read_evidence'}
_PRIVATE = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-|github_pat_|gh[pousr]_)[a-zA-Z0-9_-]{24,}')


def probe(protocol, policy):
    """Only the fixed synthetic text is eligible for a bootstrap identity check."""
    require(protocol in transport._PATHS, 'unknown protocol')
    prompt = 'Protocol check. Please reply with the single word READY.'
    common = dict(model=policy['api_model'], stream=False)
    budget = policy.get('max_tokens', policy['max_output'])
    if protocol == 'chat':
        common.update(messages=[dict(role='user', content=prompt)], max_tokens=budget, reasoning_effort='high')
    else:
        common.update(input=[dict(type='message', role='user', content=[dict(type='input_text', text=prompt)])],
                      max_output_tokens=budget, reasoning=dict(effort='high'), store=False)
    return canonical(common).encode()


def _get(path, key, deadline):
    # Use the same verified TLS defaults and strict HTTP framing as paid
    # requests. Neither discovery nor balance can send a model body.
    require(path in _READS and transport._valid_key(key), 'invalid discovery')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.set_alpn_protocols(['http/1.1'])
    conn = http.client.HTTPSConnection('api.deepseek.com', context=context, timeout=transport._remaining(deadline))
    try:
        conn.response_class = transport._Response
        conn.set_debuglevel(0)
        conn.connect()
        transport._remaining(deadline)
        conn.request('GET', path, headers={'Authorization': 'Bearer '+key,
                                           'Accept-Encoding': 'identity', 'Connection': 'close'})
        with conn.getresponse() as reply:
            require(reply.status == 200, 'unconfirmed discovery')
            raw = transport._body(reply)
            require(0 < len(raw) <= _READ_LIMIT, 'unexpected account metadata length')
            return raw
    finally:
        conn.close()


def _read_worker(peer, path, deadline):
    try:
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, transport._remaining(deadline))
        with peer:
            data = transport._read(peer, transport._KEY_CAP+4, deadline)
            require(len(data) == 4+int.from_bytes(data[:4], 'big'), 'partial account binding')
            raw = _get(path, data[4:].decode('ascii'), deadline)
            peer.settimeout(transport._remaining(deadline))
            peer.sendall(raw)
    except BaseException:
        raise SystemExit(1) from None


def _read_once(path, key, end):
    # A spawned worker bounds resolution, connect and complete body transfer
    # together. The only credential is supplied over a private socketpair.
    deadline = transport._deadline(min(end, ledger._now()+30000))
    local, other = socket.socketpair()
    with local, other:
        worker = multiprocessing.get_context('spawn').Process(target=_read_worker, args=(other, path, deadline))
        try:
            worker.start()
            other.close()
            local.settimeout(transport._remaining(deadline))
            local.sendall(len(key).to_bytes(4, 'big')+key.encode('ascii'))
            local.shutdown(socket.SHUT_WR)
            raw = transport._read(local, _READ_LIMIT, deadline)
            worker.join(transport._remaining(deadline))
            transport._remaining(deadline)
            require(worker.exitcode == 0, 'incomplete account response')
            return parse(raw.decode())
        finally:
            if worker.pid is not None:
                if worker.is_alive():
                    worker.kill()
                worker.join()
            worker.close()


def _balance(data):
    require(data['is_available'] is True and type(data['balance_infos']) is list, 'unavailable balance')
    row, = [r for r in data['balance_infos'] if r['currency'] == 'CNY']
    amount = row['total_balance']
    require(type(amount) is str and re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,8})?', amount), 'unverified balance')
    whole, _, decimal = amount.partition('.')
    return int(whole)*10**8+int(decimal.ljust(8, '0'))


def _listed(data, policy):
    require(data['object'] == 'list' and type(data['data']) is list, 'unverified service listing')
    row, = [r for r in data['data'] if r['id'] == policy['api_model']]
    require(row['object'] == 'model', 'missing service alias')
    # An unrelated concrete ID elsewhere in the list proves no mapping.
    versions = [row[k] for k in ('model_version', 'version') if k in row]
    for tag in versions:
        require(ledger.model_identity(dict(model=row['id'], model_version=tag), policy) == 'version',
                'different listed service version')
    return bool(versions)


def _disclosure(packet, key):
    # A secondary stop in addition to measured guest provenance and the
    # caller's exact-body approval. Also inspect decoded JSON string values.
    def inspect(value):
        if type(value) is list:
            for child in value:
                inspect(child)
        elif type(value) is dict:
            for field, child in value.items():
                inspect(field)
                inspect(child)
        elif type(value) is str:
            raw = value.encode()
            require(key not in raw and not _PRIVATE.search(raw), 'private material')
    inspect(packet)


def _client_packet(client, body, task, first, policy):
    data = parse(body.decode())
    limit = policy.get('max_tokens', policy['max_output'])
    require(meter.request_limit(protocol_for(client), body, policy) == limit and data['tool_choice'] == 'auto',
            'unapproved request limit')
    tools = data['tools']
    require(type(tools) is list and tools, 'missing native tools')
    if client == 'mu':
        messages = data['messages']
        require(len(body) <= mu_chat._REQUEST and set(data) == mu_chat._FIELDS
                and all(map(mu_chat._definition, tools)) and type(messages) is list
                and all(map(mu_chat._message, messages)), 'unexpected native Chat body')
        names = [t['function']['name'] for t in tools]
        require(len(names) == len(set(names)) and set(names) <= _TOOLS, 'unregistered native tools')
        if first:
            native_feedback.check(body, task, None, 0, {})
        return object_digest([messages[:2], [t for t in tools if t['function']['name'] != 'read_evidence']])
    if first:
        cli_scope.check_open(client, body, task)
    # Native guest has already converted to the non-streaming protocol.
    # Validate the complete result again without repairing or re-encoding it.
    copy = parse(body.decode())
    if client == 'pi':
        copy.pop('tool_choice')
        copy['max_completion_tokens'] = copy.pop('max_tokens')
        cli_request._chat(copy, limit)
    else:
        copy.pop('max_output_tokens')
        converted = cli_request._responses(copy, limit)
        require(converted['input'] == data['input'] and converted['tools'] == tools
                and any(t['type'] == 'custom' and t['name'] == 'apply_patch' for t in tools),
                'unconfirmed native patch capability')
    return object_digest([data.get('instructions'), tools])


class DeepSeek:
    """One exclusive trial or one fixed protocol control on the trusted desktop.

    The operator provides the current service review and the existing
    account credential in memory. Call account() explicitly once after
    launch preconditions. approve_body(position, seq, body) returns the
    SHA-256 of the exact authorized bytes only after checking provenance,
    isolation, grading readiness and current task scope. revoked() must
    return False. The returned exchange callback matches link.desktop.
    """
    def __init__(self, book, position, *, key, observed, started_ms, approve_body, revoked,
                 trial=1, protocol='chat', task=None):
        require(transport._valid_key(key) and protocol in transport._PATHS, 'invalid service binding')
        self._key, self._book, self._position = key, book, position
        self._protocol, self._trial = protocol, integer(trial, 1)
        self._approve, self._revoked = approve_body, revoked
        self.started_ms = integer(started_ms, 1)
        self._probe = position.startswith('protocol-')
        self._task = task
        if self._probe:
            require(task is None and trial == 1, 'no task in protocol control')
        else:
            arm = position.split('/')[1]
            self._client = {'Pi': 'pi', 'Codex': 'codex'}.get(arm, 'mu')
            require(protocol_for(self._client) == protocol and type(task) is bytes and 0 < len(task) <= 16384,
                    'different protocol or task')
        status = book.audit()
        review = _audit(book.root)
        review.allow_dispatch(position, trial, endpoint=protocol, started_ms=started_ms)
        self._binding = ledger._binding(review)
        p = self._policy = review.m['policy']
        require(review.elapsed <= started_ms <= ledger._now() and review.authorized <= observed['checked_ms']
                and all(canonical(observed[k]) == canonical(p[k])
                        for k in ('model', 'api_model', 'effort', 'rates', 'reserve_rates'))
                and status['remaining'] >= p['hold_units'], 'service review mismatch')
        self._last = ledger._now()
        require(integer(observed['checked_ms'], 1) <= self._last, 'future review')
        end = check_time(p, min(started_ms, observed['checked_ms']), self._last)
        self.deadline_ms = min(started_ms+p['max_ms'], end, integer(observed['expires_ms'], 1))
        self._deadline = time.monotonic_ns()+(self.deadline_ms-self._last)*10**6
        self._before = status['charged']
        self._current()
        self._verified = None if self._probe else self._prior(review)
        self._gate = ledger.Meter(book, position, protocol, self._preflight, self._send, trial=trial,
                                  revoked=self._stopped)
        self._state, self._seq = 'new', 0
        self._prefix = self.identity = None
        self._previous, self._model, self._votes = None, 0, {}
        self.receipts = []

    def _prior(self, review):
        # Only a previously closed, same-endpoint synthetic check under
        # this plan can establish an identity before real materials leave.
        for position, trial, _, _, _ in reversed(review.history):
            if not position.startswith('protocol-'):
                continue
            events = self._book.events(position, trial)
            if len(events) != 1:
                continue
            event, = events
            if (event.get('protocol') == self._protocol and event.get('model_identity') in ('version', 'mapped')
                    and event.get('body_sha256') == sha(probe(self._protocol, self._policy))):
                check_time(self._policy, event['settled_ms'], self._last)
                return event['id']
        raise ValueError('missing closed version probe for this protocol')

    def _stopped(self):
        return time.monotonic_ns() >= self._deadline or self._revoked() is not False

    def _current(self):
        self._last = self._book._current(self._binding, self._last, self.deadline_ms, self._stopped)

    def account(self):
        """Two explicit read-only calls. No model dispatch, alias inference or balance logging."""
        state, self._state = self._state, 'closed'
        try:
            require(state == 'new', 'account already checked')
            self._current()
            require(self._book.audit()['charged'] == self._before, 'ledger changed')
            self._mapped = _listed(_read_once(_READS[0], self._key, self.deadline_ms), self._policy)
            self._current()
            self._funds = _balance(_read_once(_READS[1], self._key, self.deadline_ms))
            self._current()
            require(self._funds >= self._policy['hold_units'], 'insufficient balance')
        except Exception:
            raise meter.Stopped('service account check stopped') from None
        self._state = 'ready'
        return dict(alias_available=True, version_listed=self._mapped, funded=True, checked_ms=self._last)

    def authorize(self, item, digest, review):
        """Correlate one μ action before asking the trusted desktop for a decision.

        Only an explicit False is a denial. The client publishes it as
        feedback. Missing decisions and exceptions stop the whole attempt.
        Pi and Codex own their corresponding Batch checks in native_console.
        """
        state, self._state = self._state, 'closed'
        try:
            self._current()
            fingerprint(digest)
            require(state == 'ready' and not self._probe and self._client == 'mu' and self._previous
                    and set(item) == {'request', 'model', 'action', 'tool', 'args'}, 'unexpected approval')
            calls = self._previous['tool_calls']
            action = integer(item['action'], 1)
            require(max(self._votes, default=0) < action <= len(calls) <= 8
                    and integer(item['model'], 1) == self._model
                    and integer(item['request'], 1) == self._model+action, 'unexpected operation')
            fn = calls[action-1]['function']
            require(item['tool'] == fn['name'] and fn['name'] in self._offered
                    and canonical(item['args']) == canonical(parse(fn['arguments'])),
                    'changed operation')
            vote = review(parse(canonical(item)), digest)
            require(type(vote) is bool, 'unconfirmed approval')
            self._current()
            self._votes[action] = vote
        except Exception:
            raise meter.Stopped('service approval stopped') from None
        self._state = 'ready'
        return vote

    def _feedback(self, body):
        calls = self._previous['tool_calls']
        require(type(calls) is list and 1 <= len(calls) <= 8, 'no previous batch')
        history = parse(body)['messages'][2:]
        batch = native_feedback.published_batch(history, self._previous, self._model)
        for index, (call, row) in enumerate(zip(calls, batch, strict=True), 1):
            fn, status, output = call['function'], row['status'], row['output']
            require(status in ('ok', 'error', 'denied') and type(output) is str, 'invalid feedback')
            vote = self._votes.get(index)
            effect = fn['name'] in ('write_file', 'apply_edits', 'bash')
            if vote is False or status == 'denied' or (effect and vote is None):
                native_feedback.rejection_stage(fn, vote, status, output)

    def _preflight(self, position, protocol, rid, body):
        self._current()
        p = self._policy
        require(position == self._position and protocol == self._protocol and self._state == 'exchanging'
                and type(body) is bytes and 0 < len(body) <= transport._LIMIT, 'different service request')
        _disclosure(parse(body.decode()), self._key.encode())
        if self._probe:
            require(self._seq == 1 and body == probe(protocol, p), 'different identity probe')
        else:
            prefix = _client_packet(self._client, body, self._task, self._seq == 1, p)
            if self._client == 'mu':
                if self._seq > 1:
                    self._feedback(body)
                self._offered = {t['function']['name'] for t in parse(body)['tools']}
            if self._prefix is None:
                self._prefix = prefix
            require(self._prefix == prefix and self._verified, 'changed client prefix')
        require(self._approve(position, self._seq, body) == sha(body), 'body not individually approved')
        self._current()
        status = self._book.status()
        cost = status['charged']-self._before
        require(status['pending'] is None and 0 <= cost and cost+p['hold_units'] <= self._funds,
                'insufficient balance or open request')
        self._expected = sha(body)
        return dict(position=position, trial=self._trial, protocol=protocol, id=rid, body_sha256=self._expected,
                    started_ms=self.started_ms, deadline_ms=self.deadline_ms, plan_sha256=self._book.plan,
                    scope_sha256=p['scope_sha256'], service=p['service'], model=p['model'], effort=p['effort'],
                    input_bound=p['max_input'], authorized=True, isolated=not self._probe, grader_ready=not self._probe,
                    price_current=True, model_verified=bool(self._verified), identity_probe=self._probe,
                    version_listed=self._mapped, synthetic=self._probe)

    def _send(self, protocol, body, limit):
        self._current()
        state, self._state = self._state, 'sent'
        status = self._book.status()
        require(state == 'exchanging' and protocol == self._protocol and limit == self.deadline_ms
                and status['pending'] == self._id and status['dispatch_intent_ms'] is not None
                and sha(body) == self._expected, 'dispatch drift')
        facts, raw = transport.exchange_once(transport._PATHS[protocol], self._key, body, limit)
        self.receipts.append(dict(id=self._id, seq=self._seq, body_sha256=sha(body), **facts))
        return transport._legacy(facts, raw)

    def exchange(self, seq, body):
        """Only settled, confirmed bytes leave this callback. An exception stops the attempt."""
        state, self._state = self._state, 'closed'
        try:
            require(state == 'ready' and integer(seq, 1) == self._seq+1, 'invalid service sequence')
            self._seq = seq
            self._id = f"{self._position.replace('/', '-')}-{self._trial}-req{seq}"
            self._state = 'exchanging'
            raw = self._gate.exchange(self._id, body)
            identity = ledger.model_identity(parse(raw), self._policy)
            if identity == 'alias' and self._mapped:
                identity = 'mapped'
            if self._probe:
                require(identity in ('version', 'mapped'), 'alias alone is not a version')
                streaming.frames(self._protocol, raw)
                self._verified = self._id
            elif self._client == 'mu':
                self._model += 1 + (len(self._previous['tool_calls']) if self._previous else 0)
                self._previous = parse(raw)['choices'][0]['message']
                self._votes = {}
            self._current()
            self.identity = dict(model=self._policy['model'], effort=self._policy['effort'],
                                 protocol=self._protocol, service_request=self._verified,
                                 reply_sha256=sha(raw), model_identity=identity)
        except meter.Stopped:
            self._state = 'closed'
            raise
        except Exception:
            self._state = 'closed'
            raise meter.Stopped('service release stopped') from None
        self._state = 'closed' if self._probe else 'ready'
        return raw
