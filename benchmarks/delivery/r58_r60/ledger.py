"""Sequential, fail-closed experiment ledger and keyless Git CAS controls.

Only the trusted scheduler may instantiate Ledger. The writer must compare
against an independently authenticated external predecessor, including absence
on creation. Reading a claim, even an identical one, never authorizes I/O.
"""
import copy
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

SLOT = 22_000_000
TOTAL = 2_000_000_000
LIMITS = {'D': 60, 'V': 30}
BRANCH = 'refs/heads/bench/r58-controls-01'
REF = 'refs/heads/bench/r58-ledger-01'
REPO = 'husleng24/mu-harness'


def require(test, reason):
    if not test:
        raise ValueError(reason)


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return sha256(encoded(value)).hexdigest()


def fingerprint(value, size=64):
    require(isinstance(value, str) and re.fullmatch(f'[a-f0-9]{{{size}}}', value), 'invalid digest')
    return value


class Ledger:
    """One serialized trusted writer. Replay authenticated records before use.

    Slot labels start with D or V. Bind the batch to version, policy and
    authorization. An interrupted slot accepts only late accounting evidence.
    Exceptions from append mean unknown persistence, requiring a fresh read.
    """

    def __init__(self, batch, order, append, records=()):
        self.order = tuple(order)
        require(isinstance(batch, str) and batch and self.order and
                all(isinstance(s, str) and s[:1] in LIMITS for s in self.order) and
                len(set(self.order)) == len(self.order), 'invalid plan')
        stages = ''.join(s[0] for s in self.order)
        require('VD' not in stages and len(self.order) * SLOT <= TOTAL and
                all(stages.count(stage) <= n for stage, n in LIMITS.items()), 'stage limit')
        self.plan = digest([batch, self.order, SLOT, TOTAL])
        self.batch, self.append = batch, append
        self.spent = self.held = self.slot_spent = 0
        self.closed = self.models = self.last = 0
        self.pending = self.receipt = None
        self.sent = self.stopped = self.broken = False
        self.records = []
        for row in records:
            self._apply(row)
            self.records.append(copy.deepcopy(row))
        # A receive row discovered after losing the original process is not
        # permission to deliver its result, close the slot or start another one.
        self.stopped |= self.last != 0

    def permit(self, slot, kind, request, body, hold):
        """Fingerprint for the independent policy review, not an approval oracle."""
        return digest([self.plan, slot, kind, request, body, hold])

    def _apply(self, row):
        op = row['op']
        fields = {
            'claim': 'slot kind request plan body approval hold', 'sent': 'claim',
            'receive': 'claim receipt', 'settle': 'claim receipt charged',
            'late': 'claim receipt charged', 'cancel': 'plan',
            'close': 'slot plan exit cleanup evidence',
        }
        require(op in fields and set(row) == {'op', 'n', *fields[op].split()}, 'malformed event')
        require(row['n'] == len(self.records) + 1 and type(row['n']) is int, 'out of sequence')
        require(not self.stopped or op == 'late', 'stopped')
        if op == 'claim':
            slot, kind, request = row['slot'], row['kind'], row['request']
            body, hold = fingerprint(row['body']), row['hold']
            expected = self.permit(slot, kind, request, body, hold)
            require(row['plan'] == self.plan and row['approval'] == expected, 'stale approval')
            require(self.pending is None and self.closed < len(self.order)
                    and self.order[self.closed] == slot, 'blocked predecessor')
            require(type(request) is int and self.last < request <= 631, 'wrong request')
            require(type(hold) is int and
                    ((kind == 'model' and 0 < hold and self.models < 70)
                     or (kind == 'action' and hold == 0 and self.models)), 'invalid claim')
            require(self.slot_spent + hold <= SLOT and self.spent + hold <= TOTAL, 'budget')
            self.pending, self.held, self.last = expected, hold, request
            self.models += int(kind == 'model')
        elif op == 'close':
            require(self.pending is None and self.models and row['slot'] == self.order[self.closed]
                    and row['plan'] == self.plan and type(row['exit']) is int
                    and 0 <= row['exit'] < 256, 'incomplete slot')
            fingerprint(row['cleanup'])
            fingerprint(row['evidence'])
            self.closed += 1
            self.slot_spent = self.last = self.models = 0
        elif op == 'cancel':
            require(row['plan'] == self.plan, 'wrong cancellation')
            self.stopped = True
        else:
            require(self.pending and row['claim'] == self.pending, 'unmatched claim')
            if op == 'sent':
                require(not self.sent, 'already sent')
                self.sent = True
            elif op == 'receive':
                require(self.sent and self.receipt is None, 'unexpected receipt')
                self.receipt = fingerprint(row['receipt'])
            else:
                require(op in ('settle', 'late') and
                        (self.receipt == fingerprint(row['receipt']) or
                         (op == 'late' and self.receipt is None)), 'unmatched receipt')
                charge = row['charged']
                require(type(charge) is int and 0 <= charge <= self.held, 'bad charge')
                self.stopped = op == 'late'
                self.spent += charge
                self.slot_spent += charge
                self.pending = self.receipt = None
                self.held, self.sent = 0, False

    def _post(self, op, **fields):
        require(not self.broken, 'read storage before recovery')
        row = dict(op=op, n=len(self.records) + 1, **fields)
        after = copy.copy(self)
        after._apply(row)
        try:
            ack = self.append(row.copy())
            require(ack is None or ack is True, 'missing confirmation')
        except BaseException:
            self.broken = self.stopped = True
            self.held = max(self.held, after.held)
            raise
        self.__dict__.update(after.__dict__)
        self.records.append(row)

    def mark_sent(self):
        """Optional affirmative transport acknowledgement before a reply."""
        self._post('sent', claim=self.pending)

    def claim(self, slot, kind, request, body, approval, hold):
        """Before an asynchronous effect. Consume this grant exactly once."""
        self._post('claim', slot=slot, kind=kind, request=request, plan=self.plan,
                   body=body, approval=approval, hold=hold)
        return approval

    def complete(self, approval, charged, receipt_sha256):
        """After the corresponding dispatch. Only success releases the result."""
        try:
            require(self.pending and approval == self.pending, 'unmatched claim')
            if not self.sent:
                self.mark_sent()
            self._post('receive', claim=approval, receipt=receipt_sha256)
            self._post('settle', claim=approval, receipt=receipt_sha256, charged=charged)
        except BaseException:
            self.stopped = True
            raise

    def perform(self, slot, kind, request, body, approval, hold, invoke):
        """Invoke once after durable claim. Return only after confirmed accounting.

        The transport returns (value, charge, verified_receipt_sha256). A
        successful reply also proves dispatch when no earlier ack was available.
        An exception, including uncertain transport, never permits retry.
        """
        self.claim(slot, kind, request, body, approval, hold)
        try:
            value, charge, receipt = invoke()
            self.complete(approval, charge, receipt)
            return value
        except BaseException:
            self.stopped = True
            raise

    def close(self, slot, exit_code, cleanup_sha256, evidence_sha256):
        """Only after independent verification, including nonzero valid failures."""
        self._post('close', slot=slot, plan=self.plan, exit=exit_code,
                   cleanup=cleanup_sha256, evidence=evidence_sha256)

    def cancel(self):
        self._post('cancel', plan=self.plan)

    def reconcile(self, receipt_sha256, charged):
        """Book independently matched late usage once. Never return a result."""
        require(self.stopped, 'not interrupted')
        self._post('late', claim=self.pending, receipt=receipt_sha256, charged=charged)


class Custody:
    """Control-only two-arm release gate. Fetch and audit belong to the custodian."""

    def __init__(self, decision, commitments, fetch, audit, released=0):
        self.decision = fingerprint(decision)
        self.commitments = tuple(fingerprint(h) for h in commitments)
        self.fetch, self.audit, self.released = fetch, audit, released
        self.blocked = False

    def read(self, index, decision, ledger):
        require(not self.blocked, 'release unconfirmed')
        allowed = (decision == self.decision and type(index) is int
                   and self.released == index < len(self.commitments)
                   and ledger.closed == 2 * index and not ledger.stopped and not ledger.last)
        self.blocked = True
        self.audit(dict(op='release' if allowed else 'deny', index=index, closed=ledger.closed))
        if not allowed:
            self.blocked = False
            raise ValueError('sealed')
        item = self.fetch(index)
        require(digest(item) == self.commitments[index], 'changed fixture')
        self.audit(dict(op='access', index=index, commitment=digest(item)))
        self.released += 1
        self.blocked = False
        return item


class Occupied(ValueError):
    """Only an explicit competing update or an identical existing tip."""


def git(repo, *args, data=None, stamp=None):
    env = os.environ.copy()
    if stamp:
        for who in ('AUTHOR', 'COMMITTER'):
            env[f'GIT_{who}_DATE'] = f'@{stamp} +0000'
            env[f'GIT_{who}_NAME'] = 'R58'
            env[f'GIT_{who}_EMAIL'] = 'offline@example.invalid'
    p = subprocess.run(['git', *args], input=data, cwd=repo, capture_output=True,
                       env=env, timeout=50)
    if args[0] == 'push':
        lines = [line for line in p.stdout.splitlines() if b'\t' in line]
        require(len(lines) == 1, 'unconfirmed push')
        if lines[0][:1] in (b'!', b'='):
            raise Occupied('compare-and-swap refused')
        require(lines[0][:1] in (b'*', b' '), 'unexpected update')
    require(p.returncode == 0, 'git failed ' + args[0])
    return p.stdout.decode().strip()


class Store:
    """R51 commit-tree CAS, dedicated to the public synthetic control only."""

    def __init__(self, repo, base):
        self.repo, self.base, self.tip = repo, base, ''
        self.tree = git(repo, 'rev-parse', base + '^{tree}')

    def append(self, row):
        raw = encoded(row)
        require(len(raw) <= 4096, 'oversized frame')
        commit = git(self.repo, 'commit-tree', self.tree, '-p', self.tip or self.base,
                     data=raw + b'\n', stamp=int(time.time()))
        git(self.repo, 'push', '--porcelain', '--force-with-lease=' + REF + ':' + self.tip,
            'origin', commit + ':' + REF)
        require(git(self.repo, 'ls-remote', '--refs', 'origin', REF).split() == [commit, REF],
                'storage did not confirm')
        self.tip = commit

    def recover(self):
        git(self.repo, 'fetch', '--quiet', '--no-tags', 'origin', REF)
        self.tip = git(self.repo, 'rev-parse', 'FETCH_HEAD')
        rows = []
        for line in git(self.repo, 'log', '--reverse', '--format=%H %at %s',
                        self.base + '..' + self.tip).splitlines():
            commit, stamp, row = line.split(' ', 2)
            rows.append([commit, int(stamp), json.loads(row)])
        return check_chain(self.base, self.tree, self.tip, rows), rows


def check_chain(head, tree, tip, chain):
    parent = fingerprint(head, 40)
    fingerprint(tree, 40)
    rows = []
    for commit, stamp, row in chain:
        require(type(stamp) is int and stamp > 0, 'bad time')
        who = f'R58 <offline@example.invalid> {stamp} +0000'
        body = (f'tree {tree}\nparent {parent}\nauthor {who}\ncommitter {who}\n\n'.encode()
                + encoded(row) + b'\n')
        obj = b'commit ' + str(len(body)).encode() + b'\0' + body
        require(sha1(obj).hexdigest() == commit, 'bad chain')
        parent = commit
        rows.append(row)
    require(rows and parent == tip, 'truncated chain')
    return rows


def denied(run, message):
    try:
        run()
    except ValueError as error:
        require(str(error) == message, 'unexpected rejection ' + str(error))
        return
    raise ValueError('unexpected permission')


def request(book, slot, number, kind='model', invoke=None):
    hold = 5_000_000 if kind == 'model' else 0
    body = digest(['fixture', slot, number, kind])
    permit = book.permit(slot, kind, number, body, hold)
    return book.perform(slot, kind, number, body, permit, hold, invoke or
                        (lambda: (True, hold // 2, digest(['reply', permit]))))


def custody(rows, samples):
    """The reader takes the role of a synthetic custodian on a fresh boot."""
    events = []
    book = Ledger('fixture-pairs', ['V1-M', 'V1-C', 'V2-C', 'V2-M'], events.append)
    decision = digest(['fixture-only', rows])
    commitments = [digest(item) for item in samples]
    fetched = []

    def fetch(index):
        fetched.append(index)
        return samples[index]

    def read(index):
        return vault.read(index, decision, book)

    vault = Custody(decision, commitments, fetch, events.append)
    denied(lambda: vault.read(0, None, book), 'sealed')
    denied(lambda: vault.read(0, digest('old'), book), 'sealed')
    denied(lambda: read(1), 'sealed')
    for index in range(2):
        item = read(index)
        denied(lambda: read(index), 'sealed')
        for arm in range(2):
            slot = book.order[book.closed]
            request(book, slot, 1)
            book.close(slot, arm, digest(['clean', slot]), digest([item, slot]))
            if index == arm == 0:
                denied(lambda: read(1), 'sealed')
    vault = Custody(decision, commitments, fetch, events.append, vault.released)
    denied(lambda: read(1), 'sealed')
    require(fetched == [0, 1], 'unauthorized fetch')
    return events


ORDER = ['D1-M', 'D1-C', 'D2-M']
SAMPLES = ['synthetic item A', 'synthetic item B']


def scenario(origin, machine, role, append, effect):
    """Only an acknowledged first claim reaches the synthetic receiver."""
    def persist(row):
        if row['n'] == 1:
            row = dict(origin=origin, producer=machine, role=role, claim=row)
        append(row)

    book = Ledger('control-' + digest(origin), ORDER, persist)
    for slot, operations, code in [('D1-M', ['model', 'action', 'model'], 1),
                                   ('D1-C', ['model'], 0)]:
        for number, kind in enumerate(operations, 1):
            def invoke():
                token = book.pending
                effect(token, kind)
                return True, book.held // 2, digest(['reply', token])

            request(book, slot, number, kind, invoke)
        book.close(slot, code, digest(['clean', slot]), digest(['verified', slot, code]))

    def interrupted():
        effect(book.pending, 'model')
        book.mark_sent()
        raise InterruptedError('receiver unavailable')

    try:
        request(book, 'D2-M', 1, invoke=interrupted)
    except InterruptedError as error:
        require(str(error) == 'receiver unavailable', 'unexpected interruption')
    require(book.held == 5_000_000 and book.spent == 7_500_000, 'lost reservation')


def receiver(folder):
    def write(token, kind):
        with (folder / token).open('xb') as stream:
            stream.write(kind.encode())
            stream.flush()
            os.fsync(stream.fileno())
    return write


def produce(repo, origin, role, boot):
    store = Store(repo, origin['head'])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        try:
            scenario(origin, boot, role, store.append, receiver(folder))
        except Occupied:
            require(not store.tip and not any(folder.iterdir()), 'competing late update')
            rows, chain = store.recover()
            winner = rows[0]
            require(winner['origin'] == origin and winner['producer'] != boot
                    and winner['role'] != role and winner['claim']['slot'] == ORDER[0],
                    'unconfirmed competitor')
            return 'denied-' + boot + '-' + chain[0][0]
        receipts = {p.name: p.read_text() for p in folder.iterdir()}
        store.append(dict(op='audit', receipts=receipts, samples=SAMPLES))
    return store.tip


def recovery(origin, rows):
    """Recompute state from the authenticated prefix without a live writer."""
    records = [rows[0]['claim'], *rows[1:-1]]
    writes = []
    book = Ledger('control-' + digest(origin), ORDER, writes.append, records)
    require(book.closed == 2 and book.stopped and book.held == 5_000_000
            and book.spent == 7_500_000, 'incorrect accounting')
    replay = 0
    for row in records:
        if row['op'] == 'claim':
            denied(lambda: request(book, row['slot'], row['request'], row['kind']), 'stopped')
            replay += 1
    require(not writes, 'replay reached writer')
    prefix = records[:max(i + 1 for i, row in enumerate(records) if row['op'] == 'close')]
    return dict(spent=book.spent, held=book.held, replay=replay,
                access=custody(prefix, rows[-1]['samples']))


def verify(data):
    """Rehash every Git object and check the complete fixed control transcript."""
    origin, boot, reader = data['origin'], data['producer'], data['reader']
    role = data['role']
    require(role in ('produce', 'compete') and origin['attempt'] == 1
            and origin['ref'] == BRANCH and origin['repository'] in (REPO, 'local')
            and re.fullmatch('[1-9][0-9]{0,19}', origin['run']), 'wrong control origin')
    require(len({fingerprint(boot), fingerprint(reader), fingerprint(data['loser'])}) == 3,
            'reused control identity')
    rows = check_chain(origin['head'], data['tree'], data['tip'], data['chain'])
    require(data['race_head'] == data['chain'][0][0], 'wrong contested claim')
    expected, receipts = [], {}
    scenario(origin, boot, role, expected.append,
             lambda token, kind: receipts.update({token: kind}))
    expected.append(dict(op='audit', receipts=receipts, samples=SAMPLES))
    require(encoded(rows) == encoded(expected), 'unexpected control transcript')
    require(encoded(data['report']) == encoded(recovery(origin, rows)), 'wrong replay evidence')


def inspect(repo, origin, reader, outputs):
    store = Store(repo, origin['head'])
    rows, chain = store.recover()
    role = rows[0]['role']
    require(outputs[role] == store.tip, 'unexpected control tip')
    other = 'compete' if role == 'produce' else 'produce'
    status, loser, race_head = outputs[other].split('-')
    require(status == 'denied' and race_head == chain[0][0], 'wrong contention result')
    data = dict(origin=origin, reader=reader, producer=rows[0]['producer'], role=role,
                loser=loser, race_head=race_head, tip=store.tip, tree=store.tree,
                chain=chain, report=recovery(origin, rows))
    verify(data)
    return data


def control():
    require(os.geteuid() != 0, 'unprivileged only')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        git(root, 'init', '-q', '--bare', 'store')
        git(root, 'init', '-q', 'source')
        git(root / 'source', 'commit', '-q', '--allow-empty', '-m', 'fixture', stamp=1700000000)
        head = git(root / 'source', 'rev-parse', 'HEAD')
        origin = dict(head=head, ref=BRANCH, run='1', attempt=1, repository='local')
        roles = ['produce', 'compete']
        for role in [*roles, 'reader']:
            git(root, 'clone', '-q', str(root / 'source'), role)
            git(root / role, 'remote', 'set-url', 'origin', str(root / 'store'))
        with ThreadPoolExecutor(2) as pool:
            outputs = dict(zip(roles, pool.map(
                lambda role: produce(root / role, origin, role, digest(role)), roles), strict=True))
        return inspect(root / 'reader', origin, digest('reader'), outputs)


def hosted(mode, target=None):
    env = os.environ
    required = dict(GITHUB_REPOSITORY=REPO, GITHUB_ACTOR='husleng24', GITHUB_REF=BRANCH,
                    GITHUB_RUN_ATTEMPT='1', GITHUB_EVENT_NAME='push', REF_CREATED='true',
                    REPOSITORY_VISIBILITY='public', RUNNER_ENVIRONMENT='github-hosted',
                    R58_RACE='true')
    require(os.geteuid() != 0 and all(env.get(k) == v for k, v in required.items())
            and re.fullmatch('[1-9][0-9]{0,19}', env['GITHUB_RUN_ID']), 'wrong control job')
    repo = Path.cwd()
    head = fingerprint(env['GITHUB_SHA'], 40)
    require(git(repo, 'rev-parse', 'HEAD') == head and
            all(git(repo, 'remote', 'get-url', *flags, 'origin').removesuffix('.git')
                == 'https://github.com/' + REPO for flags in ((), ('--push',))),
            'unexpected checkout')
    origin = dict(repository=REPO, ref=BRANCH, head=head, run=env['GITHUB_RUN_ID'], attempt=1)
    boot = sha256(encoded(origin) + Path('/proc/sys/kernel/random/boot_id').read_bytes()).hexdigest()
    if mode in ('produce', 'compete') and target is None:
        print(produce(repo, origin, mode, boot))
    else:
        require(mode == 'inspect' and target, 'wrong mode')
        data = inspect(repo, origin, boot, dict(produce=env['EXPECTED'], compete=env['COMPETITOR']))
        with Path(target).open('xb') as out:
            out.write(encoded(data) + b'\n')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        print(encoded(control()).decode())
    else:
        hosted(*sys.argv[1:])
