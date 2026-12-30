"""One local R67–R71 ledger. No credentials, HTTP implementation or implicit retries."""
import os
from pathlib import Path
import re
import secrets
import time

from goal import journal
from goal.meter import Stopped, request_limit, usage
from verify_goal import (RATES, account, canonical, check_time, integer, meter_digest,
                         object_digest, parse, require, sha)
from .verify import _audit
from .verify_plan import MAX_PROTOCOL_REQUESTS, artifact, read


def _folder():
    # One trusted account and machine own the round. Client checkouts have no access.
    return Path.home() / '.mu-r67-r71'


def _now():
    return time.time_ns() // 1_000_000


def model_identity(reply, policy):
    """Distinguish a version declaration, an alias and a conflicting reply."""
    name = reply.get('model')
    version = policy['model'].casefold()
    if type(name) is not str or name.casefold() not in (policy['api_model'], version):
        return 'mismatch'
    if 'model_version' in reply:
        tag = reply['model_version']
        if type(tag) is not str or tag.casefold() not in (version, version.removeprefix('deepseek-')):
            return 'mismatch'
        return 'version'
    return 'version' if name.casefold() == version else 'alias'


class _Database(journal.Journal):
    """Reuse durable locking, ownership checks, balance and event reads only."""

    def __init__(self, folder, manifest):
        self.path = journal.database(folder)
        self.policy = parse(canonical(manifest['policy']))
        self._policy_digest = object_digest(self.policy)
        # Bind both the externally approved plan and the particular grant receipt.
        self.plan = object_digest([manifest['plan_sha256'], manifest['authorization_sha256']])


def create(root):
    """Initialize once after approval. Existing or partially initialized storage is a stop."""
    review = _audit(root)
    require(review.authorized and review.m['revoked_ms'] is None and not review.history,
            'missing registration, revoked consent or prior dispatches')
    folder = _folder()
    folder.mkdir(mode=0o700)
    storage = _Database(folder, review.m)
    fd = os.open(storage.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with storage.transaction(initial=True) as db:
        db.execute('CREATE TABLE plan(digest TEXT NOT NULL)')
        db.execute('INSERT INTO plan VALUES (?)', (storage.plan,))
        db.execute('''CREATE TABLE attempts (
            position TEXT, trial INTEGER, started_ms INTEGER, owner TEXT, binding TEXT,
            artifact TEXT, invalid INTEGER, PRIMARY KEY(position, trial))''')
        db.execute('''CREATE TABLE requests (
            id TEXT PRIMARY KEY, position TEXT, trial INTEGER, reserved INTEGER,
            reserved_ms INTEGER, dispatched_ms INTEGER, deadline_ms INTEGER,
            body_sha256 TEXT, charged INTEGER, event TEXT)''')
    return Ledger(root)


def _binding(review):
    return object_digest([review.manifest_hash, sha(review.records)])


def _opening(review, prefix):
    # A withdrawal can stop an active trial without preventing its reconciliation.
    terms = {k: v for k, v in review.m.items() if k not in ('revoked_ms', 'calibrations')}
    return object_digest([terms, prefix])


class Ledger:
    """Reopen the existing book. Expose receipts and audit, never a raw send permit."""

    def __init__(self, root):
        self.root = Path(root)
        review = _audit(self.root)
        require(review.authorized, 'unregistered round')
        self.plan = review.m['plan_sha256']
        self._grant = review.m['authorization_sha256']
        self._storage = _Database(_folder(), review.m)
        self.status()

    def _transaction(self):
        require(journal.database(_folder()) == self._storage.path, 'different ledger directory')
        return self._storage.transaction()

    def status(self):
        """Report even an unconfirmed dispatch, without inferring that it ran."""
        with self._transaction() as db:
            state = self._storage._balance(db)
            active = db.execute('SELECT position,trial FROM attempts WHERE artifact IS NULL').fetchall()
            require(len(active) <= 1, 'ambiguous current attempt')
            state['open'] = active[0] if active else None
            if state['pending'] is not None:
                at, = db.execute('SELECT dispatched_ms FROM requests WHERE id=?', (state['pending'],)).fetchone()
                state['dispatch_intent_ms'] = at
            return state

    def events(self, position, trial=1):
        """Return only fully settled events. No request or model response body is stored."""
        with self._transaction() as db:
            return self._events(db, position, trial)

    @staticmethod
    def _events(db, position, trial):
        events = []
        rows = db.execute('''SELECT id,reserved,reserved_ms,dispatched_ms,charged,event,body_sha256 FROM requests
                             WHERE position=? AND trial=? ORDER BY rowid''', (position, trial))
        for rid, hold, at, sent, cost, raw, digest in rows:
            require(raw is not None and sent is not None, 'unsettled request')
            e = parse(raw)
            require(e['body_sha256'] == digest and (rid, hold, at, sent, cost) ==
                    (e['id'], e['reserved'], e['reserved_ms'], e['dispatched_ms'], e['charged']),
                    'journal event drift')
            events.append(e)
        return events

    def _reviewed(self, db):
        history = []
        rows = db.execute('''SELECT position,trial,artifact,invalid FROM attempts
                             WHERE artifact IS NOT NULL ORDER BY rowid''')
        for position, trial, digest, invalid in rows:
            events = self._events(db, position, trial)
            require(events and invalid in (0, 1), 'broken attempt receipt')
            self._receipt(position, trial, digest, events)
            history.append((position, trial, digest, bool(invalid), meter_digest(events)))
        return history

    def _receipt(self, pos, trial, digest, events):
        key = pos.replace('/', '-') + '-' + str(trial) if '/' in pos else pos
        public = parse(artifact(self.root, key + '.json', digest))
        require(canonical(public['meter']) == canonical(events),
                'public charges differ from private receipt')
        return public

    def _check_plan(self, review):
        require(self.plan == review.m['plan_sha256'] and self._grant == review.m['authorization_sha256'],
                'approval changed')

    def close_reviewed(self):
        """Close exactly one fully reconciled attempt using matching public and private rows."""
        review = _audit(self.root)
        self._check_plan(review)
        with self._transaction() as db:
            require(review.history and self._reviewed(db) == review.history[:-1]
                    and self._storage._balance(db)['pending'] is None, 'unmatched trial history')
            pos, trial, digest, invalid, stamp = review.history[-1]
            events = self._events(db, pos, trial)
            public = self._receipt(pos, trial, digest, events)
            require(meter_digest(events) == stamp and review.prefix[-1]['sha256'] == digest,
                    'unmatched closing record')
            count = db.execute('''UPDATE attempts SET artifact=?, invalid=? WHERE position=? AND trial=?
                                  AND started_ms=? AND binding=? AND artifact IS NULL''',
                               (digest, invalid, pos, trial, public['started_ms'],
                                _opening(review, review.prefix[:-1]))).rowcount
            require(count == 1, 'unmatched or already closed attempt')

    def audit(self):
        """Check the entire private/public history and balance without releasing a request."""
        review = _audit(self.root)
        self._check_plan(review)
        with self._transaction() as db:
            state = self._storage._balance(db)
            require(not db.execute('SELECT 1 FROM attempts WHERE artifact IS NULL').fetchone()
                    and state['pending'] is None and self._reviewed(db) == review.history
                    and state['charged'] == review.book['units']
                    and db.execute('SELECT COUNT(*) FROM requests').fetchone()[0] == len(review.book['requests']),
                    'incomplete private reconciliation')
            return dict(**state, history_sha256=object_digest(review.history))

    def _reserve(self, session, rid, proof):
        review = _audit(self.root)
        self._check_plan(review)
        pos, trial = session.position, session.trial
        review.allow_dispatch(pos, trial, endpoint=session.protocol, started_ms=proof['started_ms'])
        policy = self._storage.policy
        start = integer(proof['started_ms'], max(review.elapsed, review.authorized))
        limit = integer(proof['deadline_ms'], start)
        held = policy['hold_units']
        binding = _binding(review)
        with self._transaction() as db:
            state = self._storage._balance(db)
            require(state['pending'] is None and held <= state['remaining']
                    and self._reviewed(db) == review.history, 'unreconciled request or study budget')
            now = _now()
            end = check_time(policy, start, now)
            require(now < limit <= min(start + policy['max_ms'], end), 'request outside attempt window')
            last = db.execute('SELECT event FROM requests ORDER BY rowid DESC LIMIT 1').fetchone()
            require(not last or now >= parse(last[0])['settled_ms'], 'clock moved backwards')
            active = db.execute('''SELECT position,trial,started_ms,owner,binding FROM attempts
                                   WHERE artifact IS NULL''').fetchall()
            identity = (pos, trial, start, session.owner, _opening(review, review.prefix))
            if active:
                require(active == [identity], 'another open attempt or changed registration')
            else:
                db.execute('INSERT INTO attempts VALUES (?,?,?,?,?,NULL,NULL)', identity)
            count, spent = db.execute('''SELECT COUNT(*), COALESCE(SUM(charged),0) FROM requests
                                         WHERE position=? AND trial=?''', (pos, trial)).fetchone()
            require(count == session.completed and count < policy['max_requests']
                    and spent + held <= policy['trial_units'], 'attempt budget or stale session')
            if pos not in review.m['order']:
                require(review.control_requests + count < MAX_PROTOCOL_REQUESTS, 'protocol budget')
            db.execute('''INSERT INTO requests(id,position,trial,reserved,reserved_ms,deadline_ms,body_sha256)
                          VALUES (?,?,?,?,?,?,?)''', (rid, pos, trial, held, now, limit, proof['body_sha256']))
        return binding, now

    def _current(self, binding, lower, limit, revoked):
        require(revoked() is False, 'approval revoked')
        path = self.root / 'results.jsonl'
        records = read(path) if path.exists() else b''
        require(object_digest([sha(read(self.root / 'manifest.json')), sha(records)]) == binding,
                'registration or release changed')
        authorization = parse(artifact(self.root, 'authorization.json', self._grant))
        require(sha(read(self.root / 'consent.json')) == authorization['grant_sha256'],
                'changed consent')
        now = _now()
        require(lower <= now < limit, 'expired permit')
        return now

    def _mark_dispatch(self, rid, binding, lower, limit, revoked):
        with self._transaction() as db:
            now = self._current(binding, lower, limit, revoked)
            updated = db.execute('''UPDATE requests SET dispatched_ms=? WHERE id=?
                                    AND dispatched_ms IS NULL AND charged IS NULL''', (now, rid))
            require(updated.rowcount == 1, 'dispatch already attempted')
        # The durable mark records intent only. A stop here retains the full hold.
        self._current(binding, now, limit, revoked)

    def _settle(self, rid, measured, protocol, identity, raw):
        p = self._storage.policy
        cost = sum(measured[key] * p['rates'][key] for key in RATES)
        with self._transaction() as db:
            held, at, sent, body = db.execute('''SELECT reserved,reserved_ms,dispatched_ms,body_sha256 FROM requests
                                          WHERE id=? AND charged IS NULL''', (rid,)).fetchone()
            now = _now()
            require(at <= sent <= now, 'unconfirmed dispatch')
            event = dict(id=rid, source='live', dispatched=True, model=p['model'], effort=p['effort'],
                         reserved=held, max_input=p['max_input'], max_output=p['max_output'],
                         charged=cost, settled=True, reserved_ms=at, dispatched_ms=sent,
                         settled_ms=now, protocol=protocol, model_identity=identity,
                         body_sha256=body, reply_sha256=sha(raw), **measured)
            account([event], p, dict(approval=p, units=0, requests=set()))
            db.execute('UPDATE requests SET charged=?,event=? WHERE id=?', (cost, canonical(event), rid))
        return now


class Meter:
    """One trusted driver instance per attempt. Callbacks never have implicit authority.

    preflight(position, protocol, id, body) checks the exact bytes and current grant.
    revoked() must return False before each release. send(protocol, body, deadline_ms)
    performs one bounded synchronous call and returns (HTTP status, response bytes).
    Failure closes this meter. Never retry or hand an open attempt to another instance.
    """

    def __init__(self, book, position, protocol, preflight, send, *, revoked, trial=1):
        self.book, self.position, self.trial = book, position, integer(trial, 1)
        self.protocol, self.preflight, self.send, self.revoked = protocol, preflight, send, revoked
        self.owner = secrets.token_hex(16)
        self.closed = False
        self.completed = 0

    def exchange(self, request_id, body):
        """Return the original response only after confirmed billing and a fresh authority check."""
        if self.closed:
            raise Stopped('meter closed')
        self.closed = True
        stage = 'preflight'
        try:
            p = self.book._storage.policy
            require(re.fullmatch('[A-Za-z0-9._-]{1,128}', request_id), 'invalid public request id')
            maximum = request_limit(self.protocol, body, p)
            proof = self.preflight(self.position, self.protocol, request_id, body)
            limit = integer(proof['deadline_ms'], 1)
            identity_probe = False
            if self.position.startswith('protocol-') and proof.get('identity_probe') is True:
                from .service import probe
                identity_probe = self.completed == 0 and body == probe(self.protocol, p)
            require(proof['id'] == request_id and proof['body_sha256'] == sha(body)
                    and proof['plan_sha256'] == self.book.plan and proof['position'] == self.position
                    and integer(proof['trial']) == self.trial and proof['protocol'] == self.protocol
                    and all(proof[k] == p[k] for k in ('model', 'service', 'effort', 'scope_sha256'))
                    and proof['authorized'] is True and proof['price_current'] is True
                    and all(proof[k] is (not identity_probe) for k in ('isolated', 'grader_ready', 'model_verified'))
                    and integer(proof['input_bound'], 1) <= p['max_input']
                    and proof['synthetic'] is ('/' not in self.position)
                    and self.revoked() is False, 'incomplete preflight')
            stage = 'reservation'
            binding, lower = self.book._reserve(self, request_id, proof)
            stage = 'dispatch'
            self.book._mark_dispatch(request_id, binding, lower, limit, self.revoked)
            stage = 'transport'
            status, raw = self.send(self.protocol, body, limit)
            require(status == 200 and type(raw) is bytes, 'unconfirmed transport')
            stage = 'usage'
            reply = parse(raw.decode('utf-8'))
            measured = usage(self.protocol, reply)
            identity = model_identity(reply, p)
            if identity == 'alias' and proof.get('version_listed') is True:
                identity = 'mapped'
            stage = 'settlement'
            # A wrong service identity prevents use of the reply. It cannot
            # erase the cost of a request with independently parseable usage.
            at = self.book._settle(request_id, measured, self.protocol, identity, raw)
            stage = 'release'
            self.book._current(binding, at, limit, self.revoked)
            require(identity != 'mismatch' and reply.get('error') is None and measured['input'] <= proof['input_bound']
                    and measured['output'] <= maximum, 'incomplete response')
            if self.protocol == 'chat':
                choice, = reply['choices']
                require(choice['finish_reason'] in ('stop', 'tool_calls')
                        and choice['message']['role'] == 'assistant', 'incomplete Chat response')
            else:
                require(reply['status'] == 'completed' and reply.get('incomplete_details') is None
                        and type(reply['output']) is list and reply['output'], 'incomplete Responses reply')
        except Exception:
            raise Stopped('exchange stopped at ' + stage) from None
        self.completed += 1
        self.closed = False
        return raw
