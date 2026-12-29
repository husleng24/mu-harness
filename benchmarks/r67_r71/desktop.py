"""One deliberate R69 desktop operation. The default only replays existing local evidence."""
from functools import partial
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT/'benchmarks'))

from verify_goal import canonical, object_digest, parse, require, sha
from r67_r71 import (cases, cases_registration, dispatch, ledger, prepare_hosted,
                     protocol, record, screening_runner, verify, verify_plan)


BASELINE = 'b008e353e79c49985edc411708b54878a4ff6730'
BUILD_LOG = 'b9ce464aa9d09a7402a8105b8a6bdc8c20074dc065d5631b9b0e301e3f07d857'
ROOT_EVIDENCE = ROOT/'docs/acceptance/r67-r71'


def baseline(runner):
    """Check the measured B executable against the exact source inventory before registration."""
    deployment = prepare_hosted.preflight(runner.public, 'mu')
    raw = verify_plan.read(runner.root/'evidence/trial-demo3.log')
    require(sha(raw) == BUILD_LOG, 'unreviewed B build')
    prefix = b'R67 synthetic trial PASS '
    receipt, = [parse(line[len(prefix):]) for line in raw.splitlines() if line.startswith(prefix)]
    expected = dict(entry='mu run', model=verify_plan.SERVICE['api_model'], effort='high',
                    max_tokens=65536, requests=70, timeout_ms=120000, check_fd=True, collector=True, store=True)
    require(receipt['config'] == expected and receipt['manifest_sha256'] == deployment['manifest_sha256'],
            'B configuration or source changed')
    version = dict(commit=BASELINE, entry='mu run', source_sha256=receipt['manifest_sha256'],
                   binary_sha256=receipt['binary_sha256'], product_sha256=receipt['product_sha256'],
                   config_sha256=object_digest(expected), executor_sha256=deployment['executor_sha256'])
    verify_plan.version_id(version, 'B')
    return version


def _scope(runner):
    guest = prepare_hosted.preflight(runner.public, 'calibrate')
    return dict(grant=record.CONSENT, queues=screening_runner.QUEUES, demo=screening_runner.SYNTHETIC,
                template=guest['template'], calibration=guest['manifest_sha256'], grader=guest['grader_sha256'],
                baseline=baseline(runner), platform='github-hosted ubuntu-24.04 KVM x86_64',
                approvals='per action on public copy, separate export to independent grader')


def enroll(runner, step):
    """Seal, register and freeze are separate local transitions, all gated by actual guest closures."""
    runner._consent()
    require(not os.path.lexists(runner.pending), 'unfinished screening')
    with record._locked(runner.base):
        runner._demo()
        runner._history()
        queues = screening_runner.QUEUES
        scope = _scope(runner)
        if step == 'seal':
            runner._unregistered()
            pins = cases_registration.prepare(runner.base, queues)
            require(cases_registration.audit(runner.base, queues) == pins, 'private selection drift')
            return dict(sealed=len(pins['tasks']), positions=len(pins['order']))
        if step == 'register':
            pins = cases_registration.audit(runner.base, queues)
            return record.register(runner.root, pins, scope)['missing'][:2]
        require(step == 'freeze', 'unknown phase')
        cases_registration.audit(runner.base, queues, runner.root)
        audit = verify._audit(runner.root)
        require(audit.m['policy'] == record.policy(scope), 'different registered conditions')
        return record.freeze(runner.root, 'D', {'B': scope['baseline']}, ledger._now())['missing'][:2]


def _unfiled(runner, review):
    if review.remaining:
        name = review.remaining[0]
        if name.startswith('cal-') and os.path.lexists(runner.jobs/name):
            return name
    return None


def status(runner):
    """Do not open sealed cases, consult the account, or inspect any previous round."""
    review = verify._audit(runner.root)
    result = review.report()
    summary = result['summary']
    state = ledger.Ledger(runner.root).status() if os.path.lexists(ledger._folder()) else None
    return dict(status=result['status'], first_missing=result['missing'][:4], valid=summary['valid'],
                screening=runner.status(), unfiled_calibration=_unfiled(runner, review),
                ledger=state, baseline=baseline(runner))


def _active(runner):
    runner._consent()
    require(not os.path.lexists(runner.pending), 'confirm pending job first')
    review = verify._audit(runner.root)
    require(not _unfiled(runner, review), 'file completed calibration before advancing the ledger')
    scope = _scope(runner)
    require(review.authorized and review.stage == 'D' and review.m['policy'] == record.policy(scope)
            and review.versions['B'] == scope['baseline'], 'missing or different B freeze')
    return review


def operate(runner, args, key=None):
    step = args.action
    if step == 'status':
        return status(runner)
    if step in ('seal', 'register', 'freeze'):
        return enroll(runner, step)
    if step == 'reconcile':
        return runner.reconcile()
    if step == 'archive-unopened':
        return runner.archive_unopened(args.run)
    if step in ('demo', 'batch', 'calibrate'):
        runner._consent()
        if step == 'calibrate':
            _active(runner)
            ledger.Ledger(runner.root).audit()
        prepare_hosted.preflight(runner.public, 'calibrate')
        name = 'cal-'+args.slot if step == 'calibrate' else step
        publish = partial(prepare_hosted.publish, runner.public, 'calibrate', current=runner._consent)
        return runner.run(name, publish=publish, limit=getattr(args, 'limit', None))
    if step == 'file-calibration':
        pin, files = runner.calibration_files(args.slot)
        return record.append(runner.root, pin, files)['missing'][:2]
    attempts = runner.base.parent/'attempts'
    if step == 'confirm':
        dispatch.confirm(ledger.Ledger(runner.root), attempts, args.name)
        return dict(confirmed=args.name)
    with record._locked(runner.base):
        return _metered(runner, attempts, args, key)


def _metered(runner, attempts, args, key):
    step = args.action
    review = _active(runner)
    if step == 'create-ledger':
        return ledger.create(runner.root).audit()
    require(review.remaining and review.remaining[0].endswith('/B'), 'complete calibration before model access')
    require(step in ('probe', 'trial') and key and args.plan == review.m['plan_sha256'],
            'expected explicit plan and key')
    book = ledger.Ledger(runner.root)
    book.audit()
    observed = cases._read(args.terms, cases.SEAL_LIMIT)

    def revoked():
        return os.path.lexists(runner.base.parent/'STOP')

    require(not revoked(), 'stopped by operator')
    if step == 'probe':
        verified = protocol.observe(book, args.name, BASELINE, key=key, observed=observed,
                                    revoked=revoked, protocol='chat')
        return dict(verified=verified)
    review.allow_dispatch(args.position, args.trial)
    require(args.position.endswith('/B'), 'expected diagnostic B')
    attempts.mkdir(mode=0o700, exist_ok=True)
    version = review.versions['B']
    name = dispatch.run(book, args.position, args.trial, public=runner.public,
                        publish=partial(prepare_hosted.publish, runner.public, 'mu', current=runner._consent),
                        vault=runner.vault, private_root=runner.base, attempts=attempts,
                        manifest=version['source_sha256'], executor=version['executor_sha256'],
                        key=key, observed=observed, revoked=revoked)
    return dict(awaiting_review=name)


def main():
    import argparse
    # No subprocess inherits the model credential, including git, gh and key generation.
    key = os.environ.pop('MU_DEEPSEEK_API_KEY', None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public', type=Path, default=ROOT/'build-r67/public')
    steps = parser.add_subparsers(dest='action')
    parser.set_defaults(action='status')
    for action in ('status', 'seal', 'register', 'freeze', 'create-ledger', 'demo', 'reconcile'):
        steps.add_parser(action)
    steps.add_parser('batch').add_argument('--limit', type=int, required=True)
    for name in ('calibrate', 'file-calibration'):
        steps.add_parser(name).add_argument('slot')
    steps.add_parser('confirm').add_argument('name')
    steps.add_parser('archive-unopened').add_argument('run')
    for name in ('probe', 'trial'):
        cmd = steps.add_parser(name)
        cmd.add_argument('name' if name == 'probe' else 'position')
        if name == 'trial':
            cmd.add_argument('trial', type=int, choices=(1, 2))
        cmd.add_argument('--plan', required=True)
        cmd.add_argument('--terms', type=Path, required=True)
    args = parser.parse_args()
    runner = screening_runner.Runner(ROOT_EVIDENCE, args.public)
    try:
        print(canonical(operate(runner, args, key)))
    except Exception as exc:
        # A private filename, tool observation or provider error is not public evidence.
        print(canonical(dict(status='STOP', operation=args.action, error=type(exc).__name__)), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
