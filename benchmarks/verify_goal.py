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
    for key in ('sealed_preparation', 'diagnostic_calibration', 'approval'):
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
