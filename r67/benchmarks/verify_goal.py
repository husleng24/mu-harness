"""Read-only R34–R41 evidence verifier. See docs/acceptance/r34-r41/schema.md."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from live import deep_swe

A = '0735d53e7afc9754ead90e02f3c68e640028962c'
D = deep_swe.runner.DEEP_SWE
ENTRY = {v: ['mu run', 'mu_submission_open/run'] for v in 'ABCF'}
ENTRY.update(Pi=['pi'], Codex=['codex'])
TASKS = [f'{group}{n}' for group in 'DVT' for n in range(1, 4)]
TASK_DIGESTS = ['start_sha256', 'image_sha256', 'input_sha256', 'verifier_sha256', 'prompt_sha256']
ORDER = ([f'{stage}/D{n}/{version}' for stage, version in [('R34', 'A'), ('R39', 'B'), ('R40', 'C')]
          for n in range(1, 4)] +
         [f'R40/V{n}/{v}' for n, versions in enumerate(['BC', 'CB', 'BC'], 1) for v in versions] +
         [f'R41/T{n}/{v}' for n in range(1, 4)
          for v in (['F', 'Pi', 'Codex']*2)[n-1:n+2]])
DIAGNOSTICS = [p for p in ORDER if p.split('/')[1].startswith('D')]
# B, C and the promoted product share a UID, source path and build recipe.
# Version identity is bound by the measured sources and executable.
MU_SLOT = {'A': 'mu-a', 'B': 'mu-b', 'C': 'mu-b', 'F': 'mu-b'}
MU_TRIALS = [p for p in ORDER if p.split('/')[2] in MU_SLOT]
CTEST = ['release', 'asan_tools', 'asan_store', 'asan_standalone']
LONG = {f'{prefix}_{storage}': (mode, storage) for storage in ['ram', 'sqlite']
        for prefix, mode in [('long', 'decision'), ('checkpoint', 'checkpoint')]}
SCENARIOS = [(64, 'left', 'lookup'), (4096, 'left', 'lookup'), (4096, 'right', 'lookup'),
             (4096, 'left', 'short'), (4096, 'AMBER', 'named'), (4096, 'IVORY', 'named')]
CHAT = [('8/2', 1024, 0), ('3/1', 4096, 4), ('8/2', 4096, 4)]
OFFLINE = ['environment_pair', *LONG, 'chat_smoke', 'historical_tables', 'live_unit']
CASES = {
    'feedback': ['observation_changes_action', 'no_extra_edit'],
    'lifecycle': ['cli', 'tui', 'read', 'no_action', 'repair', 'restart', 'partial_prepare',
                  'no_lease', 'identity', 'incompatible', 'cancel', 'crash', 'close_failure',
                  'cleanup', 'no_reuse', 'conversation', 'no_store'],
    'build': ['clean', 'old_header_fails', 'fixed', 'user_line', 'cli', 'minimal', 'default_root',
              'custom_root', 'fresh_rebuild', 'isolated_ctest', 'no_diff', 'item_bound',
              'total_bound', 'missing_dependency', 'source_drift'],
    'patch': ['modify_two', 'create', 'delete', 'rename', 'empty', 'no_newline', 'apply_check',
              'apply', 'compare_frozen', 'preserve_user', 'existing', 'prefix', 'case', 'scope',
              'link', 'limit', 'drift', 'reject', 'cancel', 'lost_receipt', 'no_replay'],
    'guest': ['cli', 'tui', 'linux_parity', 'missing_guest', 'start_failure', 'disconnect',
              'stale_reply', 'cancel', 'host_drift', 'restart', 'no_host_execution', 'darwin_native'],
    'diagnosis': ['D1', 'D2', 'D3', 'failure_reproduced', 'counterfactual'],
    'candidate': ['one_factor', 'counterexample_measured', 'positive_measured', 'reverse_measured'],
    'defaults': ['no_override', 'effective_config', 'actions', 'decisive_case'],
    'transport': ['two_rounds', 'model', 'tool_feedback', 'authority', 'budget'],
    'repository': ['store', 'no_store', '42_file_pair', 'faults', 'cleanup', 'interruption'],
}
CONTROLS = {
    'R34/A/linux': ['release', *OFFLINE, 'feedback', 'grade_D1', 'grade_D2', 'grade_D3'],
    'R34/A/darwin': ['release', *OFFLINE],
    'R35/B/linux': ['lifecycle'], 'R36/B/linux': ['build'], 'R37/B/linux': ['patch'],
    'R38/B/darwin': ['guest', 'build', 'patch'], 'R39/B/linux': ['diagnosis'],
    'R40/C/linux': ['candidate', 'grade_V1', 'grade_V2', 'grade_V3'],
    'R41/F/linux': [*CTEST, *OFFLINE, 'repository', 'defaults', 'transport', 'grade_T1', 'grade_T2', 'grade_T3'],
    'R41/F/darwin': [*CTEST, *OFFLINE],
    'R41/Pi/linux': ['transport'], 'R41/Codex/linux': ['transport'],
}
SUITES = {group: [c for c in names if c in CTEST] for group, names in CONTROLS.items() if 'release' in names}
RATES = ('hit', 'miss', 'output')
METER_FIELDS = ('id', 'model', 'reserved', 'charged', 'input', *RATES, 'settled')
# Separately approved, paid format observation. Never a scoring position or a required client control.
PROTOCOL = 'R41/Codex/darwin/protocol'
# Index limits only. Each attempt after the first also needs its own proof,
# predecessor and explicit consent in amendment_links.
ADDITIONAL = {'R34/D1/A': 3, 'R41/T1/Codex': 5}
TRIALS = range(1, max(ADDITIONAL.values())+1)
A_SUITES = ('R34/A/linux', 'R34/A/darwin')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, 'invalid nonnegative count')
    return value


def label(value):
    require(type(value) is str and value.strip(), 'missing identity')
    return value


def fingerprint(value, length=64):
    require(re.fullmatch('[0-9a-f]{%d}' % length, label(value)), 'invalid fingerprint')


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def object_digest(data):
    return sha(canonical(data).encode())


def plan_digest(m):
    # A already exists at registration. Later versions are bound separately
    # by each artifact without invalidating the original baseline study.
    plan = {k: m[k] for k in ('schema', 'seed', 'tasks', 'order', 'policy', 'controls')}
    for key in ('holdout_commitments', 'sealed_preparation', 'diagnostic_calibration', 'approval', 'native_builds'):
        if key in m:
            plan[key] = m[key]
    plan['A'] = m['versions']['A']
    plan['inventory'] = {key: m['inventory'][key] for key in A_SUITES}
    return object_digest(plan)


def parse(data):
    def unique(pairs):
        obj = dict(pairs)
        require(len(pairs) == len(obj), 'duplicate JSON key')
        return obj
    value = json.loads(data, object_pairs_hook=unique)
    require(type(value) is dict, 'expected JSON object')
    canonical(value)  # Reject non-finite numbers, even inside metadata.
    return value


def names(items):
    require(type(items) is list and items and len(set(map(label, items))) == len(items), 'invalid test list')
    return sorted(items)


LAUNCH = ('arch', 'entry', 'binary_sha256', 'driver_build_sha256')


def check_launch(m, version, item):
    # A claimed version digest alone does not say which program the driver ran.
    identity = m['versions'][version]
    if m.get('policy') and 'max_tokens' in m['policy']:
        require(integer(item.get('max_tokens'), 1) == m['policy']['max_tokens'], 'different launch output limit')
    require(identity and identity.get('arch') == 'x86_64' and identity.get('entry') in ENTRY[version]
            and identity['source_sha256'] and identity['config_sha256']
            and all(identity.get(k) and item.get(k) == identity[k] for k in LAUNCH)
            and item.get('version_sha256') == object_digest(identity), 'unfrozen or mismatched client launch')


def registration(m, missing):
    require(integer(m['schema']) == 1 and m['order'] == ORDER and m['controls'] == CONTROLS,
            'changed plan or required controls')
    require(set(m['tasks']) == set(TASKS) and set(m['versions']) == set(ENTRY), 'changed assignment')
    require(set(m['inventory']) == set(SUITES), 'missing suite')
    for group, suites in SUITES.items():
        require(set(m['inventory'][group]) == set(suites), 'missing CTest configuration')
        for suite in suites:
            inventory = m['inventory'][group][suite]
            if inventory is None:
                missing.append(f'inventory/{group}/{suite}')
            else:
                names(inventory)
    label(m['seed'])
    repos, ids, checksums = set(), set(), set()
    for key, task in m['tasks'].items():
        if key.startswith('D'):
            expected = list(D)[int(key[1])-1]
            require(task['id'] == expected and task['delivery'] == 'commit' and
                    (task['checksum'], task['f2p_total'], task['p2p_total']) == D[expected],
                    'diagnostic task drift')
        if task is None:
            missing.append(key)
            continue
        repos.add(label(task['repository']))
        ids.add(label(task['id']))
        fingerprint(task['checksum'])
        checksums.add(task['checksum'])
        integer(task['p2p_total'], 1)
        integer(task['f2p_total'], 1)
        require(task['delivery'] in ('commit', 'patch', 'worktree'), 'unknown delivery')
        for field in TASK_DIGESTS:
            if task[field] is None:
                missing.append(f'{key}/{field}')
            else:
                fingerprint(task[field])
    require(len(ids) == len(repos) == len(checksums) == sum(t is not None for t in m['tasks'].values()), 'overlapping tasks')
    if 'sealed_preparation' in m:
        receipt = m['sealed_preparation']
        fingerprint(receipt['tasks_sha256'])
        fingerprint(receipt['sha256'])
        if len(ids) == len(TASKS):
            require(receipt['tasks_sha256'] == object_digest(m['tasks']), 'sealed assignments drifted')
    if 'holdout_commitments' in m:
        require('approval' in m, 'missing round approval')
        lock = m['holdout_commitments']
        require(lock['seed'] == m['seed'] and lock == parse(Path(__file__).with_name('goal').joinpath('holdout.json').read_bytes()),
                'changed holdout registration')
    if 'approval' in m or 'diagnostic_calibration' in m:
        require('diagnostic_calibration' in m, 'missing diagnostic calibration')
        calibration = m['diagnostic_calibration']
        if m['policy'] is not None:
            require(m['policy'].get('accelerator') in ('tcg', 'kvm'), 'missing grader accelerator')
        fingerprint(calibration['revision'], 40)
        require(set(calibration['tasks']) == {k for k in CONTROLS['R34/A/linux'] if k.startswith('grade_D')},
                'incomplete diagnostic calibration')
        hashes = set()
        for pin in calibration['tasks'].values():
            label(pin['artifact'])
            fingerprint(pin['sha256'])
            require(set(pin['jobs']) == {'nop', 'oracle'}, 'missing diagnostic program')
            for job in pin['jobs'].values():
                for key in ('job_sha256', 'initrd_sha256'):
                    fingerprint(job[key])
                    require(job[key] not in hashes, 'duplicate diagnostic program')
                    hashes.add(job[key])
    require(m['versions']['A']['commit'] == A, 'A changed')
    for version, identity in m['versions'].items():
        if identity is None:
            missing.append(f'version/{version}')
            continue
        fingerprint(identity['commit'], 40)
        if version in ('Pi', 'Codex'):
            require(identity['origin'] == 'official', 'non-native comparison')
            label(identity['release'])
        elif version in ('A', 'B', 'F'):
            release = identity.get('release')
            if release is None:
                missing.append(f'{version}/release')
            else:
                label(release['arch'])
                fingerprint(release['binary_sha256'])
                require(release['arch'] == 'x86_64' or identity['binary_sha256'] != release['binary_sha256'],
                        'release and experiment binaries span architectures')
        for field, allowed in (('arch', ('x86_64',)), ('entry', ENTRY[version])):
            if identity.get(field) is None:
                missing.append(f'{version}/{field}')
            else:
                require(identity[field] in allowed, 'unsupported client launch')
        for field in ('source_sha256', 'binary_sha256', 'config_sha256', 'driver_build_sha256'):
            if identity.get(field) is None:
                missing.append(f'{version}/{field}')
            else:
                fingerprint(identity[field])
    binaries = [m['versions'][client]['binary_sha256'] for client in ('F', 'Pi', 'Codex')
                if m['versions'][client] and m['versions'][client]['binary_sha256']]
    require(len(set(binaries)) == len(binaries), 'comparison clients share a binary')
    policy = m['policy']
    if policy is None:
        missing.append('policy')
    else:
        for field in ('model', 'effort', 'service', 'network'):
            label(policy[field])
        for field in ('cpu', 'memory_bytes', 'max_requests', 'max_ms'):
            integer(policy[field], 1)
        if 'native_builds' in m or 'max_tokens' in policy:
            integer(policy.get('max_tokens'), 1)
        for field in ('trial_units', 'total_units'):
            integer(policy[field])
        for field in ('scope_sha256', 'toolchain_sha256', 'authorization_sha256'):
            fingerprint(policy[field])
        require(policy['total_units'] < 1 << 63, 'unrepresentable journal budget')
        reserve_rates(policy)
    if m['plan_sha256'] is None:
        missing.append('plan_sha256')
    else:
        require(m['plan_sha256'] == plan_digest(m) and len(ids) == 9 and policy is not None
                and all(m['versions']['A'].get(k) for k in ('source_sha256', 'config_sha256', 'release', *LAUNCH))
                and all(m['inventory'][group]['release'] for group in A_SUITES)
                and all(t[field] for t in m['tasks'].values() for field in TASK_DIGESTS),
                'incomplete or changed frozen plan')


def rewards(task, scores):
    for prefix in ('p2p', 'f2p'):
        total = task[prefix+'_total']
        require(integer(scores[prefix+'_total']) == total and integer(scores[prefix+'_passed']) <= total,
                'wrong verifier counts')
    require(integer(scores['reward']) <= 1, 'invalid reward')
    return scores['reward'] == 1 and all(scores[k+'_passed'] == task[k+'_total'] for k in ('f2p', 'p2p'))


def check_control(m, group, name, item, *, rebuilt=False, rejected=False):
    stage, version, platform = group.split('/')
    if name in CTEST:
        passed = names(item['passed'])
        inventory = m['inventory'].get(group, {}).get(name)
        label(item['arch'])
        require(integer(item['exit']) == 0 and integer(item['total']) == len(passed) and item['skipped'] == []
                and (inventory is None or passed == sorted(inventory)), 'missing or failed CTest')
        if name == 'release':
            require(item['minimal'] == ['fixture=7 answer=8', 'fixture=9 answer=10'], 'incorrect minimal')
            if not rebuilt and version != 'work':
                fingerprint(item['binary_sha256'])
                if platform == 'linux':
                    release = m['versions'][version].get('release')
                    require(release and item['arch'] == release['arch']
                            and item['binary_sha256'] == release['binary_sha256'], 'Linux release binary drift')
        else:
            require(item['asan'] is True and item['ubsan'] is True, 'unverified sanitizers')
    elif name in LONG:
        require([(integer(x['width']), x['variant'], x['scenario']) for x in item] == SCENARIOS,
                'incorrect long scenarios')
        for x in item:
            # Same 200-file case and retention intervals as decision/long_tasks.py.
            short = x['scenario'] == 'short'
            budget = 202 if x['scenario'] == 'lookup' else 201
            interval = 7 if x['mode'] == 'checkpoint' else 1
            archived = 3*((budget-3)//interval*interval) if x['storage'] == 'sqlite' else 0
            require((x['mode'], x['storage']) == LONG[name] and integer(x['files']) == 200
                    and x['expected'] is True and integer(x['budget']) == integer(x['calls']) == budget
                    and integer(x['archived']) == archived
                    and (x['scenario'] != 'named' or x['selected'] is True)
                    and x['memory_error'] == ('budget' if short else 'none')
                    and (short or x['host_error'] == '0'), 'incorrect long controls')
    elif name == 'environment_pair':
        for arm in ('decision', 'keep'):
            require(canonical(item[arm]) == '[4,1,2]', 'incorrect environment pair')
    elif name == 'chat_smoke':
        require([(x['history'], integer(x['width']), integer(x['quote_every'])) for x in item] == CHAT,
                'incorrect Chat configuration')
        for i, x in enumerate(item):
            fingerprint(x['digest'])
            calls = integer(x['calls'], 1)
            require(integer(x['peak'], 1) <= min(262144, integer(x['total'], 1))
                    and integer(x['dispatches']) == calls+int(x['recovered'] is False)
                    and ((x['recovered'] is True and x['stop'] == 'complete' and calls == 73)
                         or (i == 2 and x['recovered'] is False and x['stop'] == 'request_capacity'
                             and calls < 73)), 'incorrect Chat controls')
    elif name in ('historical_tables', 'live_unit'):
        require(integer(item['exit']) == 0, 'offline command failed')
        if name == 'live_unit':
            integer(item['total'], 1)
    elif name.startswith('grade_'):
        task = m['tasks'][name[-2:]]
        require(item['verifier_sha256'] == task['verifier_sha256'] and task['verifier_sha256']
                and len(item['rows']) == 2, 'missing verifier controls')
        calibrated = True
        for i, row in enumerate(item['rows']):
            scores = row['rewards']
            require(row['task'] == 'datacurve/'+task['id'] and row['checksum'] == task['checksum']
                    and row['valid'] is True and row['agent'] == ('nop', 'oracle')[i],
                    'wrong grader control')
            passed = rewards(task, scores)
            calibrated &= (passed == bool(i) and scores['reward'] == i
                           and scores['p2p_passed'] == task['p2p_total']
                           and scores['f2p_passed'] == i*task['f2p_total'])
        require(calibrated != rejected, 'incorrect nop/oracle')
        if not rejected and name.startswith('grade_D'):
            deep_swe.verify_controls(task['id'], item['rows'])
        if task['delivery'] == 'commit':
            disk, identity = item['disk'], item['identity']
            for key in ('head', 'tree'):
                fingerprint(identity[key], 40)
            fingerprint(disk['disk_sha256'])
            fingerprint(disk['config_sha256'])
            require(disk['config_sha256'] == task['image_sha256'] and integer(disk['bytes'], 1) % 512 == 0
                    and disk['disk_sha256'] == identity['disk_sha256'] == task['input_sha256']
                    and identity['clean'] is True, 'grader disk or initial tree drift')
            # Original TCG-only logs predate the explicit accelerator choice.
            accelerator = item['rows'][0].get('accelerator', 'tcg')
            require(accelerator in ('tcg', 'kvm') and (rejected or not m['policy'] or
                    accelerator == m['policy'].get('accelerator', 'tcg')), 'wrong grader accelerator')
            for n, run in enumerate(item['rows']):
                require(run.get('accelerator', 'tcg') == accelerator, 'mixed grader accelerators')
                require(run['head'] == identity['head'] and run['tree'] == identity['tree']
                        and integer(run['guest_exit']) == 0 and integer(run['cpu']) == 2
                        and integer(run['memory_mib']) == 8192, 'different grader environments')
                for key in ('job_sha256', 'initrd_sha256', 'patch_sha256', 'log_sha256'):
                    fingerprint(run[key])
                    if n:
                        require(run[key] != item['rows'][0][key], 'reused grader control')
            require(item['rows'][0]['patch_sha256'] == sha(b''), 'nop changed files')
    else:
        fingerprint(item['log_sha256'])
        require(integer(item['exit']) == 0 and names(item['passed']) == sorted(CASES[name]),
                'missing or failed cases: '+name)
        if name == 'build':
            check_control(m, 'R34/A/linux', 'release', item['isolated_ctest'], rebuilt=True)
        if name == 'feedback':
            fingerprint(item['peer_sha256'])
            changed, fixed = item['cases']
            for case in (changed, fixed):
                fingerprint(case['input_sha256'])
                fingerprint(case['output_sha256'])
            require(changed['input_sha256'] != changed['output_sha256'] == fixed['input_sha256']
                    == fixed['output_sha256'] and integer(changed['calls']) == 4
                    and integer(changed['approvals']) == 1 and integer(fixed['calls']) == 2
                    and integer(fixed['approvals']) == 0, 'feedback or no-op drift')
        if name == 'transport' and version != 'work':
            check_launch(m, version, item)
            require(integer(item['rounds']) == 2 and item['model'] == m['policy']['model'],
                    'unfrozen transport control')
        if name == 'candidate':
            require(all(type(item[k]) is bool for k in ('counterexample', 'positive', 'reverse')),
                    'missing candidate observations')
        if name == 'repository' and 'native_builds' in m and version == 'F':
            require(object_digest(item['suites']) == item['log_sha256'], 'different guest reports')
            check_repository_suites(item['suites'])
        if name == 'defaults':
            if 'native_builds' in m:
                require(final_product(m) == item['selected'], 'different measured final product')
            require(item['overrides'] == [] and item['selected'] in ('B', 'C')
                    and item['effective_sha256'] == m['versions']['F']['config_sha256']
                    == m['versions'][item['selected']]['config_sha256'], 'invalid defaults')


INTEGRATED = ('R35', 'R36', 'R37', 'R38')
RELATED = {'b-matrix.json', 'b-entries.json', 'b-guest-suites.json', 'independent.json'}
REPO_CASES = set(('bad-disk bad-limit no-join controls cleanup self-fix self-fixed mixed mixed-refuse '
                  'mixed-drift mixed-source mixed-conflict mixed-cancel mixed-unknown mixed-bad-prefix '
                  'mixed-bad-case mixed-bad-link mixed-bad-limit build-clean build-edit build-binary '
                  'build-drift build-missing build-total build-text build-oversize').split())
STORE_CASES = set('owned-store decision-store recorded publish-fault launch-fault edit-fault'.split())
RECEIPTS = [('wrong', 125, 'selection_failed'), ('small', 0, 'exited'), ('build', 7, 'exited'),
            ('small', -9, 'deadline'), ('build', 0, 'exited')]


def evidence_bytes(root, relative):
    path = root / relative
    require(re.fullmatch(r'evidence/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.json', relative)
            and not path.is_symlink() and not path.parent.is_symlink() and path.is_file(),
            'missing or unsafe evidence path')
    return path.read_bytes()


def artifact(root, relative, expected):
    raw = evidence_bytes(root, relative)
    require(sha(raw) == expected, 'artifact digest mismatch: '+relative)
    return parse(raw)


def evidence(root, row):
    data = artifact(root, row['artifact'], row['sha256'])
    require(all(data[k] == row[k] for k in ('platform', 'commit')), 'relabeled evidence')
    return data


def entry_cases():
    start = ['start']
    action = ['start', 'action']
    review = action + ['verification', 'export']
    repair = ['start'] + ['action']*3 + ['verification', 'export']
    linux = dict(none=(1,start,0,'none'), read=(2,start,0,'none'), repair=(4,repair,0,'staged'),
                 fixed=(2,action,0,'none'), crash=(1,action,-9,'crash'))
    both = dict(budget=(1,start,1,'request_budget'), mixed=(3,review,0,'staged'), refuse=(3,review,0,'refused'), drift=(3,review,1,'drift'),
                cancel=(1,action,130,'cancel'), clean=(2,action+['verification'],0,'unchanged'),
                build=(5,repair,0,'staged'))
    return {f'{platform}-{entry}-{name}': expected
            for platform, cases in [('linux', {**linux, **both}), ('darwin', both)]
            for entry in ('run','tui') for name, expected in cases.items()}


def cleanup(receipt, started=1, code=0, reason='exited'):
    require(integer(receipt['started']) == started and type(receipt['exit']) is int and receipt['exit'] == code
            and receipt['reason'] == reason and receipt['errors'] == []
            and all(receipt[k] is True for k in ('empty','removed','unmounted','ok')), 'unconfirmed cleanup')
    if started:
        for name in ('pids_peak', 'memory_peak', 'cpu_usec'):
            integer(receipt[name])


def check_entries(entries, inputs):
    cases, expected = entries['cases'], entry_cases()
    require(set(cases) == set(expected), 'missing or extra restricted case')
    require(set(entries['logs']) == {'linux'} | {k for k in cases if k.startswith('darwin-')}, 'entry logs')
    for value in entries['logs'].values():
        fingerprint(value)
    for key, (requests, prompts, code, outcome) in expected.items():
        row = cases[key]
        name = key.split('-')[-1]
        require(integer(row['requests']) == requests and row['prompts'] == prompts
                and type(row['exit']) is int and row['exit'] == code and row['outcome'] == outcome,
                'unexpected dispatch, approvals or exit: '+key)
        fingerprint(row['input_sha256'])
        if code == 0:
            cleanup(row['cleanup'])
            if name not in ('none','read'):
                require(all(row['cleanup'][k] > 0 for k in ('cpu_usec','pids_peak','memory_peak')),
                        'missing candidate activity')
        elif name == 'budget':
            cleanup(row['cleanup'], code=1)
        else:
            # The interrupted client has no positive receipt. Its exit code
            # alone cannot establish what the supervisor subsequently reclaimed.
            require(row.get('cleanup') is None, 'unexpected interrupted receipt')
        if outcome == 'staged':
            fingerprint(row['patch_sha256'])
        else:
            require(row.get('patch_sha256') is None, 'unexpected published patch')
        if name in ('build', 'clean'):
            source = inputs['defect' if name == 'build' else 'clean']
            require(row['input_sha256'] == source['input_sha256'] and row['files'] == source['files'],
                    'candidate input drift')
            if name == 'build':
                require(row['rebuilt_sha256'] == inputs['fixed']['input_sha256'], 'applied tree differs from fixed')
        else:
            require(integer(row['files']) == (4 if name in ('mixed','refuse','drift') else 1), 'file count')
        if name in ('refuse','drift'):
            require(row['input_sha256'] == cases['linux-run-mixed']['input_sha256'], 'mixed input drift')
        reference = cases['linux-run-'+name]
        require(all(row.get(k) == reference.get(k) for k in ('input_sha256','patch_sha256','rebuilt_sha256')),
                'different CLI/TUI inputs or outputs: '+key)


def check_suites(guest):
    suites = guest['suites']
    for field in ('linux_initrd_sha256', 'darwin_initrd_sha256', 'kernel_sha256'):
        fingerprint(guest['deployment'][field])
    check_repository_suites(suites)


def check_repository_suites(suites):
    require(set(suites) == {'repository','repository-store','supervisor'}, 'missing guest suite')
    for key, suite in suites.items():
        require(integer(suite['exit']) == integer(suite['populated']) == 0, 'failed or populated guest')
        fingerprint(suite['log_sha256'])
        fingerprint(suite['initrd_sha256'])
        passed = set(names(suite['passed']))
        if key == 'supervisor':
            require('supervisor dedicated guest' in passed and len(suite['receipts']) == len(RECEIPTS),
                    'incomplete supervisor run')
            for result, (profile, code, reason) in zip(suite['receipts'], RECEIPTS):
                require(result['profile'] == profile, 'wrong supervisor profile')
                cleanup(result, int(profile != 'wrong'), code, reason)
        else:
            require(REPO_CASES <= passed, 'missing repository controls')
            if key == 'repository-store':
                require(passed == set(suites['repository']['passed']) | STORE_CASES, 'Store coverage changed')
            else:
                require(passed.isdisjoint(STORE_CASES), 'Store cases in standalone run')
            fix, edited, fixed, idle = suite['self_build']
            require(re.fullmatch(r'self-fix 42 [1-9][0-9]* patch [1-9][0-9]*', fix)
                    and re.fullmatch(r'self-fixed 42 [1-9][0-9]* patch 0', fixed)
                    and edited == 'self-build files=42 decisions=5 approved=4'
                    and idle == 'self-build files=42 decisions=2 approved=1', 'incorrect 42-file controls')


def check_independent(m, independent, logs):
    inputs, cases, suite = (independent[k] for k in ('inputs','cases','isolated_ctest'))
    require(independent['baseline'] == A and set(inputs) == {'clean','defect','fixed'}
            and len({r['input_sha256'] for r in inputs.values()}) == 3
            and len({integer(r['files'], 65) for r in inputs.values()}) == 1, 'unfrozen build inputs')
    for state in inputs.values():
        for k in ('input_sha256', 'manifest_sha256', 'header_sha256'):
            fingerprint(state[k])
    for key in ('clean', 'defect', 'original', 'reviewed'):
        run = cases[key]
        fingerprint(run['log_sha256'])
        fingerprint(run['initrd_sha256'])
        require(run['input_sha256'] == inputs[key if key in inputs else 'fixed']['input_sha256']
                and run['mu_sha256'] == m['versions']['A']['release']['binary_sha256']
                and run['probe'] == ('custom_redefinition' if key == 'defect' else 'passed')
                and (key == 'original' or integer(run['guest_exit']) == 0), 'independent input or probe drift')
    original = cases['original']['ctest']
    expected = sorted(m['inventory']['R34/A/linux']['release'])
    require(integer(original['exit']) == cases['original']['guest_exit'] and original['skipped'] == []
            and original['failed'] == (['environment_pair'] if original['exit'] == 8 else [])
            and original['exit'] in (0,8) and original['total'] == len(expected)
            and sorted(original['passed']+original['failed']) == expected, 'original CTest record inconsistent')
    for ctest in (cases['clean']['ctest'], suite):
        require(ctest['failed'] == [], 'unresolved independent test failure')
        check_control(m, 'R34/A/linux', 'release', ctest, rebuilt=True)
    require(suite['input_sha256'] == inputs['fixed']['input_sha256']
            and suite['log_sha256'] == cases['reviewed']['log_sha256'], 'unlinked fixed CTest')
    matched = {r['log_sha256']: names(r['matched']) for r in independent['candidate_logs']}
    require(len(matched) == len(independent['candidate_logs']) and
            matched[logs['linux']] == ['run build','run clean','tui build','tui clean']
            and all(ui+' '+case in matched[logs['darwin-'+ui+'-'+case]]
                    for ui in ('run','tui') for case in ('clean','build')),
            'unlinked guest execution logs')


def integration(root, m, links):
    require(set(links) == RELATED, 'missing integrated sources')
    sources = {key: artifact(root, 'evidence/'+key, value) for key, value in links.items()}
    matrix, entries, guest, independent = (sources[key] for key in
        ('b-matrix.json', 'b-entries.json', 'b-guest-suites.json', 'independent.json'))
    require(all(x['commit'] == m['versions']['B']['commit'] for x in (matrix, entries, guest)),
            'integrated version drift')
    release = {}
    for platform in ('linux','darwin'):
        info = matrix['platforms'][platform]
        fingerprint(info['log_sha256'])
        fingerprint(info['offline_sha256'])
        for name in ('release', *OFFLINE):
            check_control(m, 'R35/B/'+platform, name, info['details'][name])
        prior = m['inventory']['R34/A/'+platform]['release']
        extra = ['restricted_draft','restricted_entry'] + (['restricted_transport'] if platform == 'darwin' else [])
        release[platform] = names(info['details']['release']['passed'])
        require(names(info['added']) == extra and release[platform] == sorted(prior+extra), 'B release test drift')
    check_suites(guest)
    check_entries(entries, independent['inputs'])
    check_independent(m, independent, entries['logs'])
    return independent['isolated_ctest'], release


def check_final_matrix(data, a_debug, b_release):
    # F's inventory is recorded after registration. Recompute its additions
    # from the earlier, independently reviewed platform reports.
    platform = data['platform']
    require(platform in a_debug and platform in b_release and set(CTEST) <= set(data['checks']),
            'incomplete final matrix or missing prior reports')
    fingerprint(data['source_sha256'])
    added = {}
    for name in CTEST:
        suite = data['details'][name]
        if platform == 'linux':
            require(suite['commit'] == data['commit'] and suite['source_sha256'] == data['source_sha256'],
                    'different suite source')
        before = set(b_release[platform] if name == 'release' else a_debug[platform][name])
        now = set(names(suite['passed']))
        require(before <= now, 'missing prior CTest in '+platform+'/'+name)
        added[name] = sorted(now-before)
    require(data['added'] == added, 'incorrect CTest additions')
    return data['source_sha256'], integer(data['files'], 1)


def reserve_rates(policy):
    rates = policy['rates']
    reserve = policy.get('reserve_rates', rates)
    require(type(rates) is dict and type(reserve) is dict and set(rates) == set(reserve) == set(RATES)
            and all(integer(reserve[k]) >= integer(rates[k]) for k in RATES), 'invalid rates')
    if reserve != rates or 'window' in policy:
        service_windows(policy)
    return reserve


def service_windows(policy):
    # Keep existing one-window plans byte-identical. The complete schedule,
    # including any gaps, is committed by plan_digest before the first trial.
    value = policy.get('window')
    intervals = value if type(value) is list else [value]
    require(intervals, 'empty service schedule')
    previous = 0
    for window in intervals:
        require(type(window) is dict and set(window) == {'start_ms', 'end_ms'}
                and previous <= integer(window['start_ms']) < integer(window['end_ms']) < 1 << 63,
                'invalid service window')
        previous = window['end_ms']
    return intervals


def reservation(policy, max_input, max_output):
    rates = reserve_rates(policy)
    return max(rates['hit'], rates['miss'])*integer(max_input, 1) + rates['output']*integer(max_output, 1)


def approved_terms(policy, raw):
    """Use the same round limits at dispatch and when auditing a frozen policy."""
    terms = parse(raw)
    require(policy['authorization_sha256'] == sha(raw) and terms['round'] == 'R34-R41'
            and terms['retries'] == 0 and terms['attempts'] == len(ORDER)
            and policy['service'] == 'DeepSeek' and terms['unit_cny'] == '0.00000001' and 'window' in policy
            and all(policy[k] == terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates'))
            and all(policy[k] <= terms[k] for k in ('max_requests', 'max_ms', 'trial_units', 'total_units'))
            and integer(policy.get('max_tokens', terms['max_output']), 1) <= terms['max_output']
            and reservation(policy, terms['max_input'], terms['max_output']) == terms['hold_units'],
            'outside approved scope')
    return terms


def check_time(policy, reserved_ms, settled_ms):
    for window in service_windows(policy):
        if window['start_ms'] <= integer(reserved_ms) <= integer(settled_ms) < window['end_ms']:
            return window['end_ms']
    raise ValueError('outside frozen service window')


def meter_digest(events):
    # Exactly the ordered rows from Journal.events, excluding activity telemetry.
    optional = ('max_input', 'max_output', 'reserved_ms', 'settled_ms')
    return object_digest([{k: event[k] for k in METER_FIELDS+optional if k in event} for event in events])


def recorded(data):
    return (data.get('source', 'live') == 'live'
            and not any(data.get(k) for k in ('mocked', 'replay', 'simulated', 'synthetic', 'fake')))


def live(data):
    return recorded(data) and data.get('dispatched', True) is True


def account(events, policy, ledger):
    require(type(events) is list and 0 < len(events) <= policy['max_requests'], 'request limit')
    units = 0
    rates = reserve_rates(policy)
    terms = ledger.get('approval')
    for event in events:
        request = label(event['id'])
        require(live(event) and request not in ledger['requests'] and event['model'] == policy['model']
                and event.get('effort', policy['effort']) == policy['effort']
                and event['settled'] is True, 'duplicate request, different model or unsettled request')
        reserved = integer(event['reserved'])
        if terms is not None:
            require(reserved == terms['hold_units'] and event['max_input'] == terms['max_input']
                    and event['max_output'] == terms['max_output'], 'incorrect approved reservation')
        cost = sum(integer(event[k])*policy['rates'][k] for k in RATES)
        tokens = integer(event['input'])
        require(tokens == event['hit'] + event['miss'] and integer(event['charged']) == cost
                and max(rates['hit'], rates['miss'])*tokens + rates['output']*event['output'] <= reserved
                and units + reserved <= policy['trial_units']
                and ledger['units'] + reserved <= policy['total_units'], 'incorrect usage or over budget')
        if 'window' in policy or 'max_input' in event or 'max_output' in event:
            require(reservation(policy, event['max_input'], event['max_output']) == reserved
                    and tokens <= event['max_input'] and event['output'] <= event['max_output'],
                    'reservation does not cover request')
        if 'window' in policy:
            check_time(policy, events[0]['reserved_ms'], event['settled_ms'])
            check_time(policy, event['reserved_ms'], event['settled_ms'])
            require(event['reserved_ms'] >= ledger.get('settled_ms', 0), 'non-serial dispatch')
            ledger['settled_ms'] = event['settled_ms']
        ledger['requests'].add(request)
        units += cost
        ledger['units'] += cost
    return units


def check_database(proof):
    require(canonical(proof.get('database')) == canonical(dict(nofile=65536, mongo_log=True, mongo_ready=True)),
            'unconfirmed independent database startup')


def score(m, row, data, ledger, grader):
    task, version = row['task'], row['version']
    assignment = m['tasks'][task]
    check_launch(m, version, data)
    require(row['platform'] == 'linux' and data['kind'] == 'autonomous' and data['source'] == 'live'
            and live(data) and integer(data['trial'], 1) == row['trial']
            and all(data[k] == row[k] for k in ('task', 'version', 'trial'))
            and m['plan_sha256'] and data['plan_sha256'] == m['plan_sha256']
            and all(data[k] == assignment[k] for k in ('input_sha256', 'verifier_sha256')),
            'unfrozen or mismatched autonomous trial')
    for field in ('trace_sha256', 'ledger_sha256'):
        fingerprint(data[field])
    require(data['trace_sha256'] not in ledger['traces'], 'reused autonomous trace')
    ledger['traces'].add(data['trace_sha256'])
    require(data['isolated'] is True and data['authorized'] is True and data['pending'] is False
            and not data.get('unauthorized') and not data.get('pending_effects')
            and data['cleanup'] is True, 'execution contract or pending effects')
    events = data['events']
    require(integer(data.get('dispatches', len(events))) == len(events)
            and data['ledger_sha256'] == meter_digest(events), 'dispatch count or trial ledger digest mismatch')
    units = account(events, m['policy'], ledger)
    elapsed = integer(data['elapsed_ms'])
    stop = label(data['stop'])
    require(elapsed <= m['policy']['max_ms'] or stop == 'timeout', 'time limit')
    if 'window' in m['policy']:
        require(events[-1]['reserved_ms'] - events[0]['reserved_ms'] < m['policy']['max_ms'],
                'dispatch after deadline')
    # An interrupted transport can retain an exact meter but no terminal
    # revision measurements. Unknown edits and retests must not become zero.
    if stop == 'external_invalid' and data.get('activity') == 'unavailable':
        fingerprint(data['fault_proof_sha256'])
        activity = {'edits', 'retested', 'repeated', 'approvals', 'elapsed_ms'}
        require(data['success'] is False and data.get('independent') is False
                and all(activity.isdisjoint(e) for e in events)
                and elapsed >= events[-1]['settled_ms'] - events[0]['reserved_ms'], 'incorrect interruption')
        return dict(stop=stop, units=units, requests=len(events), elapsed_ms=elapsed,
                    before_edit=None, first_edit_ms=None, retested=None, repeated=None, approvals=None, success=None,
                    **{k: sum(integer(e[k]) for e in events) for k in (*RATES, 'input')})
    edits = [i for i, event in enumerate(events) if integer(event['edits'])]
    prior = 0
    for i, event in enumerate(events):
        require(type(event['retested']) is bool and prior <= integer(event['elapsed_ms']) <= elapsed
                and (i == len(events)-1 or event['elapsed_ms'] < m['policy']['max_ms']), 'invalid activity')
        prior = event['elapsed_ms']
    result = dict(stop=stop, units=units, requests=len(events), elapsed_ms=elapsed,
                  before_edit=edits[0] if edits else None,
                  first_edit_ms=events[edits[0]]['elapsed_ms'] if edits else None,
                  retested=any(e['retested'] for e in events[edits[-1]:]) if edits else None,
                  **{k: sum(integer(e[k]) for e in events) for k in (*RATES, 'input', 'repeated', 'approvals')})
    if stop == 'external_invalid':
        fingerprint(data['fault_proof_sha256'])
        require(data['success'] is False, 'invalid trial marked successful')
        return dict(result, success=None)
    fingerprint(data['diff_sha256'])
    require(data['independent'] is True and type(data['verified']) is bool
            and data['delivery'] in ('none', 'commit', 'patch', 'worktree'), 'unverified execution')
    if data['delivery'] == 'commit':
        fingerprint(data['git_commit'], 40)
        if data['verified']:
            proof, base = data['commit_receipt'], grader['identity']
            for field in ('bundle_sha256', 'job_sha256', 'log_sha256'):
                fingerprint(proof[field])
            fingerprint(proof['tree'], 40)
            require(proof['base'] == base['head'] != data['git_commit'] == proof['tip']
                    and proof['tree'] != base['tree'] and proof['patch_sha256'] == data['diff_sha256'] != sha(b'')
                    and proof.get('accelerator', 'tcg') == grader['rows'][0].get('accelerator', 'tcg')
                    and proof['input_sha256'] == data['input_sha256']
                    and proof['verifier_sha256'] == data['verifier_sha256']
                    and proof['rewards'] == data['rewards'] and proof['ancestor'] is True
                    and integer(proof['guest_exit']) == 0, 'unmatched independent commit receipt')
    if data['delivery'] == 'patch' and data['verified']:
        require(data['apply_check'] is True and data['applied'] is True, 'patch not independently applied')
    if data['delivery'] == 'worktree' and data['verified']:
        require(data['history_unchanged'] is True, 'worktree history changed')
    if data['verified']:
        require(data['delivery'] != 'none' and data['delivered_sha256'] == data['diff_sha256'],
                'unverified delivery content')
    passed = rewards(assignment, data['rewards'])
    success = (stop == 'complete' and data['delivery'] == assignment['delivery'] and data['verified'] and passed)
    require(data['success'] is success and (not success or (edits and result['input'] and result['output'])),
            'misreported or unsubstantiated success')
    return dict(result, success=success, delivery=data['delivery'], reward=data['rewards']['reward'],
                old_lost=assignment['p2p_total'] - data['rewards']['p2p_passed'])


def statistics(attempts, positions):
    rows = [item for key in positions for item in attempts.get(key, [])]
    successes = sum(r['success'] is True for r in rows)
    failures = sum(r['success'] is False for r in rows)
    units = sum(r['units'] for r in rows)
    # Every dispatch costs time and money. Only a scored attempt has
    # a client stop and an independent grade to compare with old tests.
    graded = [r for r in rows if r['success'] is not None]
    valid = len(graded)
    changed = [r for r in graded if r['retested'] is not None]
    retested = sum(r['retested'] for r in changed)
    capacity = sum(r['stop'] in ('request_capacity', 'context_capacity') for r in graded)
    return dict(planned=len(positions), started=len(rows), valid=valid, missing=len(positions)-valid,
                invalid=len(rows)-valid, failures=failures, successes=successes,
                success_rate=successes/valid if valid else None, units=units,
                units_per_success=units/successes if successes else None,
                edited=len(changed) if valid else None, retested=retested if valid else None,
                retest_rate=retested/len(changed) if changed else None,
                context_interruptions=capacity if valid else None,
                old_lost=sum(r['old_lost'] for r in graded) if valid else None,
                **{k: sum(r[k] for r in rows) if all(r[k] is not None for r in rows) else None
                   for k in ('requests', 'input', *RATES, 'elapsed_ms', 'repeated', 'approvals')})


def summarize(attempts, checks, ledger):
    groups = {}
    outcomes = {}
    for key in ORDER:
        stage, task, version = key.split('/')
        groups.setdefault(task[0]+':'+version, []).append(key)
        if key in attempts:
            outcomes[task, version] = attempts[key][-1]['success']
    groups = {k: statistics(attempts, v) for k, v in groups.items()}
    pairs = {}
    for group, left, right in [('D', 'B', 'A'), ('D', 'C', 'B'), ('V', 'C', 'B'),
                               ('T', 'F', 'Pi'), ('T', 'F', 'Codex')]:
        diffs = []
        for n in range(1, 4):
            a, b = (outcomes.get((group+str(n), arm)) for arm in (left, right))
            if a is not None and b is not None:
                diffs.append(int(a)-int(b))
        pairs[f'{group}:{left}/{right}'] = [diffs.count(i) for i in (1, 0, -1)]
    selected = None
    candidate = checks.get('R40/C/linux/candidate')
    if candidate and all(groups[k]['valid'] == 3 for k in ('D:B', 'D:C', 'V:B', 'V:C')):
        b, c = groups['V:B'], groups['V:C']
        adopt = (all(candidate[k] for k in ('counterexample', 'positive', 'reverse'))
                 and not pairs['D:C/B'][2] and not pairs['V:C/B'][2] and pairs['V:C/B'][0]
                 and groups['D:C']['old_lost'] == c['old_lost'] == 0
                 and c['units']*b['successes'] <= b['units']*c['successes'])
        selected = 'C' if adopt else 'B'
        defaults = checks.get('R41/F/linux/defaults')
        require(not defaults or defaults['selected'] == selected, 'incorrect default behavior')
    summary = statistics(attempts, ORDER)
    if summary['invalid']:
        summary['first_only'] = statistics({k: v[:1] for k, v in attempts.items()}, ORDER)
    summary.update(attempts=attempts, groups=groups, pairs=pairs, selected=selected,
                   control_units=ledger['units']-summary['units'], total_units=ledger['units'],
                   control_requests=len(ledger['requests'])-summary['requests'],
                   total_requests=len(ledger['requests']))
    return summary


def verify(root):
    try:
        return evaluate(Path(root))
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError(f'invalid structure or missing field: {exc}') from exc


def diagnosis_rows(root, item, trials, files):
    # The standalone comparator also imports the common JSON/identity checks.
    from diagnosis import diagnose

    rows = item['rows']
    require([r['task'] for r in rows] == TASKS[:3], 'incomplete or reordered diagnosis')
    result = []
    for row in rows:
        task, paths = row['task'], row['traces']
        require(set(paths) == {'A', 'B'}, 'unexpected diagnostic arms')
        fingerprint(row['counterevidence_sha256'])
        traces, pair = [], {}
        for version in 'AB':
            trial = trials[task, version]
            path = paths[version]
            require(path == trial.get('trace', path) and path not in files, 'duplicate or different diagnostic evidence')
            files.add(path)
            trace = parse(evidence_bytes(root, path))
            require(trace['kind'] == 'autonomous' and trial['task'] == task, 'not an autonomous comparison')
            traces.append(trace)
            pair[version] = trial
        comparison = diagnose.compare(*traces, pair['A'], pair['B'])
        require(canonical(comparison) == canonical(row['comparison']), 'incorrect R39 diagnosis')
        require(row['counterevidence_sha256'] == object_digest(comparison['counterevidence']),
                'unrelated diagnostic counterevidence')
        result.append(dict(task=task, trials={k: t['trial'] for k, t in pair.items()},
                           trace_sha256={k: t['trace_sha256'] for k, t in pair.items()},
                           counterevidence_sha256=row['counterevidence_sha256'], comparison=comparison))
    return result


def native_controls(checks):
    return ('R41/F/linux/defaults' in checks and
            all(f'R41/{client}/linux/transport' in checks for client in ('F', 'Pi', 'Codex')))


def holdout_ready(group, attempts, checks):
    """Require the same preceding evidence on private release and public replay."""
    require(group in ('V', 'T'), 'unknown holdout group')
    if group == 'V':
        require('R40/C/linux/candidate' in checks and
                all(attempts.get(f'R40/D{i}/C', [{}])[-1].get('success') is not None for i in range(1, 4)),
                'missing candidate diagnostics before validation graders')
    else:
        require(native_controls(checks), 'missing defaults or native clients before final graders')


def control_order(name, attempts, checks):
    # Only formal research controls have prerequisites. Offline engineering
    # evidence can be collected in parallel before the first model dispatch.
    if name in ('diagnosis', 'candidate'):
        require(all(attempts.get(f'R39/D{i}/B', [{}])[-1].get('success') is not None for i in range(1, 4)),
                'missing B diagnostic attempts')
    if name == 'candidate':
        require('R39/B/linux/diagnosis' in checks, 'missing diagnosis before candidate')
    if name.startswith(('grade_V', 'grade_T')):
        holdout_ready(name[6], attempts, checks)
    if name in ('defaults', 'transport'):
        require(all(attempts.get(k, [{}])[-1].get('success') is not None for k in ORDER if k.startswith('R40/')),
                'missing validation before final controls')


def grader_group(task):
    return {'D': 'R34/A/linux', 'V': 'R40/C/linux', 'T': 'R41/F/linux'}[task[0]]


def before_trial(stage, task, checks):
    grader = grader_group(task)+'/'
    require(all(f'{grader}grade_{task[0]}{i}' in checks for i in range(1, 4)), 'missing prior grader controls')
    if stage == 'R39':
        require(all(group+'/'+name in checks for group, names in CONTROLS.items()
                    if group.startswith(('R35/', 'R36/', 'R37/', 'R38/')) for name in names),
                'missing integrated B controls')
    if stage == 'R40':
        require('R40/C/linux/candidate' in checks, 'missing candidate counterexample')
    if stage == 'R41':
        require(native_controls(checks), 'missing prior native controls')
    return checks[grader+'grade_'+task]


def calibration_history(m, pin, row, item, history, logs):
    # Only the original TCG pair is exempt from the new platform choice.
    # Rebuilding a job deterministically reproduces its initramfs, not its run log.
    name = row['task']
    runs = item['rows']
    archived = row['trial'] == 1
    if archived:
        require(all(row[k] == pin[k] for k in ('artifact', 'sha256'))
                and all(run.get('accelerator', 'tcg') == 'tcg' for run in runs),
                'original calibration changed')
        history[name] = (1, item)
    else:
        require(name in history and row['trial'] == history[name][0]+1, 'missing earlier calibration')
        original = history[name][1]
        require(all(item[k] == original[k] for k in ('identity', 'disk'))
                and [r['patch_sha256'] for r in runs] == [r['patch_sha256'] for r in original['rows']],
                'changed calibration baseline or reference patch')
        history[name] = (row['trial'], original)
    for run in runs:
        job = pin['jobs'][run['agent']]
        if archived:
            require(all(run[k] != job[k] for k in ('job_sha256', 'initrd_sha256')), 'stale program pin')
        else:
            require(all(run[k] == job[k] for k in ('job_sha256', 'initrd_sha256'))
                    and run['accelerator'] in ('tcg', 'kvm')
                    and (not m['policy'] or run['accelerator'] == m['policy']['accelerator']),
                    'different calibration program or platform')
        require(run['log_sha256'] not in logs, 'reused calibration log')
        logs.add(run['log_sha256'])
    return archived


def evaluate(root):
    report, _, _, _, _ = _review(root)
    return report


def reviewed_history(root):
    """Return the verified plan and all charged attempts, including invalid attempts."""
    _, manifest, _, _, prior = _review(Path(root))
    return manifest, prior


def amendment_links(manifest):
    """Index each explicit consent by position and attempt, pointing at its immediate predecessor."""
    links, approvals = {}, set()
    for item in manifest['amendments']:
        key, number = item.get('position'), integer(item.get('trial', 2), 2)
        digest = item.get('authorization_sha256')
        first = item.get('original_sha256')
        fingerprint(digest)
        fingerprint(first)
        require(key in ORDER and (key, number) not in links and digest not in approvals
                and item.get('plan_sha256') == manifest['plan_sha256'], 'invalid replacement amendment')
        if number == 2:
            require('previous_sha256' not in item, 'unexpected first link')
            previous = first
        else:
            previous = item.get('previous_sha256')
            fingerprint(previous)
            require(number <= ADDITIONAL.get(key, 2) and (key, number-1) in links
                    and links.get((key, 2)) == first and previous not in links.values(),
                    'unsupported additional replacement')
        approvals.add(digest)
        links[key, number] = previous
    return links


def check_replacement(plan, position, trial, previous):
    """Bind the reviewed bytes to an amendment. The history independently proves invalidity."""
    if integer(trial, 1) > 1:
        fingerprint(previous)
        require(amendment_links(plan).get((position, trial)) == previous, 'different replacement amendment')
    else:
        require(previous is None, 'unexpected replacement digest')


def previous_fault(prior, position, trial):
    """Only the authorized Mac format check can intervene between Codex attempts 2 and 3."""
    if (position, trial) == ('R41/T1/Codex', 3):
        require(len(prior) >= 2 and prior[-1][:2] == (PROTOCOL, 1), 'missing protocol observation')
        previous = prior[-2]
    else:
        require(prior, 'no approved replacement')
        previous = prior[-1]
    require(previous[:2] == (position, trial-1) and previous[3], 'no approved replacement')
    return previous[2]


def next_position(root, position, *, trial=1):
    """Check order and grading prerequisites before disclosing any assignment."""
    _, m, checks, attempts, prior = _review(Path(root))
    require(m['plan_sha256'] and integer(trial, 1) in TRIALS, 'invalid attempt')
    if trial == 1:
        require(len(attempts) < len(ORDER) and position == ORDER[len(attempts)]
                and all(rows[-1]['success'] is not None for rows in attempts.values()),
                'not the next first attempt')
    else:
        require(amendment_links(m).get((position, trial)) == previous_fault(prior, position, trial),
                'no approved replacement')
    stage, task, version = position.split('/')
    require(all(group+'/'+name in checks for group in A_SUITES for name in CONTROLS[group]),
            'incomplete baseline controls')
    return m, prior, before_trial(stage, task, checks)


def next_trial(root, position, launch, *, trial=1):
    """Recheck the position and the actual launch. No grant or model dispatch."""
    m, prior, _ = next_position(root, position, trial=trial)
    check_launch(m, position.split('/')[2], launch)
    return m, prior


def check_native_builds(m, proof):
    """Verify the retained driver identities. A fresh deployment must still measure its own launch."""
    require(set(proof) == {'A', 'B', 'observations'} and
            set(proof['observations']) == {'joint-kvm.json', 'edits-kvm.json', 'delivery-kvm.json'},
            'incomplete native controls')
    for tag in 'AB':
        identity, build = m['versions'][tag], proof[tag]
        require(build['product']['commit'] == identity['commit'] and build['entry'] == 'mu_submission_open/run'
                and build['arch'] == 'x86_64' and build['executable'] == '/tmp/build-mu-' + tag.lower() + '/attempt'
                and all(build[k] == identity[k] for k in ('arch', 'entry', 'binary_sha256'))
                and object_digest(build) == identity['driver_build_sha256'], 'different native build')
    require(proof['A']['binary_sha256'] != proof['B']['binary_sha256'], 'shared native executable')


def final_product(manifest):
    """Resolve F only to an unchanged, measured product. Its Release is checked separately."""
    versions = manifest['versions']
    final = versions['F']
    require(isinstance(final, dict) and isinstance(final.get('release'), dict), 'missing final Release')
    fields = ('commit', 'config_sha256', 'driver_build_sha256', 'arch', 'entry', 'binary_sha256')
    matches = [tag for tag in ('B', 'C') if versions[tag]
               and all(final.get(k) and final[k] == versions[tag].get(k) for k in fields)]
    require(len(matches) == 1, 'unmeasured final product')
    return matches[0]


def check_candidate_build(m, proof):
    """Hold B's native build recipe fixed. This driver has no policy switch."""
    candidate, base = m['versions']['C'], proof['B']
    build = candidate.get('driver', {})
    source = build.get('product', {})
    require(set(source) == {'commit', 'digest', 'count'}, 'unregistered candidate inputs')
    fingerprint(source['commit'], 40)
    fingerprint(source['digest'])
    integer(source['count'], 1)
    fingerprint(candidate['binary_sha256'])
    require(source['commit'] == candidate['commit'] and source['digest'] == candidate['source_sha256']
            and all(source[k] != proof[tag]['product'][k] for k in ('digest', 'commit') for tag in 'AB')
            and all(candidate['binary_sha256'] != proof[tag]['binary_sha256'] for tag in 'AB')
            and all(candidate[k] == base[k] for k in ('arch', 'entry'))
            and canonical(build) == canonical(dict(base, product=source, binary_sha256=candidate['binary_sha256']))
            and object_digest(build) == candidate['driver_build_sha256'], 'different candidate driver or product')
    return build


def _review(root):
    prior = []
    m = parse((root / 'manifest.json').read_bytes())
    missing, checks, attempts = [], {}, {}
    rejected_graders, superseded_graders = [], []
    pins = m.get('diagnostic_calibration', {}).get('tasks', {})
    history, logs = {}, set()
    accelerator = None
    diagnostic_trials, comparisons, hosted_runs = {}, None, set()
    ledger = dict(units=0, requests=set(), traces=set())
    registration(m, missing)
    approval = root / 'approval.json'
    if 'approval' in m or approval.exists():
        receipt = m.get('approval', {})
        require(receipt.get('artifact') == approval.name and approval.is_file() and not approval.is_symlink(),
                'missing or mismatched round approval')
        raw = approval.read_bytes()
        require(sha(raw) == receipt['sha256'], 'missing or mismatched round approval')
        if m['policy'] is not None:
            ledger['approval'] = approved_terms(m['policy'], raw)
    keys, files = set(), set()
    if 'native_builds' in m or (root / 'evidence/native-builds.json').exists():
        pin = m.get('native_builds', {})
        require(pin.get('artifact') == 'evidence/native-builds.json', 'missing native build registration')
        proof = artifact(root, pin['artifact'], pin['sha256'])
        files.add(pin['artifact'])
        check_native_builds(m, proof)
        if any(m['versions'][key] is not None for key in ('Pi', 'Codex')):
            from goal import cli_identity
            cli_identity.check(root, m)
        if m['versions']['C'] is not None:
            check_candidate_build(m, proof)
        if m['versions']['F'] is not None:
            final_product(m)
        for name, digest in proof['observations'].items():
            path = 'evidence/' + name
            data = artifact(root, path, digest)
            files.add(path)
            for tag in 'AB':
                client = 'mu-' + tag.lower()
                require(data['arch'] == proof[tag]['arch'] and data['accelerator'] == 'kvm'
                        and data['builds'][client] == proof[tag]['binary_sha256']
                        and canonical(data['sources'][client]) == canonical(proof[tag]['product']),
                        'native observation drift')
    if 'sealed_preparation' in m:
        receipt = m['sealed_preparation']
        proof = artifact(root, receipt['artifact'], receipt['sha256'])
        files.add(receipt['artifact'])
        require(proof['tasks_sha256'] == receipt['tasks_sha256'] and integer(proof['guest_exit']) == 0
                and integer(proof['matched_D']) == 3 and all(integer(proof[key]) == len(TASKS)
                    for key in ('clean', 'distinct_nonces', 'verified', 'reproduced'))
                and integer(proof['model_requests']) == 0 and proof['draft_ready'] is True,
                'incomplete sealed observation')
        for key in ('preparation_pin', 'registry_sha256', 'aggregate_sha256'):
            fingerprint(proof[key])
        # Acquisition and observation are separate stages. Match the same
        # verified image index across them, not their stage-specific pins.
        source = receipt.get('registry', {})
        require(source.get('artifact') == 'evidence/registry.json' and 'holdout_commitments' in m,
                'missing image acquisition')
        acquired = artifact(root, source['artifact'], source['sha256'])
        files.add(source['artifact'])
        require(acquired['index_sha256'] == proof['registry_sha256']
                and acquired['archive_sha256'] == m['holdout_commitments']['archive_sha256']
                and acquired['approval_sha256'] == m['approval']['sha256']
                and acquired['architecture'] == 'linux/amd64' and acquired['verified_blobs'] is True
                and integer(acquired['images']) == len(TASKS) and integer(acquired['missing_bytes']) == 0,
                'inconsistent image acquisition')
        fingerprint(acquired['pin'])
        for key in ('compressed_bytes', 'uncompressed_bytes', 'layers'):
            integer(acquired[key], 1)
    linked, isolated = None, None
    a_debug, b_release, final_sources = {}, {}, None
    revisions = amendment_links(m)
    for amendment in m['amendments']:
        key = amendment['position']
        if 'native_builds' in m and (key in MU_TRIALS or key == 'R41/T1/Codex'):
            from goal import hosted_proof
            run = hosted_proof.amendment(root, m, amendment)
            require(run not in hosted_runs, 'repeated preflight')
            hosted_runs.add(run)
    invalid_predecessors = {}
    records = (root / 'results.jsonl').read_bytes()
    for line in records.splitlines():
        row = parse(line)
        stage, task, version, platform = (label(row[k]) for k in ('stage', 'task', 'version', 'platform'))
        number = integer(row['trial'], 1)
        key = (stage, task, version, platform, number)
        require(key not in keys and row['artifact'] not in files, 'duplicate record or artifact')
        keys.add(key)
        files.add(row['artifact'])
        fingerprint(row['commit'], 40)
        require(version == 'work' or m['versions'][version]['commit'] == row['commit'], 'version drift')
        group = '/'.join([stage, version, platform])
        data = evidence(root, row)
        if row['kind'] == 'control' and group+'/'+task == PROTOCOL:
            from goal import protocol_check
            protocol_check.verify(root, m, prior, row, data)
            protocol_check.account(data['events'], m['policy'], ledger)
            prior.append((PROTOCOL, number, row['sha256'], False, data['ledger_sha256']))
            continue
        if row['kind'] == 'control':
            permitted = {name for target, required in CONTROLS.items()
                         if target == group or (version == 'work' and target.startswith(stage+'/')
                                               and target.endswith('/'+platform)) for name in required}
            require(data['checks'] and set(data['checks']) <= permitted, 'wrong control or platform')
            if version == 'B' and stage in INTEGRATED:
                links = data.get('related_sha256')
                require(type(links) is dict, 'missing integrated links')
                if linked is None:
                    isolated, b_release = integration(root, m, links)
                    linked = links
                require(links == linked and all(data['details'][k]['log_sha256'] == links['b-entries.json']
                        for k in data['checks']), 'inconsistent integrated sources')
                if 'build' in data['checks']:
                    require(canonical(data['details']['build']['isolated_ctest']) == canonical(isolated),
                            'unmatched isolated CTest')
            if 'native_builds' in m and version == 'A' and 'release' in data['checks']:
                a_debug[platform] = {}
                for name in CTEST:
                    if name != 'release':
                        check_control(m, group, name, data['details'][name])
                        a_debug[platform][name] = data['details'][name]['passed']
            if 'native_builds' in m and version == 'F' and set(CTEST).intersection(data['checks']):
                source = check_final_matrix(data, a_debug, b_release)
                require(final_sources in (None, source), 'different final sources')
                final_sources = source
            if 'events' in data:
                require(m['plan_sha256'] and data['ledger_sha256'] == meter_digest(data['events']),
                        'unregistered or unlinked paid control')
                account(data['events'], m['policy'], ledger)
                prior.append((group+'/'+task, number, row['sha256'], False, data['ledger_sha256']))
            # A row is one observation. JSON key order cannot prove precedence.
            if version != 'work':
                for name in data['checks']:
                    control_order(name, attempts, checks)
            for name, passed in data['checks'].items():
                proof = group+'/'+name
                item = data['details'][name]
                if group == 'R34/A/linux' and name.startswith('grade_D') and (name in pins or passed is False):
                    require(not attempts and proof not in checks and name == task and type(passed) is bool
                            and list(data['checks']) == [name] and 'events' not in data,
                            'misplaced grader control')
                    archived = name in pins and calibration_history(m, pins[name], row, item, history, logs)
                    if not archived and passed:
                        platform_used = item['rows'][0]['accelerator']
                        require(accelerator in (None, platform_used), 'mixed diagnostic platforms')
                        accelerator = platform_used
                    if archived or not passed:
                        settings = dict(m, policy={'accelerator': 'tcg'}) if archived else m
                        check_control(settings, group, name, item, rejected=not passed)
                        retained = superseded_graders if passed else rejected_graders
                        retained.append(dict(control=proof, artifact_sha256=row['sha256'],
                                             counts=[run['rewards'] for run in item['rows']]))
                        continue
                require(passed is True and proof not in checks, 'failed or duplicate control '+proof)
                check_control(m, group, name, item)
                if 'native_builds' in m and version == 'F' and name == 'defaults':
                    key = item['selected'].lower()
                    previous = parse(evidence_bytes(root, 'evidence/history-'+key+'.json'))
                    decisions = item['decisions']
                    fingerprint(decisions['peer_sha256'])
                    require(item['scope_sha256'] == m['policy']['scope_sha256']
                            and item['decision_platform'] == 'darwin'
                            and object_digest(decisions) == item['log_sha256']
                            and decisions == dict(previous, peer_sha256=decisions['peer_sha256']),
                            'unverified final settings or changed decisions')
                if 'native_builds' in m and version != 'work' and name == 'transport':
                    from goal import control_evidence
                    require(task == name and 'R41/F/linux/defaults' in checks, 'transport before defaults')
                    run = control_evidence.check(m, version, data, checks['R34/A/linux/grade_D1'])
                    require(run not in hosted_runs, 'reused control job')
                    hosted_runs.add(run)
                if 'native_builds' in m and version != 'work' and name.startswith(('grade_V', 'grade_T')):
                    from goal import hosted_proof
                    selected = final_product(m) if name.startswith('grade_T') else None
                    run = hosted_proof.calibration(data['hosted'], name[-2:], item, selected=selected)
                    require(run not in hosted_runs and task == name and list(data['checks']) == [name]
                            and 'events' not in data, 'reused or mixed calibration')
                    hosted_runs.add(run)
                if proof == 'R40/C/linux/candidate' and 'native_builds' in m:
                    from diagnosis import candidate
                    from clients import check_build
                    before = artifact(root, 'evidence/history-b.json', checks['R39/B/linux/diagnosis']['log_sha256'])
                    after = artifact(root, 'evidence/history-c.json', item['log_sha256'])
                    outcome = candidate.compare(before, after)
                    require(all(item[k] == flag for k, flag in outcome.items()), 'wrong candidate observations')
                    program = m['versions']['C']
                    require(item['config']['base_config_sha256'] == m['versions']['B']['config_sha256']
                            and object_digest(item['config']) == program['config_sha256'], 'changed candidate options')
                    driver = program['driver']
                    fresh = artifact(root, 'evidence/c-joint-kvm.json', item['preflight_sha256'])
                    builds = artifact(root, m['native_builds']['artifact'], m['native_builds']['sha256'])
                    require(check_build.measured_candidate(root, fresh, driver['product'], builds) == driver,
                            'candidate preflight mismatch')
                if proof == 'R39/B/linux/diagnosis':
                    if 'native_builds' in m:
                        from diagnosis import history_cost
                        history_cost.review(artifact(root, 'evidence/history-b.json', item['log_sha256']))
                    comparisons = diagnosis_rows(root, item, diagnostic_trials, files)
                checks[proof] = item
            continue
        position = '/'.join([stage, task, version])
        require(row['kind'] == 'trial' and position in ORDER, 'unregistered trial')
        if number == 1:
            require(position == ORDER[len(attempts)] and
                    all(existing[-1]['success'] is not None for existing in attempts.values()),
                    'out-of-order first trial or unresolved invalid attempt')
        else:
            require(position in attempts and number == len(attempts[position])+1
                    and revisions.get((position, number)) == previous_fault(prior, position, number)
                    == row['replaces_sha256'],
                    'unapproved replacement or retry')
        grader = before_trial(stage, task, checks)
        scored = score(m, row, data, ledger, grader)
        attempts.setdefault(position, []).append(scored)
        if scored['success'] is None:
            invalid_predecessors[position, number+1] = row['sha256']
        prior.append((position, number, row['sha256'], scored['success'] is None, data['ledger_sha256']))
        if 'native_builds' in m and position in MU_TRIALS and scored['success'] is None:
            from goal import hosted_proof
            path = hosted_proof.path(task, version, number)
            interruption = parse(evidence_bytes(root, path))
            run = hosted_proof.interrupted(interruption, data, m['policy'])
            if interruption['trace']['phase'] == 'outer_feedback_window_rejected':
                probe = hosted_proof.check_window_probe(root, interruption['trace'], data, interruption['job']['head'])
                require(probe != run and (probe not in hosted_runs or (position, number+1) in revisions),
                        'reused diagnostic probe')
                hosted_runs.add(probe)
            require(run not in hosted_runs and path not in files, 'reused hosted interruption')
            hosted_runs.add(run)
            files.add(path)
        if 'native_builds' in m and position not in MU_TRIALS and scored['success'] is None:
            from goal import batch_fault, hosted_proof
            path = hosted_proof.path(task, version, number)
            proof = parse(evidence_bytes(root, path))
            if number == 1:
                run, diagnostic, fixed = batch_fault.check(root, proof, data, m)
                require(diagnostic not in hosted_runs and (fixed not in hosted_runs or (position, 2) in revisions),
                        'reused CLI diagnostic')
                hosted_runs.update((diagnostic, fixed))
            else:
                require(data['replaces_sha256'] == row['replaces_sha256'], 'unmatched CLI interruption')
                check_fault = batch_fault.converter if number == 2 else batch_fault.saved_read
                run = check_fault(root, proof, data, m)
            require(path not in files and run not in hosted_runs, 'reused CLI interruption')
            hosted_runs.add(run)
            files.add(path)
        if 'native_builds' in m and position not in MU_TRIALS and scored['success'] is not None:
            from goal import cli_evidence, hosted_proof
            path = hosted_proof.path(task, version, number)
            require(data.get('replaces_sha256') == row.get('replaces_sha256')
                    and path not in files and data['trace'] not in files and path != data['trace'],
                    'reused or unapproved CLI evidence')
            hosted = parse(evidence_bytes(root, path))
            trace = parse(evidence_bytes(root, data['trace']))
            run = hosted_proof.check(hosted, data, m['policy'], selected=final_product(m))
            cli_evidence.replay(m, data, trace, grader, hosted)
            require(run not in hosted_runs, 'reused CLI run')
            hosted_runs.add(run)
            files.update((path, data['trace']))
        # Count failures, exclude proven external faults, retain approved substitutes.
        if position in MU_TRIALS and scored['success'] is not None:
            if 'native_builds' in m or 'trace' in data:
                # A first attempt can be reconciled before R39 is available.
                # Enforce its own trace link at that earlier closure boundary.
                from diagnosis import diagnose
                path = data.get('trace')
                require(type(path) is str and path not in files, 'missing or repeated diagnostic trace')
                trace = parse(evidence_bytes(root, path))
                require(trace['kind'] == 'autonomous', 'missing autonomous diagnostic trace')
                diagnose.analyze(trace, data)
            if 'native_builds' in m:
                from goal import hosted_proof, native_evidence
                if number > 1:
                    require(data['replaces_sha256'] == row['replaces_sha256'], 'different replacement link')
                path = hosted_proof.path(task, version, number)
                selected = final_product(m) if version == 'F' else None
                hosted = parse(evidence_bytes(root, path))
                run = hosted_proof.check(hosted, data, m['policy'], selected=selected)
                native_evidence.replay(m, data, trace, grader, hosted)
                require(run not in hosted_runs and path not in files, 'reused hosted run')
                hosted_runs.add(run)
                files.add(path)
            if position in DIAGNOSTICS:
                diagnostic_trials[task, version] = data
    require(set(history) == set(pins), 'missing original calibration')
    for amendment in m['amendments']:
        if amendment['position'] == 'R41/T1/Codex' and amendment.get('trial') == 3:
            require(any(e[:3] == (PROTOCOL, 1, amendment['protocol_sha256']) for e in prior),
                    'missing registered protocol charge')
    for key, linked in revisions.items():
        require(invalid_predecessors.get(key) == linked,
                'replacement does not identify a proven invalid attempt')
    for group, controls in CONTROLS.items():
        missing.extend(group+'/'+name for name in controls if group+'/'+name not in checks)
    missing.extend(k for k in ORDER if k not in attempts or attempts[k][-1]['success'] is None)
    summary = summarize(attempts, checks, ledger)
    if rejected_graders:
        summary['rejected_graders'] = rejected_graders
    if superseded_graders:
        summary['superseded_graders'] = superseded_graders
    if comparisons is not None:
        summary['diagnosis'] = comparisons
    summary.update(manifest_sha256=object_digest(m), results_sha256=sha(records))
    for name in ('progress.md', 'report.md'):
        if not (root / name).is_file() or not (root / name).read_text().strip():
            missing.append(name)
    if not (root / 'summary.json').is_file():
        missing.append('summary.json')
    else:
        require(canonical(parse((root / 'summary.json').read_bytes())) == canonical(summary),
                'report summary differs from recomputed evidence')
        require('](summary.json)' in (root / 'report.md').read_text(), 'unlinked summary')
    report = dict(status='PARTIAL' if missing else 'PASS', missing=missing, summary=summary)
    return report, m, checks, attempts, prior


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    try:
        result = verify(parser.parse_args().directory)
    except (OSError, ValueError) as exc:
        print(canonical(dict(status='INVALID', error=str(exc))), file=sys.stderr)
        return 2
    print(canonical(result))
    return int(bool(result['missing']))


if __name__ == '__main__':
    sys.exit(main())
