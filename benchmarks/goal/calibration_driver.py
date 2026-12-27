"""Mac side of one registered holdout calibration. No provider key, paid trial or Git writes."""
import argparse
import os
from pathlib import Path
import ssl
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import catalog, diagnostic_driver as d
from goal.journal import v
from clients import heldout_link


def _assign(private, folder, slot, locked, store, archive):
    v.require(slot in v.TASKS[3:] and not folder.is_symlink()
              and folder.resolve(strict=True).parent == private.resolve(strict=True),
              'unregistered calibration directory or slot')
    _, plan, checks, trials, prior = v._review(d.ROOT)
    group = 'R40/C/linux' if slot.startswith('V') else 'R41/F/linux'
    v.require(plan['plan_sha256'] and plan['versions'][group.split('/')[1]]
              and group+'/grade_'+slot not in checks, 'unavailable or completed calibration')
    v.holdout_ready(slot[0], trials, checks)
    v.require(d.journal.Journal(private, plan).closed_history() == prior, 'unreviewed activity')
    spec = catalog.grader_input(d.ROOT, locked, store, archive, slot)
    v.require(spec['slot'] == slot, 'wrong calibration')
    return plan, spec


def _binding(plan, spec, ready, job):
    return dict(plan=plan['plan_sha256'], slot=spec['slot'], spec_sha256=v.object_digest(spec),
                run=ready['run'], deployment_sha256=v.object_digest(job))


def run(private, folder, slot, locked, store, archive):
    """Send once after local admission. Retain the peer's private bytes even if scoring fails."""
    plan, spec = _assign(private, folder, slot, locked, store, archive)
    v.require(not os.path.lexists(folder/'started.json'), 'already started')
    ready, job = d.verified_endpoint(folder, slot, 'calibration', plan, closed=False)
    _, key = d.linked_host.endpoint.private(folder)
    d.save(folder, 'started.json', _binding(plan, spec, ready, job))
    try:
        channel = d.linked_host.connection(folder, ready['run'])
        raw, tls = heldout_link.calibrate(channel, spec)
        if job.get('diagnostic'):
            signal = v.parse(raw)
            v.require(signal['diagnostic'] is True and signal['slot'] == slot and v.canonical(signal).encode() == raw,
                      'not a probe receipt')
            d.save(folder, 'checked.json', tls)
            d.save(folder, 'diagnostic.json', signal)
            return
        d.save(folder, 'observed.json', dict(pair_sha256=v.sha(raw), tls_sha256=v.object_digest(tls)))
        d.save(folder, 'checked.json', tls)
        with (folder/'pair.json').open('xb') as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        catalog.grader_result(plan, spec, raw)
    finally:
        key.unlink(missing_ok=True)


def review(private, folder, slot, locked, store, archive):
    """Rebuild one local proposal from the same assignment and the closed, verified job."""
    plan, spec = _assign(private, folder, slot, locked, store, archive)
    proof = d.verified_endpoint(folder, slot, 'calibration', plan, closed=True)
    v.require(not proof['deployment'].get('diagnostic'), 'diagnostic cannot calibrate a grader')
    v.require(d.load(folder, 'started.json') == _binding(plan, spec, proof['ready'], proof['deployment']),
              'changed calibration')
    raw = (folder/'pair.json').read_bytes()
    tls = d.load(folder, 'checked.json')
    v.require(d.load(folder, 'observed.json') == dict(pair_sha256=v.sha(raw), tls_sha256=v.object_digest(tls)),
              'calibration changed after receipt')
    pair = catalog.grader_result(plan, spec, raw)
    proof = dict(proof, pair_sha256=v.sha(raw))
    name = 'grade_'+slot
    version = 'C' if slot.startswith('V') else 'F'
    return dict(platform='linux', commit=plan['versions'][version]['commit'], hosted=proof,
                checks={name: True}, details={name: pair})


def _failure(error):
    # The TLS boundary intentionally wraps SSL errors. Keep the error class
    # and numeric certificate failure, never the peer's text or host name.
    reason = 'Calibration stopped '+type(error).__name__
    cause = error.__context__
    if isinstance(cause, ssl.SSLError):
        reason += ' '+type(cause).__name__
        code = getattr(cause, 'verify_code', None)
        if type(code) is int:
            reason += ' code='+str(code)
    return reason


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('run', 'review', 'record'))
    parser.add_argument('slot', choices=v.TASKS[3:])
    for key in ('private', 'folder', 'locked', 'store', 'archive'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--digest', help='Reviewed proposal SHA-256, required only for record')
    args = parser.parse_args()
    if (args.mode == 'record') != (args.digest is not None):
        parser.error('only record requires --digest')
    values = args.private, args.folder, args.slot, args.locked, args.store, args.archive
    try:
        if args.mode == 'run':
            run(*values)
        elif args.mode == 'record':
            from goal import diagnostic_record
            diagnostic_record.calibration(*values, args.digest)
            print('Recorded calibration', args.slot, args.digest)
        else:
            record = review(*values)
            d.save(args.folder, 'proposal.json', record)
            print('Reviewed calibration', args.slot, v.sha((args.folder/'proposal.json').read_bytes()))
    except Exception as error:
        sys.exit(_failure(error))
