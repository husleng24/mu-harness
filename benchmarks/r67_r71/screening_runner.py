"""One independently authorized Mac calibration job. No account, model or implicit publisher."""
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import time

from verify_goal import canonical, integer, object_digest, parse, sha
from . import cases, cases_assets, cases_demo, cases_registration as registration, cases_screen
from . import hosted, link, record, verify, verify_plan
from .cases import _digest, _encode, _hash, _read, _read_bytes, _require, _unique
from .cases_registration import _directory, _store


# Selection order and metadata published before the first preflight.
QUEUES = (
    ('2004fbf4b2c3ef665b79248e46570c1763802511c968f0235c1d977060e91175',
     '63bf989bfb3d7355be31e72f7210836dc5aa75cc5935a46da0f69410986ee97a'),
    ('7abfca4d84ac8430c19a82761d5789969c7d745ab6b28e86c4c2dae5a4ef067b',
     '336bade75b6eb705cb2b3677c86270c3e59f3f7dbe59dafd5ab9b7e46b967798'),
    ('3106557d4edb2aa73530990a562e76c335945807516687241a140bd23bda3f6f',
     'bb88d337554739a7bc4cca24313a811079a0d47bc7c18ee6134747c8917ba0da'),
)
SYNTHETIC = '49875837e943ecaacb7e32b4a48709018454b292caa075031a675bf915d42aca'


def _now():
    return time.time_ns() // 1000000


def _input(key, pins):
    return dict(key=key, pins={k: pins[k] for k in cases.ARTIFACTS + cases.COUNTS})


def _checked(path, digest, limit=cases.POOL_LIMIT):
    raw = _read_bytes(path, limit)
    _require(sha(raw) == digest, 'calibration input drift')
    return raw


def _check_calibration_platform(manifest, platform):
    local = manifest['policy'].get('local')
    expected = None if local is None else {k: local[k] for k in ('commit', 'platform_sha256')}
    _require(platform == expected, 'unregistered calibration platform')


def _local_rows(folder, intent, launch, result):
    """Only the controller that observed worker teardown writes received."""
    platform = intent['platform']
    _require(set(platform) == {'commit', 'platform_sha256'} and _hash(platform['platform_sha256'])
             and platform['commit'] == launch['commit'] and _hash(intent['nonce'])
             and launch['run'] == 'local-'+_digest(intent)
             and set(result) == {'launch_sha256', 'receipts_sha256', 'ended_ms'}
             and result['launch_sha256'] == _digest(launch)
             and len(result['receipts_sha256']) == len(intent['items']), 'unmatched local launch')
    rows = []
    for i, digest in enumerate(result['receipts_sha256']):
        packet = _read_bytes(folder/f'observed-{i}', 4096)
        row = parse(packet)
        _require(packet == _encode(row) and sha(packet) == digest, 'unmatched local transcript')
        rows.append(row)
    return rows


def _job(folder, *, confirm=False):
    """Recover only received bytes. Never launch or resend when auditing a job."""
    _directory(folder)
    intent, launch, result = [_read(folder/name, cases.SEAL_LIMIT)
                              for name in ('intent', 'launch', 'received')]
    items, platform = intent['items'], intent.get('platform')
    run = launch['run']
    _require(re.fullmatch('[0-9a-f]{40}', launch['commit'])
             and launch['intent_sha256'] == _digest(intent) and 1 <= len(items) <= 36
             and (intent['name'] == 'batch' or len(items) == 1)
             and all(_hash(i['key']) for i in items) and len({i['key'] for i in items}) == len(items),
             'unmatched calibration launch')
    start = integer(intent['started_ms'], 1)
    if platform is None:
        end = None
        proof, rows = result['proof'], result['rows']
        _require(re.fullmatch('[1-9][0-9]{0,19}', run) and len(rows) == len(items)
                 and proof['run'] == run and proof['tls'] == 'TLSv1.3' and integer(proof['exchanges'], 1)
                 and all(_hash(proof[k]) for k in ('client_sha256', 'server_sha256', 'transcript_sha256'))
                 and proof['client_sha256'] != proof['server_sha256'], 'unmatched calibration transcript')
    else:
        rows = _local_rows(folder, intent, launch, result)
        end = integer(result['ended_ms'], start)
    events = [cases_screen._outcome(row, item['key'], item['pins'])
              for item, row in zip(items, rows, strict=True)]
    closure = folder/'closed'
    stamp = _digest([launch, result])
    if confirm and not os.path.lexists(closure):
        if platform is None:
            _require(hosted.confirm(run, launch['commit'], proof) is None, 'unconfirmed cleanup')
            end = _now()
        _store(closure, dict(evidence_sha256=stamp, ended_ms=end))
    completed = _read(closure, cases.SEAL_LIMIT)
    _require(completed['evidence_sha256'] == stamp
             and (platform is None or completed['ended_ms'] == end), 'closed job drift')
    proof = dict(run=run, commit=launch['commit'], started_ms=start, closure_sha256=_digest(completed),
                 ended_ms=integer(completed['ended_ms'], start), confirmed=True)
    return intent['name'], rows, events, proof, platform


class Runner:
    """A trusted controller. Publish receives only the fresh certificate pin and job count."""

    def __init__(self, root, public, private_root=None):
        self.root, self.public = Path(root), Path(public)
        self.base = Path(private_root) if private_root else Path.home()/'.mu-r67-private'/'curation'
        self.vault = self.base/'registration'/'sealed'
        self.jobs = self.base.parent/'batches'/'screening'
        self.pending = self.jobs/'pending'
        self.checked = self.base/'prechecked'

    def _demo_platform(self):
        name, rows, events, _, platform = _job(self.jobs/'demo')
        raw = _checked(self.base/'synthetic.blob', SYNTHETIC, link.BUNDLE)
        _require(name == 'demo' and events == ['eligible'] and rows[0]['bundle_sha256'] == SYNTHETIC
                 and _encode(rows[0]['pins']) == _encode(cases_demo.checked(raw)),
                 'missing successful synthetic control')
        return platform

    def _demo(self):
        """Return the verified deployment digest for local runs, None for hosted runs."""
        platform = self._demo_platform()
        return platform and platform['platform_sha256']

    def _history(self):
        """Every prior outcome, including a negative, needs its own confirmed job."""
        expected = self._demo_platform()
        verified = {}
        for folder in self.jobs.glob('batch-*'):
            name, rows, _, proof, platform = _job(folder)
            _require(name == 'batch' and folder.name == 'batch-'+proof['run'] and platform == expected,
                     'wrong batch receipt')
            for row in rows:
                key = row['bundle_sha256']
                _require(key not in verified, 'repeated candidate')
                verified[key] = row
        if os.path.lexists(self.checked):
            _directory(self.checked)
        _require({f.stem for f in self.checked.glob('*.json')} == verified.keys(),
                 'unreconciled preflight inventory')
        for key, row in verified.items():
            _require(_read_bytes(self.checked/(key+'.json'), 4096) == _encode(row), 'changed preflight')
        return verified

    def status(self):
        """Read local evidence only. Never return candidate identities or open future slots."""
        _directory(self.base)
        if os.path.lexists(self.pending):
            return dict(pending=True, received=os.path.lexists(self.pending/'received'))
        if not os.path.lexists(self.jobs/'demo'):
            return dict(pending=False, synthetic=False)
        self._demo()
        if os.path.lexists(self.vault.parent):
            return dict(pending=False, synthetic=True, sealed=True)
        self._history()
        summary, _ = cases_screen.screen(self.base, QUEUES)
        return dict(pending=False, synthetic=True, **summary)

    def local_report(self):
        """Replay closed local screening jobs without publishing candidate identifiers."""
        with record._locked(self.base):
            _require(not os.path.lexists(self.pending), 'unfinished screening')
            self._history()
            platform = self._demo_platform()
            _require(platform and _hash(platform['platform_sha256']), 'local demo required')
            jobs, counts = [], Counter()
            for folder in [self.jobs/'demo', *self.jobs.glob('batch-*')]:
                name, rows, events, proof, actual = _job(folder)
                _require(actual == platform and proof['confirmed'], 'unconfirmed deployment')
                if name == 'batch':
                    counts.update(events)
                jobs.append(dict(name=name, guest_count=len(rows), events=dict(Counter(events)),
                                 cleaned=True, closure_sha256=proof['closure_sha256'],
                                 started_ms=proof['started_ms'], ended_ms=proof['ended_ms']))
            jobs.sort(key=lambda job: (job['started_ms'], job['ended_ms']))
            _require(jobs[0]['name'] == 'demo' and all(a['ended_ms'] <= b['started_ms']
                     for a, b in zip(jobs, jobs[1:])), 'overlapping or premature screening')
            summary, _ = cases_screen.screen(self.base, QUEUES)
            _require(summary['events'] == dict(counts), 'inconsistent screening inventory')
            return dict(deployment=platform, jobs=jobs, candidate_counts=dict(counts))

    def _batch(self, limit):
        _require(integer(limit, 1) <= 36, 'invalid batch size')
        seen = self._history()
        summary, _ = cases_screen.screen(self.base, QUEUES)
        remaining = summary['missing'].copy()
        chosen = []
        for i, (order, metadata) in enumerate(QUEUES):
            prefix = '' if not i else f'reserve-{i}-'
            queue = json.loads(_checked(self.base/(prefix+'preflight.json'), order), object_pairs_hook=_unique)
            pool = parse(_checked(self.base/(prefix+'candidate_catalog.json'), metadata))['pool']
            for item, row in zip(queue, pool, strict=True):
                key, level = item['item_key'], item['level']
                if key not in seen and remaining[level] and len(chosen) < limit:
                    chosen.append(_input(key, row))
                    remaining[level] -= 1
            if chosen:
                break  # No reserve batch before reviewing results from the preceding queue.
        _require(chosen, 'no further eligible preflight dispatch')
        return chosen

    def _prepare(self, name, limit):
        if name != 'batch':
            _require(limit is None and (name == 'demo' or name in {'cal-'+s for s in cases.levels()})
                     and not os.path.lexists(self.jobs/name), 'unknown or repeated calibration')
        if name.startswith('cal-'):
            grant, raw = cases_screen.grader_input(self.root, self.vault, self.base, name[4:])
            return [_input(sha(raw), grant)]
        self._unregistered()
        if name == 'demo':
            raw = _checked(self.base/'synthetic.blob', SYNTHETIC, link.BUNDLE)
            return [_input(SYNTHETIC, cases_demo.checked(raw))]
        return self._batch(36 if limit is None else limit)

    def _reader(self, name, key):
        self._consent()
        if name.startswith('cal-'):
            _, raw = cases_screen.grader_input(self.root, self.vault, self.base, name[4:])
            _require(sha(raw) == key, 'changed formal input')
            return raw
        self._unregistered()
        path = self.base/'synthetic.blob' if name == 'demo' else self.base/'bundles'/key
        return _checked(path, key, cases_assets.PAYLOAD_LIMIT)

    def _unregistered(self):
        _require(verify._audit(self.root).authorized is None and not os.path.lexists(self.vault.parent),
                 'preflight after registration')

    def _consent(self):
        consent = parse(verify_plan.read(self.root/'consent.json'))
        _require(object_digest(consent) == record.CONSENT, 'changed consent')
        _require(not os.path.lexists(self.base.parent/'STOP')
                 and verify_plan.SERVICE_START <= _now() < verify_plan.SERVICE_END
                 and verify._audit(self.root).m['revoked_ms'] is None, 'expired or withdrawn consent')

    @contextmanager
    def _start(self, name, limit, platform):
        _directory(self.base.parent)
        _directory(self.base)
        with record._locked(self.base):
            for folder in (self.jobs.parent, self.jobs):
                folder.mkdir(mode=0o700, exist_ok=True)
                _directory(folder)
            _require(not os.path.lexists(self.pending), 'pending calibration')
            self._consent()
            if name != 'demo':
                _require(self._demo_platform() == platform, 'changed calibration platform')
            if name.startswith('cal-'):
                _check_calibration_platform(verify.next_calibration(self.root, name[4:]), platform)
            items = self._prepare(name, limit)
            self._consent()
            intent = dict(name=name, items=items, started_ms=_now())
            if platform is not None:
                intent.update(platform=platform, nonce=secrets.token_hex(32))
            self.pending.mkdir(mode=0o700)
            _store(self.pending/'intent', intent)
            yield intent

    def run_local(self, name, *, client, local, commit, platform_sha256, limit=None):
        """Use the explicitly approved local guest, with no network or fallback.

        The caller checks the executable snapshot and scope before dispatch.
        Keep partial batches for inspection but never infer cleanup from a
        receipt alone. Only normal worker exit allows later reconciliation.
        """
        from . import calibration
        _require(local is not None and re.fullmatch('[0-9a-f]{40}', commit)
                 and _hash(platform_sha256), 'expected local calibration platform')
        platform = dict(commit=commit, platform_sha256=platform_sha256)
        with self._start(name, limit, platform) as intent:
            digest = _digest(intent)
            launch = dict(run='local-'+digest, commit=commit, intent_sha256=digest)
            _store(self.pending/'launch', launch)
            receipts = []
            with calibration.worker(client, local=local) as execute:
                for i, item in enumerate(intent['items']):
                    raw = self._reader(name, item['key'])
                    self._consent()
                    packet = execute('calibrate', raw, None)
                    _require(type(packet) is bytes and 0 < len(packet) <= 4096, 'invalid guest response')
                    row = parse(packet)
                    _require(packet == _encode(row), 'noncanonical guest response')
                    _store(self.pending/f'observed-{i}', row)
                    cases_screen._outcome(row, item['key'], item['pins'])
                    receipts.append(sha(packet))
            _store(self.pending/'received', dict(launch_sha256=_digest(launch), receipts_sha256=receipts,
                                                 ended_ms=_now()))
            return self._finish()

    def run(self, name, *, publish, limit=None):
        """Start exactly one demo, batch or cal-<slot> job after external approval.

        An interruption leaves a persistent pending directory. Never retry a
        dispatch, including one that stopped before a hosted run ID was returned.
        """
        _require(callable(publish), 'expected publisher')
        with self._start(name, limit, None) as intent:
            items = intent['items']
            def approved(pin, count):
                self._consent()
                return publish(pin, count)

            opened = False

            def read(key):
                nonlocal opened
                opened = True
                return self._reader(name, key)

            with hosted.connect(self.public, len(items), approved) as (folder, run, commit):
                launch = dict(run=run, commit=commit, intent_sha256=_digest(intent))
                _store(self.pending/'launch', launch)
                readers = [lambda key=i['key']: read(key) for i in items]
                try:
                    packets, proof = link.calibrations(folder, run, readers)
                except Exception:
                    # Only a positive witness from this call can distinguish an early
                    # attachment fault from a lost response or a desktop crash.
                    if not opened and name in ('demo', 'batch'):
                        _store(self.pending/'unopened', dict(launch_sha256=_digest(launch)))
                    raise
                rows = [parse(raw) for raw in packets]
                _require(all(0 < len(raw) <= 4096 and raw == _encode(row)
                             for raw, row in zip(packets, rows, strict=True)), 'noncanonical guest response')
                _store(self.pending/'received', dict(proof=proof, rows=rows))
            return self._finish()

    def archive_unopened(self, run):
        """Manual reconciliation of one cancelled preflight. No success or retry is implied."""
        with record._locked(self.base):
            _directory(self.pending)
            intent, launch, witness = [_read(self.pending/k, cases.SEAL_LIMIT)
                                       for k in ('intent', 'launch', 'unopened')]
            _require(run == launch['run'] and re.fullmatch('[1-9][0-9]{0,19}', run)
                     and intent['name'] in ('demo', 'batch') and launch['intent_sha256'] == _digest(intent)
                     and witness == dict(launch_sha256=_digest(launch))
                     and not any(os.path.lexists(self.pending/k) for k in ('received', 'closed')),
                     'uncertain preflight')
            target = self.jobs/('aborted-'+run)
            _require(not os.path.lexists(target), 'already archived')
            hosted.confirm_aborted(run, launch['commit'])
            self.pending.rename(target)
            return dict(archived=run, released=0)

    def _finish(self):
        name, rows, events, proof, platform = _job(self.pending, confirm=True)
        if name != 'demo':
            _require(self._demo_platform() == platform, 'changed calibration platform')
        if name == 'batch':
            self.checked.mkdir(mode=0o700, exist_ok=True)
            _directory(self.checked)
            for row in rows:
                path = self.checked/(row['bundle_sha256']+'.json')
                if os.path.lexists(path):
                    _require(_read_bytes(path, 4096) == _encode(row), 'conflicting receipt')
                else:
                    _store(path, row)
            destination = self.jobs/('batch-'+proof['run'])
        else:
            _require(name == 'demo' or name in {'cal-'+s for s in cases.levels()}, 'unexpected job')
            destination = self.jobs/name
        _require(not os.path.lexists(destination), 'duplicate job')
        self.pending.rename(destination)
        _require(name == 'batch' or events == ['eligible'], 'negative calibration')
        return dict(name=name, events=dict(Counter(events)), closure_sha256=proof['closure_sha256'])

    def reconcile(self):
        """Confirm only a received job and finish private indexing. Never publish or execute."""
        _directory(self.base)
        with record._locked(self.base):
            return self._finish()

    def _calibration_job(self, manifest, slot):
        _require(slot in cases.levels() and not os.path.lexists(self.pending), 'unavailable calibration')
        expected = self._demo_platform()
        name, rows, events, proof, platform = _job(self.jobs/('cal-'+slot))
        _require(name == 'cal-'+slot and events == ['eligible'] and platform == expected,
                 'wrong formal control')
        _check_calibration_platform(manifest, platform)
        if 'local' in manifest['policy']:
            proof['platform_sha256'] = platform['platform_sha256']
        proof['receipt_sha256'] = sha(_encode(rows[0]))
        return rows[0], proof

    def calibration_files(self, slot):
        """Return the next formal (pin, files) for separate review and record.append."""
        manifest = verify.next_calibration(self.root, slot)
        data, proof = self._calibration_job(manifest, slot)
        row, log, pin = registration.calibration_record(
            self.root, self.vault, self.base, slot, _encode(data), proof)
        return pin, {row['id']+'.json': canonical(row).encode(), row['id']+'.log': log}

    def verify_calibration(self, review, slot):
        """Match the next local trial to a closed job without reopening the judge bundle.

        The caller holds the desktop lock and checks the position and live authorization.
        A missing original stops release, even if the public projection is consistent.
        """
        _require(review.root == self.root and 'local' in review.m['policy'] and slot in review.calibrations
                 and review.remaining and review.remaining[0].startswith(slot+'/'), 'wrong calibration slot')
        data, proof = self._calibration_job(review.m, slot)
        row, _, pin = registration._project_calibration(review.m, slot, data, proof)
        _require(pin in review.prefix and canonical(review.checks[row['id']]) == canonical(row),
                 'different local calibration receipt')
