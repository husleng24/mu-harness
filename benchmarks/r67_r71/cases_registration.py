"""Create or replay independent sealed commitments. Never run a project or publish evidence."""
import argparse
import os
from pathlib import Path
import re
import stat
import tempfile

from verify_goal import canonical, fingerprint, integer, parse, sha
from . import cases, cases_screen, verify, verify_evidence, verify_plan
from .cases import _encode, _hash, _read, _require


def _directory(path):
    info = path.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
             and not info.st_mode & 0o077, 'private directory required')


def _store(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(_encode(value))
        stream.flush()
        os.fsync(fd)


def _selection(base, queue_pins):
    for folder in (base, base/'bundles', base/'judge', base/'client', base/'prechecked'):
        _directory(folder)
    queues = [list(pair) for pair in queue_pins]
    _require(queues and all(len(pair) == 2 and all(map(_hash, pair)) for pair in queues),
             'ordered queue pins required')
    summary, selected = cases_screen.screen(base, queues)
    _require(selected is not None, 'WAITING for complete eligible queue')
    return selected, dict(queues=queues, summary=summary)


def prepare(private_root, queue_pins):
    """Publish one complete private directory. Never overwrite an earlier registration.

    The curator must first verify the independent guest, transport and cleanup of
    each preflight. Queue digest pairs come from the prior external commitment.
    """
    base = Path(private_root)
    destination = base/'registration'
    _require(not os.path.lexists(destination), 'registration exists, audit it')
    catalog, screening = _selection(base, queue_pins)
    with tempfile.TemporaryDirectory(dir=base) as folder:
        stage = Path(folder)/'registration'
        stage.mkdir(mode=0o700)
        _store(stage/'screen.json', screening)
        source, vault = stage/'catalog.json', stage/'sealed'
        _store(source, catalog)
        tasks = cases.prepare(source, vault)
        cases.audit(source, vault, tasks)
        pins = dict(tasks=tasks, order=cases.order())
        _store(stage/'pins.json', pins)
        _require(not os.path.lexists(destination), 'concurrent registration')
        stage.rename(destination)
    return pins


def audit(private_root, queue_pins, root=None):
    """Replay the independent selection, also checking a public plan if supplied."""
    base = Path(private_root)
    registration = base/'registration'
    _directory(registration)
    catalog, screening = _selection(base, queue_pins)
    source = registration/'catalog.json'
    _require(_encode(_read(registration/'screen.json', cases.POOL_LIMIT)) == _encode(screening)
             and _encode(_read(source, cases.POOL_LIMIT)) == _encode(catalog), 'preflight drift')
    pins = _read(registration/'pins.json', cases.SEAL_LIMIT)
    _require(set(pins) == {'tasks', 'order'} and pins['order'] == cases.order(), 'position drift')
    cases.audit(source, registration/'sealed', pins['tasks'])
    if root is not None:
        manifest, _ = verify.accounting(Path(root))
        _require(all(manifest[k] == v for k, v in pins.items()), 'different public registration')
    return pins


def calibration_record(root, vault, private_root, slot, receipt, proof):
    """Return (row, log bytes, pin) for one fresh independently confirmed run.

    The caller authenticates the job and verifies its shutdown before supplying
    proof. Keep raw receipt bytes, job identity and closure evidence private.
    Write the log verbatim and the row using canonical(row).encode() before
    appending its pin to results.jsonl. This function performs no writes.
    """
    fields = {'run', 'commit', 'started_ms', 'ended_ms', 'closure_sha256',
              'receipt_sha256', 'confirmed'}
    _require(type(receipt) is bytes and 0 < len(receipt) <= 4096 and type(proof) is dict
             and proof.keys() == fields and proof['confirmed'] is True
             and proof['receipt_sha256'] == sha(receipt), 'unconfirmed formal receipt')
    _require(type(proof['run']) is str and re.fullmatch(r'[1-9][0-9]{0,19}|local-[0-9a-f]{64}',
                                                       proof['run']), 'invalid guest job')
    fingerprint(proof['commit'], 40)
    fingerprint(proof['closure_sha256'])
    name = 'cal-' + slot
    review = verify.Audit(Path(root)).replay()
    if 'local' in review.m['policy']:
        _require(proof['run'].startswith('local-'), 'expected local guest receipt')
    start = integer(proof['started_ms'], review.elapsed)
    end = integer(proof['ended_ms'], start)
    grant, bundle = cases_screen.grader_input(root, vault, private_root, slot)
    _require(review.remaining[0] == name and review.stage == slot[0], 'changed phase')
    data = parse(receipt)
    pins = {k: grant[k] for k in cases.ARTIFACTS + cases.COUNTS}
    _require(_encode(data) == receipt and
             cases_screen._outcome(data, sha(bundle), pins) == 'eligible', 'failed formal calibration')
    row = dict(id=name, slot=slot, commit=proof['commit'], source='offline',
               phase_sha256=review.m['revisions'][-1]['sha256'], started_ms=start, ended_ms=end,
               deps_sha256=grant['deps_sha256'], bundle_sha256=sha(bundle),
               pending=[], platform='linux', environment='disposable-guest', cleaned=data['cleanup'],
               command='python3 -IBS /src/benchmarks/r67_r71/calibration_guest.py',
               passed=sorted(data['controls']), exit=0, units=0,
               **{k: grant[k] for k in verify_plan.CAL_FIELDS}, **data['controls'])
    verify_evidence.calibration(row, review.m)
    log = _encode(dict(id=name, job_sha256=sha(proof['run'].encode()),
                       closure_sha256=proof['closure_sha256'], receipt_sha256=sha(receipt),
                       measurements=data['controls'], cleaned=data['cleanup'])) + b'\n'
    row['log_sha256'] = sha(log)
    return row, log, dict(id=name, sha256=sha(canonical(row).encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'audit'))
    parser.add_argument('private_root', type=Path)
    parser.add_argument('--queue', required=True, action='append', nargs=2,
                        metavar=('ORDER_SHA256', 'CATALOG_SHA256'))
    parser.add_argument('--root', type=Path, help='verify public acceptance directory during audit')
    options = parser.parse_args()
    if options.action == 'prepare' and options.root is not None:
        parser.error('--root is for audit only')
    try:
        if options.action == 'prepare':
            pins = prepare(options.private_root, options.queue)
        else:
            pins = audit(options.private_root, options.queue, options.root)
    except (ValueError, OSError, LookupError, TypeError, AttributeError, RecursionError, OverflowError):
        parser.error('WAITING: private selection or registration could not be verified')
    print(canonical(dict(tasks=len(pins['tasks']), positions=len(pins['order']),
                         pins_sha256=sha(_encode(pins)))))


if __name__ == '__main__':
    main()
