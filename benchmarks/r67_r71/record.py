"""Stage and replay one reviewed public evidence change. No service, client or ledger calls."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile

from verify_goal import canonical, integer, object_digest, parse, require, sha
from . import cases, verify, verify_plan as plan

CONSENT = plan.CONSENT


def policy(scope):
    """Select only off-peak Beijing hours, independently of holidays and weekends."""
    day = 86400000
    hours = 3600000
    intervals = []
    # Beijing 18:00–09:00. Keep one continuous interval per day and avoid
    # starting a long trial between the two afternoon tariff boundaries.
    for start in range(plan.SERVICE_START//day*day, plan.SERVICE_END, day):
        left = max(plan.SERVICE_START, start+10*hours)
        right = min(plan.SERVICE_END, start+25*hours)
        if left < right:
            intervals.append(dict(start_ms=left, end_ms=right))
    deployment = {'local': scope['local']} if 'local' in scope else {}
    return dict(**plan.SERVICE, **plan.LIMITS, **deployment, max_input=1048576, max_output=393216,
                max_tokens=65536, unit_cny='0.00000001', hold_units=plan.MAX_HOLD_UNITS,
                rates=dict(hit=2, miss=100, output=400), reserve_rates=plan.PRICE_CEILING.copy(),
                scope_sha256=object_digest(scope), window=intervals)


def _store(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()


def _replace(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def _locked(root):
    # Lock the stable directory, not an inode changed by a rename.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _publish(root, before, filename, data, files):
    """Validate before publication. The index is always written after the artifacts."""
    root = Path(root)
    with _locked(root), tempfile.TemporaryDirectory() as tmp:
        require(before.manifest_hash == sha(plan.read(root/'manifest.json'))
                and before.records == plan.read(root/'results.jsonl'), 'changed evidence prefix')
        verify.verify(root)
        stage = Path(tmp)/'stage'
        shutil.copytree(root, stage, symlinks=True, ignore=shutil.ignore_patterns('summary.json'))
        for name, raw in files.items():
            require(name == Path(name).name and name not in ('', '.', '..')
                    and type(raw) is bytes and raw, 'invalid artifact')
            _store(stage/'evidence'/name, raw)
        _replace(stage/filename, data)
        report = verify.verify(stage)
        summary = _json(report['summary'])
        _store(stage/'summary.json', summary)
        verify.verify(stage)
        for name, raw in files.items():
            _store(root/'evidence'/name, raw)
        _replace(root/filename, data)
        _replace(root/'summary.json', summary)
        return verify.verify(root)


def _manifest(audit):
    result = deepcopy(audit.m)
    del result['calibrations']
    return result


def register(root, pins, scope):
    """Bind sealed commitments to the exact grant and the digest of a private scope review."""
    root = Path(root)
    audit = verify._audit(root)
    require(audit.remaining[0] == 'D' and audit.authorized is None and not audit.history,
            'registration unavailable')
    grant = plan.read(root/'consent.json')
    approval = parse(grant)
    require(object_digest(approval) == CONSENT, 'changed round consent')
    terms = policy(scope)
    window = [int(datetime.fromisoformat(t).timestamp()) * 1000 for t in approval['authorized_window_utc']]
    units = Decimal(1) / Decimal(terms['unit_cny'])
    prices = {k: Decimal(v)*units/10**6 for k, v in approval['price_ceiling_cny_per_million'].items()}
    require(approval['round'] == plan.ROUND and window == [plan.SERVICE_START, plan.SERVICE_END]
            and all(approval[k] == terms[k] for k in ('account', 'model', 'api_model', 'effort',
                                                    'max_requests', 'max_ms', 'max_replacements'))
            and approval['max_protocol_requests'] == plan.MAX_PROTOCOL_REQUESTS
            and approval['first_attempts'] == len(cases.order()) and approval['cases'] == len(cases.levels())
            and approval['total_cny'] * units == terms['total_units']
            and approval['trial_cny'] * units == terms['trial_units']
            and Decimal(approval['max_reservation_per_request_cny']) * units == terms['hold_units']
            and prices == terms['reserve_rates']
            and pins['order'] == cases.order(), 'different authorization or schedule')
    m = _manifest(audit)
    m.update(tasks=pins['tasks'], policy=terms)
    m['plan_sha256'] = plan.plan_digest(m)
    auth = dict(round=plan.ROUND, approved_ms=plan.SERVICE_START, plan_sha256=m['plan_sha256'],
                grant_sha256=sha(grant))
    data = _json(auth)
    m['authorization_sha256'] = sha(data)
    files = {'authorization.json': data}
    if 'local' in terms:
        require(scope.keys() <= {'grant', 'queues', 'demo', 'local', 'calibration', 'grader',
                                 'build_sha256', 'baseline', 'platform', 'approvals'},
                'unexpected local scope detail')
        files['local-scope.json'] = _json(scope)
    return _publish(root, audit, 'manifest.json', _json(m), files)


def freeze(root, stage, versions, at_ms, *, prediction=None):
    """Add only the next version set. The verifier decides when a phase may start."""
    audit = verify._audit(root)
    require(audit.authorized and not audit.blocked and audit.remaining[0] == stage
            and stage in plan.ARMS and (prediction is not None) == (stage == 'V'),
            'premature freeze')
    m = _manifest(audit)
    previous = m['revisions'][-1]['sha256'] if m['revisions'] else m['plan_sha256']
    revision = dict(stage=stage, records=len(audit.prefix), prefix_sha256=object_digest(audit.prefix),
                    at_ms=integer(at_ms), versions=versions, previous_sha256=previous)
    if prediction is not None:
        revision['prediction'] = prediction
    revision['sha256'] = object_digest(revision)
    m['revisions'].append(revision)
    return _publish(root, audit, 'manifest.json', _json(m), {})


def append(root, pin, files):
    """Append a single control or closed attempt. Do not overwrite a previously stored artifact."""
    audit = verify._audit(root)
    suffixes = ('.json', '.log', '-trace.json', '-fault.json')
    if pin['id'] == 'R70' and 'local' in audit.m['policy']:
        require('R70-build.json' in files, 'missing candidate build')
        suffixes += ('-build.json',)
    require(audit.records.endswith(b'\n') and pin['id']+'.json' in files
            and all(name in (pin['id']+s for s in suffixes)
                    for name in files), 'unexpected files')
    updated = audit.records+canonical(pin).encode()+b'\n'
    return _publish(root, audit, 'results.jsonl', updated, files)
