"""One deliberate study operation. The default only replays existing local evidence."""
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


def _expected(runner, deployment, measured):
    raw = verify_plan.read(runner.root/'evidence/trial-demo3.log')
    require(sha(raw) == BUILD_LOG, 'unreviewed B build')
    prefix = b'R67 synthetic trial PASS '
    receipt, = [parse(line[len(prefix):]) for line in raw.splitlines() if line.startswith(prefix)]
    expected = dict(entry='mu run', model=verify_plan.SERVICE['api_model'], effort='high',
                    max_tokens=65536, requests=70, timeout_ms=120000, check_fd=True, collector=True, store=True)
    require(receipt['config'] == expected, 'B configuration changed')
    if deployment is None:
        require(receipt['manifest_sha256'] == measured['manifest_sha256'], 'B source changed')
    else:
        from r67_r71 import local_platform
        local_platform.check_baseline(BASELINE, receipt['manifest_sha256'], measured)
        receipt['manifest_sha256'] = measured['manifest_sha256']
    return receipt


def baseline(runner, deployment=None):
    """Check the measured B executable against the exact source inventory before registration."""
    if deployment is None:
        measured = prepare_hosted.preflight(runner.public, 'mu')
    else:
        from r67_r71 import local_platform
        measured = local_platform.executor(deployment)
    receipt = _expected(runner, deployment, measured)
    if deployment is not None:
        control = parse(verify_plan.read(runner.root/'evidence/local-build.json'))
        require(control == dict(local=deployment.binding(), executor=measured, version=receipt,
                                synthetic=screening_runner.SYNTHETIC, cleaned=True),
                'unverified local B or changed build')
    version = dict(commit=measured['commit'] if deployment else BASELINE, entry='mu run',
                   source_sha256=receipt['manifest_sha256'],
                   binary_sha256=receipt['binary_sha256'], product_sha256=receipt['product_sha256'],
                   config_sha256=object_digest(receipt['config']), executor_sha256=measured['executor_sha256'])
    verify_plan.version_id(version, 'B')
    return version


def _scope(runner, deployment=None):
    require(runner._demo() == (deployment.platform_sha256 if deployment else None),
            'different calibration platform')
    if deployment is not None:
        from r67_r71 import local_platform
        measured = local_platform.executor(deployment)
        return dict(grant=record.CONSENT, queues=screening_runner.QUEUES, demo=screening_runner.SYNTHETIC,
                    local=deployment.binding(), calibration=measured['calibration'], grader=measured['grader'],
                    build_sha256=sha(verify_plan.read(runner.root/'evidence/local-build.json')),
                    baseline=baseline(runner, deployment), platform=local_platform.PLATFORM,
                    approvals='per action on public copy, separate export to independent grader')
    guest = prepare_hosted.preflight(runner.public, 'calibrate')
    return dict(grant=record.CONSENT, queues=screening_runner.QUEUES, demo=screening_runner.SYNTHETIC,
                template=guest['template'], calibration=guest['manifest_sha256'], grader=guest['grader_sha256'],
                baseline=baseline(runner), platform='github-hosted ubuntu-24.04 KVM x86_64',
                approvals='per action on public copy, separate export to independent grader')


def enroll(runner, step, deployment=None):
    """Seal, register and freeze are separate local transitions, all gated by actual guest closures."""
    runner._consent()
    require(not os.path.lexists(runner.pending), 'unfinished screening')
    with record._locked(runner.base):
        runner._demo()
        runner._history()
        queues = screening_runner.QUEUES
        scope = _scope(runner, deployment)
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


def status(runner, *, local=False):
    """Do not open sealed cases, consult the account, or inspect any previous round."""
    review = verify._audit(runner.root)
    result = review.report()
    summary = result['summary']
    state = ledger.Ledger(runner.root).status() if os.path.lexists(ledger._folder()) else None
    private = runner.base.parent
    screening = runner.status()
    if local and screening.get('pending') and not screening['received']:
        # Provisional files show activity only. The batch may still fail during teardown.
        try:
            intent = cases._read(runner.pending/'intent', cases.SEAL_LIMIT)
            if intent.get('platform') and intent['name'] == 'batch':
                total = len(intent['items'])
                require(1 <= total <= 36, 'invalid pending batch')
                count = sum((runner.pending/f'observed-{i}').is_file() for i in range(total))
                screening.update(batch_size=total, provisional_files=count)
        except FileNotFoundError:
            pass  # The directory may be newly created or already renamed.
    return dict(status=result['status'], first_missing=result['missing'][:4], valid=summary['valid'],
                local_guest_directory=os.path.lexists(private/'qemu/run'),
                stopped=os.path.lexists(private/'STOP'),
                screening=screening, unfiled_calibration=_unfiled(runner, review),
                ledger=state, baseline=review.versions.get('B') if local else baseline(runner))


def _active(runner, deployment=None):
    runner._consent()
    require(not os.path.lexists(runner.pending), 'confirm pending job first')
    review = verify._audit(runner.root)
    require(not _unfiled(runner, review), 'file completed calibration before advancing the ledger')
    if review.stage in ('V', 'T'):
        from r67_r71 import local_platform
        scope = verify_plan.local_scope(runner.root, review.m['policy'])
        require(deployment is not None and deployment.binding() == scope['local']
                and runner._demo() == deployment.platform_sha256, 'different calibration platform')
        local_platform.client_manifest(deployment, scope['baseline'])
    else:
        require(review.stage == 'D', 'missing B freeze')
        scope = _scope(runner, deployment)
    require(review.authorized and review.m['policy'] == record.policy(scope)
            and review.versions['B'] == scope['baseline'], 'missing or different B freeze')
    return review


def operate(runner, args, key=None):
    step = args.action
    local = getattr(args, 'local', False)
    if step == 'status':
        return status(runner, local=local or (runner.root/'local-consent.json').is_file())
    if step == 'screening-report':
        require(local, 'local screening only')
        return runner.local_report()
    deployment = None
    if local and step not in ('reconcile', 'file-calibration'):
        from r67_r71 import local_platform
        runner._consent()
        deployment = local_platform.measure(runner.root)
    if step == 'build-control':
        from r67_r71 import local_platform, local_products, trial_demo
        require(deployment and runner._demo() == deployment.platform_sha256, 'local demo required')
        with record._locked(runner.base):
            runner._unregistered()
            output = runner.root/'evidence/local-build.json'
            require(not os.path.lexists(output) and not os.path.lexists(runner.pending), 'existing control')
            raw = screening_runner._checked(runner.base/'synthetic.blob', screening_runner.SYNTHETIC)
            executor = local_platform.executor(deployment)
            expected = _expected(runner, deployment, executor)
            product = dict(expected, entry='mu run', commit=executor['commit'],
                           source_sha256=expected['manifest_sha256'])
            installed = local_products.prepare(deployment, product)
            runner._consent()
            version = trial_demo.exercise(deployment.client, raw, local=deployment.local, installed=installed,
                                          product=product)
            require(version == expected, 'different local build')
            require(executor == local_platform.executor(deployment)
                    and local_platform.measure(runner.root) == deployment, 'changed guest')
            record._store(output, record._json(dict(local=deployment.binding(), executor=executor,
                          version=version, synthetic=screening_runner.SYNTHETIC, cleaned=True)))
            return baseline(runner, deployment)
    if step in ('seal', 'register', 'freeze'):
        return enroll(runner, step, deployment)
    if step == 'reconcile':
        return runner.reconcile()
    if step == 'archive-unopened':
        return runner.archive_unopened(args.run)
    if step in ('demo', 'batch', 'calibrate'):
        runner._consent()
        if step == 'calibrate':
            _active(runner, deployment)
            ledger.Ledger(runner.root).audit()
        name = 'cal-'+args.slot if step == 'calibrate' else step
        if deployment is not None:
            return runner.run_local(name, **deployment.screening(), limit=getattr(args, 'limit', None))
        prepare_hosted.preflight(runner.public, 'calibrate')
        publish = partial(prepare_hosted.publish, runner.public, 'calibrate', current=runner._consent)
        return runner.run(name, publish=publish, limit=getattr(args, 'limit', None))
    if step == 'file-calibration':
        pin, files = runner.calibration_files(args.slot)
        return record.append(runner.root, pin, files)['missing'][:2]
    attempts = runner.base.parent/'attempts'
    if step in ('candidate-build', 'client-control'):
        from r67_r71 import local_candidate, phase_controls
        require(deployment is not None, 'local client controls only')
        with record._locked(runner.base):
            review = _active(runner, deployment)
            if step == 'candidate-build':
                return local_candidate.prepare(runner, review, deployment, args.commit)
            book = ledger.Ledger(runner.root)
            book.audit()
            pin, files = phase_controls.collect(runner, review, deployment, args.name)
            book.audit()
            runner._consent()
            return record.append(runner.root, pin, files)['missing'][:2]
    if step == 'confirm':
        dispatch.confirm(ledger.Ledger(runner.root), attempts, args.name, deployment=deployment)
        return dict(confirmed=args.name)
    with record._locked(runner.base):
        return _metered(runner, attempts, args, key, deployment)


def _metered(runner, attempts, args, key, deployment=None):
    step = args.action
    review = _active(runner, deployment)
    if step == 'create-ledger':
        return ledger.create(runner.root).audit()
    require(review.remaining, 'no remaining position')
    current = review.remaining[0]
    control = current.startswith('R71-')
    require(current in review.m['order'] or (control and step == 'probe' and review.stage == 'T'),
            'complete calibration before model access')
    if not control:
        slot, arm = current.split('/')
        require(review.stage == slot[0] and slot in review.calibrations, 'unconfirmed calibration')
    else:
        require(not os.path.lexists(runner.base.parent/current/'start-1'),
                'file the existing client control before another probe')
        arm = current.split('-')[1]
        arm = 'F' if arm == 'mu' else arm
    version = review.versions[arm]
    require(step in ('probe', 'trial') and key and args.plan == review.m['plan_sha256'],
            'expected explicit plan and key')
    book = ledger.Ledger(runner.root)
    book.audit()
    observed = cases._read(args.terms, cases.SEAL_LIMIT)

    def revoked():
        return os.path.lexists(runner.base.parent/'STOP')

    require(not revoked(), 'stopped by operator')
    if step == 'trial':
        review.allow_dispatch(args.position, args.trial)
    if deployment:
        from r67_r71 import local_platform
        # A trial measures the selected image once in dispatch, before opening the case.
        manifest = None
        if step == 'probe':
            local_platform.client_manifest(deployment, version)
        if not control:
            runner.verify_calibration(review, slot)
    else:
        require(review.stage == 'D' and arm == 'B', 'unknown hosted arm')
        manifest = version['source_sha256']
    if step == 'probe':
        endpoint = 'responses' if arm == 'Codex' else 'chat'
        commit = version.get('commit') or deployment.commit
        verified = protocol.observe(book, args.name, commit, key=key, observed=observed,
                                    revoked=revoked, protocol=endpoint)
        return dict(verified=verified)
    attempts.mkdir(mode=0o700, exist_ok=True)
    publish = None if deployment else partial(prepare_hosted.publish, runner.public, 'mu', current=runner._consent)
    name = dispatch.run(book, args.position, args.trial, public=None if deployment else runner.public,
                        publish=publish, deployment=deployment,
                        vault=runner.vault, private_root=runner.base, attempts=attempts,
                        manifest=manifest, executor=version['executor_sha256'],
                        key=key, observed=observed, revoked=revoked)
    return dict(awaiting_review=name)


def main():
    import argparse
    # No subprocess inherits the model credential, including git, gh and key generation.
    key = os.environ.pop('MU_DEEPSEEK_API_KEY', None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local', action='store_true', help='select the disconnected local TCG deployment')
    parser.add_argument('--public', type=Path, default=ROOT/'build-r67/public')
    steps = parser.add_subparsers(dest='action')
    parser.set_defaults(action='status')
    for action in ('status', 'screening-report', 'seal', 'register', 'freeze', 'create-ledger',
                   'demo', 'reconcile', 'build-control'):
        steps.add_parser(action)
    steps.add_parser('batch').add_argument('--limit', type=int, required=True)
    for name in ('calibrate', 'file-calibration'):
        steps.add_parser(name).add_argument('slot')
    steps.add_parser('confirm').add_argument('name')
    steps.add_parser('client-control').add_argument('name', choices=('R71-mu', 'R71-Pi', 'R71-Codex'))
    steps.add_parser('candidate-build').add_argument('commit')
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
