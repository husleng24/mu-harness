"""Read-only R67–R71 evidence replay, registration and task release gates."""
from pathlib import Path

from verify_goal import (canonical, check_time, fingerprint, integer, object_digest, parse,
                         require, sha)
from . import cases
from .verify_evidence import (CALIBRATION_PROOFS, calibration, charge, choose, controls, launch,
                              score, service_identity, summarize)
from .verify_plan import (ARMS, MAX_PROTOCOL_REQUESTS, artifact, freeze, plan_digest, read,
                          registration, schedule)


class Audit:
    """Only advance on a fully checked artifact. A phase seal never authorizes a retry."""

    def __init__(self, root):
        self.root = root
        raw = read(root / 'manifest.json')
        self.manifest_hash = sha(raw)
        self.m = parse(raw)
        self.authorized = registration(root, self.m)
        self.book = dict(approval=self.m['policy'], units=0, requests=set())
        self.checks, self.scores, self.versions, self.calibrations = {}, {}, {}, {}
        self.history, self.prefix, self.attempts = [], [], []
        self.remaining = list(schedule())
        self.elapsed = self.tried = self.frozen = self.replacements = self.control_requests = 0
        self.protocols = 0
        self.unverified = set()
        self.selected = self.stage = None
        self.stamps = set()
        self.blocked = False

    def _advance(self):
        if self.remaining and self.remaining[0] in ARMS and self.frozen < len(self.m['revisions']):
            revision = self.m['revisions'][self.frozen]
            if integer(revision['records']) > len(self.prefix):
                return  # Optional protocol controls may precede this freeze.
            self.stage = self.remaining.pop(0)
            self.elapsed = freeze(self.m, revision, self.stage, self.prefix,
                                  max(self.elapsed, self.authorized), self.versions, self.selected)
            if self.stage == 'V':
                control = self.checks['R70']
                require(control['candidate_sha256'] == object_digest(self.versions['C'])
                        and control['hypothesis_sha256'] == revision['prediction']['hypothesis_sha256'],
                        'candidate changed after review')
            self.frozen += 1
        self.blocked = False
        # A protocol renewal does not consume a second amendment or move the
        # pending position. Only the original fault can bind its replacement.
        if self.tried and not self.prefix[-1]['id'].startswith('protocol-'):
            if self.replacements == len(self.m['replacements']):
                self.blocked = True
                return
            amendment = self.m['replacements'][self.replacements]
            require(amendment['position'] == self.remaining[0]
                    and integer(amendment['trial']) == self.tried + 1 == 2
                    and amendment['prior_sha256'] == self.prefix[-1]['sha256']
                    and amendment['plan_sha256'] == self.m['plan_sha256']
                    and integer(amendment['at_ms']) >= self.elapsed, 'unmatched replacement')
            for key in ('grant_sha256', 'repair_sha256', 'preflight_sha256'):
                fingerprint(amendment[key])
            self.elapsed = amendment['at_ms']
            self.replacements += 1

    def _trial(self, position, row):
        require(not self.unverified, 'unverified service model')
        slot, arm = position.split('/')
        trial = integer(row['trial'], 1)
        require(row['position'] == position and trial == self.tried + 1
                and row['plan_sha256'] == self.m['plan_sha256'],
                'unexpected position or trial')
        admission = launch(row, self.m, self.versions[arm], self.checks['cal-'+slot])
        for field in ('workspace_sha256', 'channel_sha256'):
            if field in row:
                require(row[field] not in self.stamps, 'reused workspace or channel')
                self.stamps.add(row[field])
        charge(row, self.m, self.book)
        service_identity(self, row)
        invalid = row['status'] == 'external_fault'
        item = dict(position=position, trial=trial, units=row['units'], requests=len(row['meter']),
                    elapsed_ms=row['ended_ms'] - row['started_ms'], invalid=invalid)
        if invalid:
            proof = parse(artifact(self.root, row['id'] + '-fault.json', row['fault_sha256']))
            require(proof['independent'] is True and proof['id'] == row['id']
                    and proof['meter_sha256'] == row['meter_sha256'] and proof['effects_reconciled'] is True
                    and proof['cause'] in ('service', 'runner', 'transport') and row['success'] is None,
                    'invalid external fault')
            fingerprint(proof['review_sha256'])
            self.tried = trial
        else:
            require(row['status'] == 'valid' and (row['terminal'] == 'timeout'
                    or item['elapsed_ms'] <= self.m['policy']['max_ms']), 'unexpected trial outcome')
            level = self.m['tasks'][slot]['level']
            item.update(score(self.root, row, self.calibrations[slot], level, admission))
            self.scores[position] = item
            if self.stage == 'V':
                self.selected = choose(self.scores, self.checks['R70'], self.m['revisions'][1]['prediction'])
            self.tried = 0
        self.attempts.append(item)
        return position, trial, invalid

    def allow_protocol(self, name, *, endpoint=None, started_ms=None):
        require(self.remaining and not self.blocked and self.authorized is not None
                and self.control_requests < MAX_PROTOCOL_REQUESTS
                and name == f'protocol-{self.protocols + 1:02d}', 'protocol control unavailable')
        if self.tried:
            expected = 'responses' if self.remaining[0].endswith('/Codex') else 'chat'
            require(self.tried == 1 and endpoint == expected, 'wrong replacement endpoint')
            at = integer(started_ms, self.elapsed)
            policy = self.m['policy']
            end = check_time(policy, at, at)
            prior = next(row['meter'][0] for key, row in reversed(self.checks.items())
                         if key.startswith('protocol-') and row['meter'][0]['protocol'] == endpoint)
            require(endpoint in self.unverified or
                    check_time(policy, prior['settled_ms'], prior['settled_ms']) < end,
                    'replacement identity still current')

    def allow_dispatch(self, name, trial, *, endpoint=None, started_ms=None):
        """Check the public release order. A private reservation is still mandatory."""
        require(self.authorized is not None and self.m['revoked_ms'] is None,
                'case release not authorized')
        if name.startswith('protocol-'):
            self.allow_protocol(name, endpoint=endpoint, started_ms=started_ms)
            require(integer(trial) == 1, 'no protocol retries')
            return
        require(not self.unverified, 'unverified service model')
        require(self.remaining and self.remaining[0] == name and not self.blocked
                and integer(trial, 1) == self.tried + 1, 'case release not authorized')
        if name.startswith('R71-'):
            require(self.control_requests < MAX_PROTOCOL_REQUESTS, 'protocol control ceiling')
        else:
            require(name in self.m['order'], 'not a metered position')

    def _accept(self, pin):
        # R68 runs independently of Linux guest provisioning.
        if pin['id'] == 'R68' and 'R68' in self.remaining:
            self.remaining.remove('R68')
            self.remaining.insert(0, 'R68')
        protocol = pin['id'].startswith('protocol-')
        require(self.remaining and not self.blocked and (protocol or self.remaining[0] not in ARMS),
                'unexpected record, missing phase or unauthorized replacement')
        position = f'protocol-{self.protocols + 1:02d}' if protocol else self.remaining[0]
        formal = '/' in position
        name = position.replace('/', '-') + '-' + str(self.tried + 1) if formal else position
        require(set(pin) == {'id', 'sha256'} and pin['id'] == name, 'expected ' + name)
        row = parse(artifact(self.root, name + '.json', pin['sha256']))
        require(row['id'] == name and row['pending'] == [], 'unresolved effect or wrong identity')
        if protocol:
            self.allow_protocol(name, endpoint=row['meter'][0]['protocol'], started_ms=row['started_ms'])
            self.protocols += 1
        self.elapsed = integer(row['ended_ms'], integer(row['started_ms'], max(1, self.elapsed)))
        if self.stage:
            require(row['phase_sha256'] == self.m['revisions'][self.frozen - 1]['sha256'],
                    'evidence under another phase')
        if formal:
            identity, trial, invalid = self._trial(position, row)
        else:
            log = controls(self.root, row, self.versions, self.history, self.scores)
            if name == 'R70' and 'local' in self.m['policy']:
                from . import local_candidate
                # Check the build before appending the immutable review. V must
                # then freeze this exact candidate and the reviewed hypothesis.
                local_candidate.verify(self.root, self.m['policy'], self.versions['B'], row)
            if name.startswith('R71-'):
                from . import phase_controls
                service_identity(self, row)
                phase_controls.replay(self, row, log)
            if name.startswith('cal-'):
                self.calibrations[name[4:]] = calibration(row, self.m)
                if 'local' in self.m['policy']:
                    for field in CALIBRATION_PROOFS:
                        require(row[field] not in self.stamps, 'reused local calibration proof')
                        self.stamps.add(row[field])
            if row.get('meter') or protocol:
                require((protocol or name.startswith('R71-'))
                        and row['started_ms'] >= self.authorized
                        and row['plan_sha256'] == self.m['plan_sha256'], 'unexpected paid control')
                charge(row, self.m, self.book)
                if protocol:
                    for event in row['meter']:
                        if row.get('status') == 'identity_unconfirmed':
                            self.unverified.add(event['protocol'])
                        elif event.get('model_identity') in ('version', 'mapped'):
                            self.unverified.discard(event['protocol'])
                self.control_requests += len(row['meter'])
                require(self.control_requests <= MAX_PROTOCOL_REQUESTS, 'protocol control ceiling')
            else:
                require(row['source'] == 'offline' and not integer(row['units'])
                        and row.get('meter', []) == [], 'missing control accounting')
            self.checks[name] = row
            identity, trial, invalid = name, 1, False
        if row.get('meter'):
            self.history.append((identity, trial, pin['sha256'], invalid, row['meter_sha256']))
        self.prefix.append(pin)
        if not invalid and not protocol:
            self.remaining.pop(0)

    def replay(self):
        self._advance()
        path = self.root / 'results.jsonl'
        self.records = read(path) if path.exists() else b''
        for line in self.records.splitlines():
            self._accept(parse(line))
            self._advance()
        require(self.frozen == len(self.m['revisions']) and self.replacements == len(self.m['replacements']),
                'premature phase or replacement')
        self.m['calibrations'] = self.calibrations
        return self

    def report(self):
        tasks = self.m['tasks'] or {slot: dict(level=value) for slot, value in cases.levels().items()}
        first = {row['position']: row for row in self.attempts if row['trial'] == 1 and not row['invalid']}
        product = None
        if len(self.scores) == len(self.m['order']):
            wins = [slot for slot in cases.levels() if slot.startswith('T')
                    and self.scores[slot + '/F']['success']]
            product = (sum(tasks[k]['level'] == 'L1' for k in wins) >= 4
                       and any(tasks[k]['level'] in ('L3', 'L4')
                               and self.scores[k + '/F']['multiple'] for k in wins))
        policy = self.m['policy']
        units = self.book['units']
        summary = dict(attempts=self.attempts, valid=len(self.scores), selected=self.selected,
                       first_only=summarize(first, self.m['order'], tasks,
                                            [r for r in self.attempts if r['trial'] == 1]),
                       with_replacements=summarize(self.scores, self.m['order'], tasks, self.attempts),
                       control_requests=self.control_requests,
                       control_units=units - sum(r['units'] for r in self.attempts),
                       requests=len(self.book['requests']), total_units=units,
                       remaining_units=policy['total_units'] - units if policy else 0,
                       manifest_sha256=self.manifest_hash,
                       results_sha256=sha(self.records), product_met=product)
        missing = list(self.remaining)
        if self.unverified:
            missing.insert(0, 'unverified service model: '+','.join(sorted(self.unverified)))
        if self.blocked:
            missing.insert(0, 'replacement authorization')
        if self.authorized is None:
            missing.insert(0, 'plan registration and authorization binding')
        for name in ('results.jsonl', 'summary.json', 'report.md', 'progress.md'):
            path = self.root / name
            if not path.exists() or not (raw := read(path).strip()):
                missing.append(name)
            elif name == 'summary.json':
                require(canonical(parse(raw)) == canonical(summary), 'reported summary drift')
        return dict(status='WAITING' if missing else 'PASS', missing=missing, summary=summary)


def _audit(root):
    try:
        return Audit(Path(root)).replay()
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError('invalid or incomplete evidence') from exc


def verify(root):
    """Recompute public evidence. Missing results remain distinct from failed trials."""
    return _audit(root).report()


def accounting(root):
    """Return the manifest and paid closure sequence for a separate private journal audit."""
    review = _audit(root)
    return review.m, review.history


def _release(root, name, trial):
    review = _audit(root)
    require(review.remaining and review.remaining[0] == name and not review.blocked
            and review.m['revoked_ms'] is None and review.authorized is not None
            and integer(trial, 1) == review.tried + 1, 'case release not authorized')
    return review.m


def next_calibration(root, slot):
    """Open only the next blinded grader input. No permission to dispatch a model."""
    require(slot in cases.levels(), 'invalid calibration slot')
    return _release(root, 'cal-' + slot, 1)


def next_position(root, position, trial=1):
    """Release one client input. The caller must still check time, balance and revocation."""
    require(position in cases.order(), 'invalid trial position')
    review = _audit(root)
    review.allow_dispatch(position, trial)
    return review.m


def next_protocol(root, position, *, endpoint=None, started_ms=None):
    """Check a separately metered synthetic protocol probe, never a formal attempt."""
    review = _audit(root)
    require(position.startswith('protocol-'), 'invalid protocol position')
    review.allow_dispatch(position, 1, endpoint=endpoint, started_ms=started_ms)
    return review.m
