"""Durable, serialized request accounting for the trusted caller. No model I/O."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_goal as v

CONTROLS = {group+'/'+name for group, items in v.CONTROLS.items() for name in items}
LIMIT = (1 << 63) - 1


def database(folder):
    folder = Path(folder)
    info = folder.lstat()
    v.require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0,
              'private local directory required')
    return folder.resolve() / 'requests.sqlite3'


def create(folder, manifest):
    """Initialize once. Never reinitialize an existing file, including on error."""
    book = Journal(folder, manifest)
    descriptor = os.open(book.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with book.transaction(initial=True) as db:
        db.execute('CREATE TABLE plan(digest TEXT NOT NULL)')
        db.execute('INSERT INTO plan VALUES (?)', (book.plan,))
        db.execute('''CREATE TABLE attempts (
            position TEXT, trial INTEGER, started_ms INTEGER, artifact TEXT, invalid INTEGER,
            PRIMARY KEY(position, trial))''')
        db.execute('''CREATE TABLE requests (
            id TEXT PRIMARY KEY, position TEXT, trial INTEGER, reserved INTEGER,
            max_input INTEGER, max_output INTEGER, charged INTEGER, event TEXT, reserved_ms INTEGER)''')
    return book


class Journal:
    """One protected SQLite file for a whole study. Only one in-flight dispatch."""

    def __init__(self, folder, manifest):
        v.registration(manifest, [])
        self.plan = manifest['plan_sha256']
        v.require(self.plan and manifest['policy'], 'unfrozen policy')
        self.path = database(folder)
        self.policy = v.parse(v.canonical(manifest['policy']))
        self._policy_digest = v.object_digest(self.policy)
        v.require(self.policy['total_units'] <= LIMIT, 'unsupported accounting range')
        self.revisions = {}
        for item in manifest['amendments']:
            key = item['position']
            v.require(key in v.ORDER and key not in self.revisions and item['plan_sha256'] == self.plan,
                      'invalid amendment')
            v.fingerprint(item['authorization_sha256'])
            v.fingerprint(item['original_sha256'])
            self.revisions[key] = item['original_sha256']

    @contextmanager
    def transaction(self, initial=False):
        v.require(v.object_digest(self.policy) == self._policy_digest, 'changed policy')
        info = self.path.lstat()
        v.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                  and info.st_mode & 0o077 == 0 and info.st_nlink == 1, 'unsafe journal')
        db = sqlite3.connect(self.path.as_uri()+'?mode=rw', uri=True, isolation_level=None)
        try:
            db.execute('PRAGMA fullfsync=ON')
            db.execute('PRAGMA synchronous=EXTRA')
            db.execute('BEGIN IMMEDIATE')
            if not initial:
                v.require(db.execute('SELECT digest FROM plan').fetchall() == [(self.plan,)],
                          'journal plan changed')
            yield db
            db.commit()
        finally:
            db.close()  # SQLite rolls back an unfinished transaction.

    def _balance(self, db):
        rows = db.execute('SELECT id,reserved FROM requests WHERE charged IS NULL').fetchall()
        v.require(len(rows) <= 1, 'inconsistent pending requests')
        pending, held = rows[0] if rows else (None, 0)
        charged, = db.execute('SELECT COALESCE(SUM(charged),0) FROM requests').fetchone()
        remaining = self.policy['total_units'] - charged - held
        v.require(remaining >= 0, 'invalid balance')
        return dict(pending=pending, charged=charged, reserved=held, remaining=remaining)

    def status(self):
        with self.transaction() as db:
            return self._balance(db)

    def closed_history(self):
        """Reconcile all prior closures in one snapshot before starting a new attempt."""
        with self.transaction() as db:
            return self._history(db)

    def _history(self, db):
        history = []
        ledger = dict(units=0, requests=set())
        balance = self._balance(db)
        v.require(balance['pending'] is None, 'unsettled request')
        attempts = db.execute('SELECT position,trial,artifact,invalid FROM attempts ORDER BY rowid')
        for position, trial, digest, invalid in attempts:
            v.require(digest is not None and invalid in (0, 1), 'open attempt')
            v.fingerprint(digest)
            rows = db.execute('''SELECT id,reserved,charged,event FROM requests
                                 WHERE position=? AND trial=? ORDER BY rowid''', (position, trial))
            events = []
            for rid, held, charged, raw in rows:
                event = v.parse(raw)
                v.require((event['id'], event['reserved'], event['charged']) == (rid, held, charged),
                          'journal event drift')
                events.append(event)
            v.account(events, self.policy, ledger)
            history.append((position, trial, digest, bool(invalid), v.meter_digest(events)))
        count, = db.execute('SELECT COUNT(*) FROM requests').fetchone()
        v.require(ledger['units'] == balance['charged'] and len(ledger['requests']) == count,
                  'unmatched accounting history')
        return history

    def close_reviewed(self, reviewed):
        """Commit the last closure only if every settlement matches the complete audit."""
        v.require(reviewed, 'missing reviewed attempt')
        position, trial, digest, invalid, _ = reviewed[-1]
        with self.transaction() as db:
            self._finish(db, position, digest, trial, invalid)
            v.require(self._history(db) == reviewed, 'different reviewed history')

    def _open(self, db, position, trial, now):
        v.require(position in v.ORDER or position in CONTROLS, 'unknown assignment')
        key = (position, trial)
        v.integer(trial, 1)
        active = db.execute('SELECT position,trial,started_ms FROM attempts WHERE artifact IS NULL').fetchall()
        if active:
            v.require(len(active) == 1 and active[0][:2] == key, 'finish prior attempt first')
            v.require(0 <= now-active[0][2] < self.policy['max_ms'], 'attempt deadline')
            return active[0][2]
        previous = db.execute('SELECT artifact,invalid FROM attempts WHERE position=? ORDER BY trial',
                              (position,)).fetchall()
        if trial == 1:
            v.require(not previous, 'no retry')
            if position in v.ORDER:
                complete = {key for key, in db.execute('SELECT position FROM attempts WHERE invalid=0')}
                v.require(set(v.ORDER[:v.ORDER.index(position)]) <= complete, 'out of order')
        else:
            v.require(trial == 2 and position in self.revisions
                      and previous == [(self.revisions[position], 1)], 'unapproved replacement')
        db.execute('INSERT INTO attempts VALUES (?,?,?,NULL,NULL)', (*key, now))
        return now

    def reserve(self, position, request_id, max_input, max_output, *, trial=1, deadline_ms=None):
        """Return held units only after COMMIT. Bounds must be enforced by the transport.

        Meter supplies the absolute UTC request deadline in milliseconds. Bind it
        to this attempt's original start inside the same transaction as the hold.
        """
        v.label(request_id)
        held = v.reservation(self.policy, max_input, max_output)
        v.require(max_input <= LIMIT and max_output <= LIMIT, 'unsupported token bound')
        with self.transaction() as db:
            balance = self._balance(db)
            v.require(balance['pending'] is None, 'unreconciled request')
            v.require(held <= balance['remaining'], 'study budget')
            v.require(not db.execute('SELECT 1 FROM requests WHERE id=?', (request_id,)).fetchone(),
                      'duplicate request id')
            now = time.time_ns() // 1_000_000
            if 'window' in self.policy:
                v.check_time(self.policy, now, now)
                last = db.execute('SELECT event FROM requests ORDER BY rowid DESC LIMIT 1').fetchone()
                v.require(not last or now >= v.parse(last[0])['settled_ms'], 'clock moved backwards')
            started = self._open(db, position, trial, now)
            if deadline_ms is not None:
                cutoff = started + self.policy['max_ms']
                if 'window' in self.policy:
                    cutoff = min(cutoff, self.policy['window']['end_ms'])
                v.require(now < v.integer(deadline_ms, 1) <= cutoff, 'request outside attempt deadline')
            count, spent = db.execute('''SELECT COUNT(*), COALESCE(SUM(charged),0) FROM requests
                                         WHERE position=? AND trial=?''', (position, trial)).fetchone()
            v.require(count < self.policy['max_requests'] and spent+held <= self.policy['trial_units'],
                      'attempt budget')
            db.execute('INSERT INTO requests(id,position,trial,reserved,max_input,max_output) VALUES (?,?,?,?,?,?)',
                       (request_id, position, trial, held, max_input, max_output))
            if 'window' in self.policy:
                db.execute('UPDATE requests SET reserved_ms=? WHERE id=?', (now, request_id))
        if 'window' in self.policy:
            # A durable write can straddle the deadline. Do not return a permit
            # for such a request or silently erase its pending reservation.
            v.check_time(self.policy, now, time.time_ns() // 1_000_000)
        return held

    def reconcile(self, request_id, *, input, hit, miss, output, charged, model):
        """Settle exactly once. Bad or unavailable usage leaves the original hold intact."""
        with self.transaction() as db:
            row = db.execute('''SELECT reserved,max_input,max_output FROM requests
                                WHERE id=? AND charged IS NULL''', (request_id,)).fetchone()
            v.require(row and input <= row[1] and output <= row[2], 'unknown request or exceeded maximum')
            event = dict(id=request_id, input=input, hit=hit, miss=miss, output=output,
                         charged=charged, model=model, reserved=row[0], settled=True)
            if 'window' in self.policy:
                reserved_ms, = db.execute('SELECT reserved_ms FROM requests WHERE id=?', (request_id,)).fetchone()
                event.update(max_input=row[1], max_output=row[2], reserved_ms=reserved_ms,
                             settled_ms=time.time_ns() // 1_000_000)
            v.account([event], self.policy, dict(units=0, requests=set()))
            db.execute('UPDATE requests SET charged=?,event=? WHERE id=?',
                       (charged, v.canonical(event), request_id))
        return event

    def events(self, position, *, trial=1):
        """Return accounting fields for the verifier in dispatch order; never omit a pending row."""
        with self.transaction() as db:
            rows = db.execute('SELECT event FROM requests WHERE position=? AND trial=? ORDER BY rowid',
                              (position, trial)).fetchall()
            v.require(all(event is not None for event, in rows), 'pending request')
            return [v.parse(event) for event, in rows]

    def finish(self, position, artifact_sha256, *, trial=1, invalid=False):
        """Close with the reviewed evidence digest. A regular failure also closes the attempt."""
        with self.transaction() as db:
            self._finish(db, position, artifact_sha256, trial, invalid)

    def _finish(self, db, position, artifact_sha256, trial, invalid):
        v.fingerprint(artifact_sha256)
        v.require(type(invalid) is bool and (not invalid or position in v.ORDER), 'invalid closure')
        v.require(self._balance(db)['pending'] is None, 'unreconciled request')
        changed = db.execute('''UPDATE attempts SET artifact=?,invalid=?
                                WHERE position=? AND trial=? AND artifact IS NULL''',
                             (artifact_sha256, invalid, position, v.integer(trial, 1)))
        v.require(changed.rowcount == 1, 'unknown or closed attempt')
