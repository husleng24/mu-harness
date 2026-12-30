"""Measure one local R70 candidate without opening V or changing the measured executor."""
import os

from verify_goal import canonical, fingerprint, object_digest, parse, require, sha
from . import local_build, local_platform, local_products, screening_runner, trial_demo, trial_runner
from . import verify_plan as plan


def _inputs(deployment, baseline, commit):
    """Replay both Git inputs with the fixed runner. The executor digest includes its manifest."""
    fingerprint(commit, 40)
    require(commit != baseline['commit'], 'candidate reuses baseline commit')
    before, after = (trial_runner.inventory(trial_runner.sources(False, commit=ref))
                     for ref in (baseline['commit'], commit))
    measured = local_platform.executor(deployment, product_commit=commit)
    require(measured['commit'] == baseline['commit']
            and object_digest(before) == baseline['source_sha256']
            and object_digest(after) == measured['manifest_sha256'], 'changed local source or executor')
    changes = {name: [before.get(name), after.get(name)] for name in sorted(before.keys() | after.keys())
               if before.get(name) != after.get(name)}
    # Pi and Codex receive the whole app/runtime tree, including its C files.
    roots = ('adapters/', 'app/', 'env/', 'environment/', 'host/', 'include/', 'mukernel/')
    require(changes and all(name.startswith(roots) and not name.startswith('app/runtime/')
                            and name.endswith(('.c', '.h')) for name in changes),
            'expected only production source changes')
    return measured, changes


def _receipt(policy, scope, candidate, measured, changes):
    baseline = scope['baseline']
    require(set(candidate) == {'entry', 'commit', 'source_sha256', 'executor_sha256',
                               'config_sha256', 'product_sha256', 'binary_sha256'},
            'unexpected candidate fields')
    plan.candidate_pair(baseline, candidate)
    require(candidate['executor_sha256'] == measured['executor_sha256']
            and candidate['source_sha256'] == measured['manifest_sha256']
            and all(measured[key] == scope[key] for key in ('grader', 'calibration')),
            'candidate differs from measured deployment')
    config = plan.launch_config('mu run', policy)
    require(object_digest(config) == candidate['config_sha256'], 'different candidate settings')
    pair = {key: candidate[key] for key in local_products.FILES.values()}
    launch = dict(pair, config=config, manifest_sha256=candidate['source_sha256'])
    grade = dict(independent=True, target_passed=1, preserved_passed=1, user_preserved=True,
                 within_scope=True, error=None)
    plan.version_id(candidate, 'C')
    return dict(local=scope['local'], baseline_sha256=plan.version_id(baseline, 'B'),
                candidate=candidate.copy(), executor=measured, changes=changes,
                rebuilt=pair, synthetic=scope['demo'], launch=launch, grade=grade, cleaned=True)


def verify(root, policy, baseline_version, r70_row):
    """Return the reviewed version after replay against public artifacts and local Git objects."""
    receipt = parse(plan.artifact(root, 'R70-build.json', r70_row['build_sha256']))
    candidate_version = receipt['candidate']
    require(type(candidate_version) is dict, 'missing candidate build identity')
    scope = plan.local_scope(root, policy)
    require(scope['baseline'] == baseline_version and r70_row['commit'] == candidate_version['commit']
            and r70_row['baseline_sha256'] == object_digest(baseline_version)
            and r70_row['candidate_sha256'] == object_digest(candidate_version),
            'different reviewed candidate')
    local = scope['local']
    deployment = local_platform.Deployment(None, None, local['commit'], local['platform_sha256'])
    measured, changes = _inputs(deployment, baseline_version, candidate_version['commit'])
    expected = _receipt(policy, scope, candidate_version, measured, changes)
    require(canonical(receipt) == canonical(expected), 'inconsistent candidate build proof')
    return candidate_version


def measure(audit, deployment, commit, control, *, current):
    """Return (C version, public build receipt) under the caller's exclusive local lock.

    Supply a fresh audit after diagnosis and the pinned synthetic control bytes.
    current() must raise or return False on withdrawal or a stale authorization/evidence prefix.
    No candidate is registered or published here. Failed checks never trigger a retry.
    """
    require(audit.authorized and audit.stage == 'D' and audit.remaining[:1] == ['R70']
            and 'R69' in audit.checks and not audit.blocked and not audit.unverified
            and audit.m['revoked_ms'] is None and deployment.local is not None,
            'local candidate build unavailable')
    policy, baseline = audit.m['policy'], audit.versions['B']
    scope = plan.local_scope(audit.root, policy)
    require(deployment.binding() == scope['local'] and baseline == scope['baseline']
            and sha(control) == scope['demo'] == screening_runner.SYNTHETIC,
            'different candidate control or deployment')
    measured, changes = _inputs(deployment, baseline, commit)
    body = trial_demo.payload(control)
    session = trial_demo.Control(body)

    def check():
        require(current() is not False, 'candidate authorization withdrawn')

    check()
    built = local_build.build(deployment, commit=commit)
    candidate = dict(entry='mu run', commit=commit, source_sha256=measured['manifest_sha256'],
                     executor_sha256=measured['executor_sha256'], config_sha256=baseline['config_sha256'],
                     **{key: sha(built[name]) for name, key in local_products.FILES.items()})
    receipt = _receipt(policy, scope, candidate, measured, changes)

    check()
    installed = local_products.prepare(deployment, candidate)
    require(installed == built, 'candidate rebuild differs')
    check()
    result = trial_runner.trial(deployment.client, body, session, local=deployment.local,
                                installed=installed, product=candidate)
    launch = result['launch']
    observed = {k: launch[k] for k in receipt['launch']}
    require(launch == session.launch and canonical(observed) == canonical(receipt['launch'])
            and result['exit'] == 0 and session.step == 5 and session.votes == 3
            and session.exported and session.exported == result['delivery']['patch_sha256'],
            'different candidate launch or incomplete synthetic repair')
    check()
    judged = trial_runner.grade(deployment.client, control, result, local=deployment.local,
                                expected_manifest=scope['grader'])
    require(canonical({k: judged['grade'][k] for k in receipt['grade']}) == canonical(receipt['grade'])
            and judged['grade']['patch_sha256'] == session.exported
            and judged['grade']['reconstructed_sha256'] == result['delivery']['final_sha256']
            and judged['review_complete'] is True and judged['changes'][0]['effective'] is True,
            'unconfirmed candidate repair')
    check()
    return candidate, receipt


def prepare(runner, audit, deployment, commit):
    """Save an unregistered build for the independent single-factor review, under the desktop lock."""
    from . import cases_registration, ledger

    fingerprint(commit, 40)
    require(deployment is not None and audit.stage == 'D' and audit.remaining[:1] == ['R70']
            and not audit.blocked and not audit.unverified and audit.m['revoked_ms'] is None
            and audit.m['policy'].get('local') == deployment.binding(), 'not ready for candidate review')
    book = ledger.Ledger(runner.root)
    book.audit()
    base = runner.base.parent
    cases_registration._directory(base)
    path = base/'R70-build.json'
    require(not os.path.lexists(path), 'candidate already measured')
    control = screening_runner._checked(runner.base/'synthetic.blob', screening_runner.SYNTHETIC)

    started = False

    def current():
        nonlocal started
        runner._consent()
        require(not os.path.lexists(runner.pending) and local_platform.measure(runner.root) == deployment
                and sha(plan.read(runner.root/'manifest.json')) == audit.manifest_hash
                and plan.read(runner.root/'results.jsonl') == audit.records, 'changed candidate inputs')
        if not started:
            cases_registration._store(base/'R70-start', dict(commit=commit, plan_sha256=audit.m['plan_sha256'],
                                                             prefix_sha256=sha(audit.records)))
            started = True

    candidate, receipt = measure(audit, deployment, commit, control, current=current)
    current()
    book.audit()
    cases_registration._store(path, receipt)
    return dict(commit=commit, candidate_sha256=object_digest(candidate), build_sha256=sha(path.read_bytes()))
