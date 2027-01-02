"""One approved daily task on the trusted Mac. No key discovery or automatic retries."""
import os
from pathlib import Path
import re
import time

from goal import journal, meter, transport
from r67_r71 import ledger, service
from verify_goal import canonical, integer, object_digest, parse, require, sha


DIRECTORY = Path.home()/'.mu-daily-0159454'
PROBE = 'Protocol check. Please reply with the single word READY.'
POSITIONS = r'probe|(?:P0|[AB][1-3])-(?:mu|mini|pi)|B[1-3]-old|U[1-3]-mu'
# One unit is 10^-8 CNY. Charge peak rates even when a lower tariff applies.
CNY = 100_000_000
POLICY = dict(model='DeepSeek-V4.1-Flash-1214', api_model='deepseek-flash', effort='high',
              max_input=1048576, max_output=65536, rates=dict(hit=4, miss=200, output=800),
              max_requests=70, max_ms=1800000, trial_units=10*CNY, total_units=100*CNY)
HOLD = POLICY['max_input']*POLICY['rates']['miss'] + POLICY['max_output']*POLICY['rates']['output']


class _Book(journal.Journal):
    """Reuse the private SQLite transaction and global balance from the existing meter."""

    def __init__(self, directory, *, create=False):
        require(Path(directory) == DIRECTORY, 'different study directory')
        self.path = journal.database(directory).with_name('daily.sqlite3')
        self.policy = POLICY
        self._policy_digest = object_digest(self.policy)
        self.plan = object_digest(['daily-0159454', POSITIONS, self.policy])
        if create:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                return
            with self.transaction(initial=True) as db:
                db.execute('CREATE TABLE plan(digest TEXT NOT NULL)')
                db.execute('INSERT INTO plan VALUES (?)', (self.plan,))
                db.execute('''CREATE TABLE requests(
                    id TEXT PRIMARY KEY, position TEXT NOT NULL, task_sha256 TEXT NOT NULL,
                    reserved INTEGER NOT NULL, reserved_ms INTEGER NOT NULL, body_sha256 TEXT NOT NULL,
                    charged INTEGER, event TEXT)''')

    def check(self, db, position, seq, task_sha256):
        balance = self._balance(db)
        require(balance['pending'] is None, 'unsettled request')
        count, spent, task = db.execute(
            'SELECT COUNT(*), COALESCE(SUM(charged),0), MIN(task_sha256) FROM requests WHERE position=?',
            (position,)).fetchone()
        require(count == seq-1 and (not count or task == task_sha256), 'position already used')
        require(spent+HOLD <= POLICY['trial_units'] and HOLD <= balance['remaining'], 'insufficient funds')


def status(directory):
    """Read charged, reserved and remaining units, and the sole pending request if any."""
    return _Book(directory).status()


def _text(message):
    content = message.get('content')
    if content is None and message['role'] == 'assistant':
        return ()
    if type(content) is str:
        return (content,)
    require(type(content) is list and all(set(p) == {'type', 'text'} and p['type'] == 'text'
                                          and type(p['text']) is str for p in content), 'non-text content')
    return [part['text'] for part in content]


def _finish_reason(reply):
    """Malformed choices must not prevent settlement or put arbitrary provider text in the ledger."""
    choices = reply.get('choices')
    if type(choices) is not list or len(choices) != 1 or type(choices[0]) is not dict:
        return 'unknown'
    reason = choices[0].get('finish_reason')
    return reason if reason in ('stop', 'tool_calls', 'length', 'content_filter', 'sensitive') else 'unknown'


class Truncated(meter.Stopped):
    """The service ended a settled response at length. This position remains closed."""


class Session:
    """One serial, non-resumable position. Caller owns scope, isolation and account preflight.

    Use as a context manager in a spawn-safe desktop process. Any failed exchange
    closes the session. After dispatch intent, missing usage blocks the entire study.
    Only hashes, token counts, model identity, a bounded finish reason and billing facts persist.
    """

    def __init__(self, directory, position, task, key):
        require(re.fullmatch(POSITIONS, position) and transport._valid_key(key)
                and type(task) is str and task.strip() and len(task.encode()) <= 16384
                and (position == 'probe') == (task == PROBE), 'invalid session')
        self.position, self._task, self._key = position, task, key
        self._task_sha256 = sha(task.encode())
        self._book = _Book(directory, create=True)
        self._ready = False
        self.requests = self.cost_units = 0
        self.usage = dict(input=0, output=0, hit=0, miss=0)
        self.receipts = []

    def __enter__(self):
        require(not self._ready and self._key, 'already entered')
        with self._book.transaction() as db:
            self._book.check(db, self.position, 1, self._task_sha256)
        self._ready = True
        self._end = time.monotonic_ns() + POLICY['max_ms']*10**6
        self.deadline_ms = time.time_ns()//10**6 + POLICY['max_ms']
        return self

    def __exit__(self, *args):
        self._ready, self._key = False, None

    def _now(self):
        now = time.time_ns()//10**6
        require(now < self.deadline_ms and time.monotonic_ns() < self._end, 'expired')
        return now

    def _validate(self, seq, body):
        require(integer(seq, 1) == self.requests+1 and seq <= POLICY['max_requests']
                and type(body) is bytes and 0 < len(body) <= 1048576, 'invalid sequence or request')
        maximum = meter.request_limit('chat', body, POLICY)
        packet = parse(body.decode())
        service._disclosure(packet, self._key.encode())
        # Only guest-local functions are in scope. No provider-side search or URL inputs.
        tools = packet.get('tools', [])
        require(type(tools) is list and all(t['type'] == 'function' for t in tools), 'remote tool')
        users = [text for m in packet['messages'] for text in _text(m) if m['role'] == 'user']
        if self.position == 'probe':
            require(seq == 1 and packet == parse(service.probe('chat', POLICY | dict(max_tokens=maximum))),
                    'unexpected probe')
        elif seq == 1:
            require(any(self._task in text for text in users), 'task missing')
        return maximum

    def exchange(self, seq, body):
        """Dispatch once. Only release an on-time, complete and durably charged Chat reply."""
        if not self._ready:
            raise meter.Stopped('session closed')
        self._ready = False
        stage = 'preflight'
        try:
            maximum = self._validate(seq, body)
            rid = f'{self.position}:{seq}'
            digest = sha(body)
            stage = 'reservation'
            with self._book.transaction() as db:
                self._book.check(db, self.position, seq, self._task_sha256)
                db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,NULL,NULL)',
                           (rid, self.position, self._task_sha256, HOLD, self._now(), digest))
            stage = 'transport'
            started = self._now()
            self.requests += 1
            facts, raw = transport.exchange_once('/chat/completions', self._key, body,
                                                 min(self.deadline_ms, started+120000))
            require(facts['outcome'] == 'complete' and facts['status'] == 200, 'unconfirmed response')
            stage = 'usage'
            reply = parse(raw.decode())
            usage = meter.usage('chat', reply)
            require(usage['input'] <= POLICY['max_input'] and usage['output'] <= POLICY['max_output'],
                    'usage outside reservation')
            charged = sum(rate*usage[k] for k, rate in POLICY['rates'].items())
            identity = ledger.model_identity(reply, POLICY)
            reason = _finish_reason(reply)
            event = dict(seq=seq, charged=charged, identity=identity, usage=usage, finish_reason=reason,
                         body_sha256=digest, reply_sha256=sha(raw), sent_ms=started, settled_ms=time.time_ns()//10**6)
            stage = 'settlement'
            with self._book.transaction() as db:
                row = db.execute('''UPDATE requests SET charged=?,event=?
                                    WHERE id=? AND body_sha256=? AND charged IS NULL''',
                                 (charged, canonical(event), rid, digest))
                require(row.rowcount == 1, 'missing reservation')
            self.cost_units += charged
            self.receipts.append(event)
            for k in usage:
                self.usage[k] += usage[k]
            stage = 'release'
            self._now()
            choice, = reply['choices']
            require(identity != 'mismatch' and reply.get('error') is None and usage['output'] <= maximum
                    and choice['message']['role'] == 'assistant', 'invalid response')
            if reason == 'length':
                raise Truncated('daily exchange stopped at release')
            require(reason in ('stop', 'tool_calls'), 'invalid response')
        except Truncated:
            raise
        except Exception:
            raise meter.Stopped('daily exchange stopped at '+stage) from None
        self._ready = True
        return raw
