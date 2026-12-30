"""Replay the two fresh R71 controls for a frozen client before opening T."""
import os

from verify_goal import canonical, check_time, fingerprint, integer, object_digest, parse, require, sha
from . import cases, mu_control, native_runner, verify_evidence, verify_plan


def _binding(audit, row):
    name = row['id']
    arm = 'F' if name == 'R71-mu' else name[4:]
    version = audit.versions[arm]
    require(audit.stage == 'T' and row['plan_sha256'] == audit.m['plan_sha256']
            and row['phase_sha256'] == audit.m['revisions'][-1]['sha256']
            and row['version_sha256'] == verify_plan.version_id(version, arm), 'different control registration')
    binding = dict(client=name, phase_sha256=row['phase_sha256'], plan_sha256=row['plan_sha256'],
                   version_sha256=row['version_sha256'], local=audit.m['policy'].get('local'),
                   service_sha256=object_digest(row['identity']))
    return version, binding


def _native(data, version, manifest):
    release = native_runner._release(data['controls'])
    require(set(data) == {'synthetic', 'cleaned', 'log_sha256', 'image_sha256', 'runtime_sha256', 'controls'}
            and data['synthetic'] is True and data['cleaned'] is True
            and release == {k: v for k, v in version.items() if k != 'executor_sha256'}
            and version['executor_sha256'] == object_digest([manifest, version['adapter_sha256']]),
            'different native release, executor or cleanup')
    for key in ('log_sha256', 'runtime_sha256', 'image_sha256'):
        fingerprint(data[key])
    # The controlled guest creates a new random target in every scenario,
    # including the denial and budget controls that deliberately leave it unchanged.
    return (data['log_sha256'], data['controls'][0]['patch_sha256'],
            *(item['initial_sha256'] for item in data['controls']))


def _round(item, version, manifest, stamps, previous):
    require(type(item) is dict and set(item) == {'started_ms', 'ended_ms', 'receipt'},
            'incomplete client control')
    start = integer(item['started_ms'], previous)
    end = integer(item['ended_ms'], start+1)
    data = item['receipt']
    if version['entry'] == 'mu run':
        require(manifest == version['source_sha256'], 'different mu control source')
        # Include Store timings. Rebinding an old trace to a new workspace
        # must not manufacture a second feedback, denial or budget control.
        observed = mu_control.replay(data, version) + tuple(object_digest(t['trace']) for t in data['trials'])
        runtime = data['launcher_sha256']
    else:
        observed = _native(data, version, manifest)
        runtime = data['runtime_sha256'], data['image_sha256']
    for binding in observed:
        require(binding not in stamps, 'reused client control')
        stamps.add(binding)
    return end, runtime


def _exclude_preflights(audit, version, stamps):
    """The published compatibility checks preceded T, even for the same installed release."""
    folder = audit.root/'evidence'
    client = version['entry']
    if client == 'mu run':
        path = folder/'local-mu-round.json'
        if path.exists():
            prior = parse(verify_plan.read(path))['receipt']
            for trial in prior['trials']:
                stamps.add(object_digest(trial['trace']))
                stamps.update(trial['launch'][k] for k in ('workspace_sha256', 'channel_sha256'))
    else:
        for prefix in ('local-preflight-', 'local-aligned-'):
            path = folder/(prefix+client+'.json')
            if path.exists():
                prior = parse(verify_plan.read(path))
                stamps.add(prior['log_sha256'])
                stamps.update(item['initial_sha256'] for item in prior['controls'])


def replay(audit, row, raw):
    """Require separate post-freeze receipts and disallow their reuse by any client or trial."""
    version, binding = _binding(audit, row)
    log = parse(raw)
    require(type(log) is dict and set(log) == {'binding', 'manifest_sha256', 'rounds'}
            and raw == canonical(log).encode() and log['binding'] == binding
            and type(log['rounds']) is list and len(log['rounds']) == 2, 'incomplete client controls')
    manifest = log['manifest_sha256']
    fingerprint(manifest)
    first, second = log['rounds']
    _exclude_preflights(audit, version, audit.stamps)
    revoked = audit.m['revoked_ms']
    require(revoked is None or second['started_ms'] < revoked, 'revoked client control')
    end, runtime = _round(first, version, manifest, audit.stamps, row['started_ms'])
    end, other = _round(second, version, manifest, audit.stamps, end)
    require(runtime == other and end <= row['ended_ms'], 'different runtime or invalid control times')
    check_time(audit.m['policy'], row['started_ms'], row['ended_ms'])


def collect(runner, audit, deployment, name):
    """Under the desktop lock, run only the next frozen client's fixed synthetic controls.

    Save each intent before boot. An interrupted boot is never repeated. A complete
    receipt can be checked again after interruption without another guest.
    """
    from . import cases_registration, local_platform, record, screening_runner

    require(deployment is not None and deployment.local is not None and audit.stage == 'T'
            and audit.remaining[:1] == [name] and name in ('R71-mu', 'R71-Pi', 'R71-Codex')
            and not audit.blocked and audit.authorized and audit.m['revoked_ms'] is None
            and deployment.binding() == audit.m['policy'].get('local'), 'wrong local client control')
    arm = 'F' if name == 'R71-mu' else name[4:]
    version = audit.versions[arm]
    manifest = local_platform.client_manifest(deployment, version)
    folder = runner.base.parent/name
    folder.mkdir(mode=0o700, exist_ok=True)
    cases_registration._directory(folder)
    first = folder/'start-1'
    start = cases._read(first, 4096)['started_ms'] if os.path.lexists(first) else screening_runner._now()
    row = dict(id=name, source='offline', commit=version.get('commit', deployment.commit),
               plan_sha256=audit.m['plan_sha256'], phase_sha256=audit.m['revisions'][-1]['sha256'],
               version_sha256=verify_plan.version_id(version, arm), started_ms=integer(start, audit.elapsed),
               command='python3 -IBS benchmarks/r67_r71/desktop.py --local client-control '+name)
    row['identity'] = verify_evidence.expected_identity(audit, row)
    _, binding = _binding(audit, row)
    log = dict(binding=binding, manifest_sha256=manifest, rounds=[])

    def current(*, dispatch=True):
        runner._consent()
        require(not os.path.lexists(runner.pending)
                and sha(verify_plan.read(audit.root/'manifest.json')) == audit.manifest_hash
                and verify_plan.read(audit.root/'results.jsonl') == audit.records, 'different control prefix')
        if dispatch:
            check_time(audit.m['policy'], start, screening_runner._now())

    def measured():
        current(dispatch=False)
        require(local_platform.measure(audit.root) == deployment
                and local_platform.client_manifest(deployment, version) == manifest,
                'control platform changed')

    stamps = audit.stamps.copy()
    _exclude_preflights(audit, version, stamps)
    end = start
    for number in (1, 2):
        measured()
        before, after = folder/f'start-{number}', folder/f'receipt-{number}'
        intent = dict(binding=binding, number=number, prefix_sha256=sha(audit.records), manifest_sha256=manifest)
        if os.path.lexists(before):
            require(os.path.lexists(after), 'unresolved client control, do not replay')
            item = cases._read(after, 1024*1024)
            require(cases._read(before, 4096) == dict(intent, started_ms=item['started_ms']),
                    'different interrupted control')
        else:
            require(not os.path.lexists(after), 'missing control intent')
            current()
            at = start if number == 1 else screening_runner._now()
            cases_registration._store(before, dict(intent, started_ms=integer(at, end)))
            if arm == 'F':
                synthetic = screening_runner._checked(runner.base/'synthetic.blob', screening_runner.SYNTHETIC)
                data = mu_control.run(deployment, synthetic, version, current=current)
            else:
                current()
                data = native_runner.run(deployment.client, deployment.client/'cache', version['entry'],
                                         local=deployment.local)
            item = dict(started_ms=at, ended_ms=screening_runner._now(), receipt=data)
            cases_registration._store(after, item)
        end, _ = _round(item, version, manifest, stamps, end)
        check_time(audit.m['policy'], start, end)
        log['rounds'].append(item)
    measured()
    raw = canonical(log).encode()
    row.update(exit=0, ended_ms=end, pending=[], platform='linux', environment='disposable-guest',
               cleaned=True, units=0, passed=verify_plan.CONTROLS[name], rounds=2, feedback_visible=True,
               denied_executions=0, over_budget_dispatches=0, log_sha256=sha(raw))
    body = record._json(row)
    return dict(id=name, sha256=sha(body)), {name+'.json': body, name+'.log': raw}
