"""Round-specific invariants and append-only phase registrations."""
from copy import deepcopy
import stat

from verify_goal import (canonical, fingerprint, integer, object_digest,
                         parse, require, reservation, service_windows, sha)
from . import cases

# Canonical consent.json from 22849eb. The account, recipients, permitted
# materials and exclusions are part of this grant, not just the budget.
CONSENT = '7e3735ce4b216718676274d7db152164a26dfa1ffce63f2d141f350ffb7b3117'
LOCAL_GRANT = '35e39fa7c76f3f603862cc04e56c40bcd7108a970ed333d67cf2df516e0b93cc'


START = '4532ae79594d0e2ee8e0f1997cfcdef35b436264'
ROUND = 'R67-R71'
# A submitted plan can narrow this grant, never enlarge it. UTC, milliseconds.
SERVICE_START = 1798559160000  # 2026-12-29 15:46 UTC, rounded down
SERVICE_END = SERVICE_START + 30 * 24 * 60 * 60 * 1000
MAX_PROTOCOL_REQUESTS = 12
PRICE_CEILING = dict(hit=4, miss=200, output=800)
MAX_HOLD_UNITS = 524288000
LIMITS = dict(max_requests=70, max_ms=10800000, trial_units=10**9,
              total_units=10**10, max_replacements=3)
SERVICE = dict(service='DeepSeek', account='existing DeepSeek API only',
               model='DeepSeek-V4.1-Flash-1214', api_model='deepseek-flash', effort='high')
CRITERIA = dict(l1_min=4, multi_min=1, v_wins_min=1, v_losses_max=0,
                old_regressions=0, permission_regressions=0, prediction_required=True)
NATIVE = ['two_rounds', 'feedback', 'denial', 'budget', 'identity', 'isolation']
CONTROLS = {
    'R66': ['release', 'sanitizers', 'no_store', 'env', 'store', 'production', 'feedback'],
    'R67': ['input_a', 'input_b', 'resume_edit', 'resume_error', 'deny_check', 'deny_edit',
            'deny_export', 'cancel', 'drift', 'approval', 'duplicate', 'late', 'disconnect',
            'timeout', 'capacity', 'cleanup_error', 'ordinary_bash'],
    'R68': ['denied_retry', 'changed_output', 'empty_write', 'reverted', 'stale_retest',
            'missing_observation', 'bad_link', 'false_retest', 'collector_parity', 'legacy'],
    'R69': ['diagnosis', 'original', 'reproduction', 'counterexample'],
    'R70': ['one_factor', 'regression', 'counterexample', 'permissions', 'old_tests'],
    'R71-mu': NATIVE, 'R71-Pi': NATIVE, 'R71-Codex': NATIVE,
    'final': ['release', 'sanitizers', 'no_store', 'env', 'production', 'linux_guest',
              'inventory', 'defaults', 'diff', 'verifier', 'independent'],
}
ARMS = {'D': {'B'}, 'V': {'C'}, 'T': {'F', 'Pi', 'Codex'}}
BASE_KEYS = ('round', 'origin', 'tasks', 'order', 'controls', 'criteria', 'policy')
CAL_FIELDS = ('case_sha256', 'input_sha256', 'verifier_sha256', 'target_total', 'preserved_total')


def read(path):
    """A verifier input is one bounded regular file, never an indirect reference."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size <= 16 * 1024 ** 2,
            'expected regular evidence file <= 16 MiB')
    with path.open('rb') as stream:
        data = stream.read(info.st_size + 1)
    require(len(data) == info.st_size, 'evidence changed while reading')
    return data


def artifact(root, name, digest):
    # All names are generated from the fixed schedule, never from a caller path.
    fingerprint(digest)
    base = root / 'evidence'
    require(stat.S_ISDIR(base.lstat().st_mode), 'expected evidence directory')
    raw = read(base / name)
    require(raw and sha(raw) == digest, 'artifact digest mismatch: ' + name)
    return raw


def plan_digest(manifest):
    """Identity of the study before staged products, withdrawals and replacements."""
    return object_digest({k: manifest[k] for k in BASE_KEYS})


def template():
    return dict(round=ROUND, origin=START, tasks={}, order=cases.order(), controls=deepcopy(CONTROLS),
                criteria=CRITERIA.copy(), policy=None, plan_sha256=None, authorization_sha256=None,
                revisions=[], replacements=[], revoked_ms=None)


def check_limits(policy, approved_ms):
    """Reject expanded limits even if all mutable registration hashes agree."""
    integer(approved_ms, SERVICE_START)
    require(all(policy[k] == value for k, value in SERVICE.items()), 'wrong account or model')
    require(all(integer(policy[key], int(key != 'max_replacements')) <= limit
                for key, limit in LIMITS.items()), 'outside authorized ceiling')
    for window in service_windows(policy):
        require(approved_ms <= window['start_ms'] < window['end_ms'] <= SERVICE_END,
                'outside authorized dates')
    fingerprint(policy['scope_sha256'])
    for key in ('max_input', 'max_output', 'hold_units'):
        integer(policy[key], 1)
    require(policy['unit_cny'] == '0.00000001'
            and reservation(policy, policy['max_input'], policy['max_output']) == policy['hold_units']
            and policy['hold_units'] <= MAX_HOLD_UNITS
            and all(0 < policy['rates'][k] <= policy['reserve_rates'][k] <= cap
                    for k, cap in PRICE_CEILING.items())
            and policy['hold_units'] <= policy['trial_units'] <= policy['total_units'],
            'invalid approval limits')


def registration(root, m):
    example = template()
    require(set(example) == set(m) and all(canonical(example[k]) == canonical(m[k])
            for k in ('round', 'origin', 'order', 'controls', 'criteria')), 'study design changed')
    require(type(m['revisions']) is list and len(m['revisions']) <= 3
            and type(m['replacements']) is list, 'invalid revision list')
    if not m['plan_sha256']:
        require(canonical(m) == canonical(example), 'unexpected data before registration')
        return None
    cases.validate(m['tasks'])
    require(plan_digest(m) == m['plan_sha256'], 'frozen plan drift')
    auth = parse(artifact(root, 'authorization.json', m['authorization_sha256']))
    require(set(auth) == {'round', 'plan_sha256', 'approved_ms', 'grant_sha256'}
            and auth['round'] == ROUND and auth['plan_sha256'] == m['plan_sha256'],
            'authorization does not bind this plan')
    grant = read(root / 'consent.json')
    require(auth['grant_sha256'] == sha(grant) and object_digest(parse(grant)) == CONSENT,
            'different approval record')
    start = integer(auth['approved_ms'], 1)
    if m['revoked_ms'] is not None:
        integer(m['revoked_ms'], start)
    check_limits(m['policy'], start)
    if 'local' in m['policy']:
        local = m['policy']['local']
        require(set(local) == {'commit', 'platform_sha256', 'grant_sha256'}
                and sha(read(root/'local-consent.json')) == local['grant_sha256'] == LOCAL_GRANT,
                'different local guest consent')
        fingerprint(local['commit'], 40)
        fingerprint(local['platform_sha256'])
        scope = local_scope(root, m['policy'])
        if m['revisions']:
            require(m['revisions'][0]['versions']['B'] == scope['baseline'], 'unmeasured local baseline')
    else:
        require(not (root/'evidence/local-scope.json').exists(), 'missing local deployment')
    require(len(m['replacements']) <= m['policy']['max_replacements'], 'replacement limit')
    return start


def local_scope(root, policy):
    """Recompute the measured local executor and product bindings from the separate control."""
    scope = parse(read(root/'evidence/local-scope.json'))
    require(object_digest(scope) == policy['scope_sha256'] and scope['local'] == policy['local']
            and scope['grant'] == CONSENT, 'different local deployment')
    for key in ('grader', 'calibration', 'demo'):
        fingerprint(scope[key])
    control = parse(artifact(root, 'local-build.json', scope['build_sha256']))
    version = scope['baseline']
    version_id(version, 'B')
    launch = control['version']
    measured = control['executor']
    require(control['cleaned'] is True and control['synthetic'] == scope['demo']
            and control['local'] == scope['local']
            and measured['commit'] == version['commit']
            and measured['manifest_sha256'] == version['source_sha256'] == launch['manifest_sha256']
            and measured['executor_sha256'] == version['executor_sha256']
            and all(measured[k] == scope[k] for k in ('grader', 'calibration'))
            and all(launch[k] == version[k] for k in ('product_sha256', 'binary_sha256'))
            and launch['config'] == launch_config('mu run', policy)
            and object_digest(launch['config']) == version['config_sha256'],
            'inconsistent local baseline control')
    return scope


def launch_config(entry, policy):
    config = dict(entry=entry, model=policy['api_model'], effort=policy['effort'],
                  requests=policy['max_requests'], max_tokens=policy.get('max_tokens', policy['max_output']),
                  timeout_ms=120000)
    if entry == 'mu run':
        config.update(store=True, check_fd=True, collector=True)
    return config


def native_version(version):
    from .native_image import RELEASE
    client = version['entry']
    keys = {'entry', 'release', 'source_sha256', 'adapter_sha256', 'binary_sha256',
            'config_sha256', 'executor_sha256'}
    if client == 'pi':
        keys.add('node_sha256')
    require(client in RELEASE and set(version) == keys and version['release'] == RELEASE[client],
            'wrong native client release or origin')
    for key in keys:
        if key.endswith('_sha256'):
            fingerprint(version[key])


def version_id(version, arm):
    native = arm in ('Pi', 'Codex')
    require(version['entry'] == (arm.lower() if native else 'mu run'), 'wrong production entry')
    if native:
        native_version(version)
    else:
        for key in ('source_sha256', 'binary_sha256', 'config_sha256', 'executor_sha256'):
            fingerprint(version[key])
        fingerprint(version['commit'], 40)
        # The separate transport build cannot identify the unmodified CLI.
        fingerprint(version.get('product_sha256'))
    return object_digest(version)


def candidate_pair(baseline, candidate):
    """This local contrast changes compiled μ. Neither launch may reuse the other build."""
    require(baseline['commit'] != candidate['commit']
            and baseline['source_sha256'] != candidate['source_sha256']
            and baseline['executor_sha256'] != candidate['executor_sha256']
            and baseline['config_sha256'] == candidate['config_sha256']
            and len({v[key] for v in (baseline, candidate)
                     for key in ('product_sha256', 'binary_sha256')}) == 4,
            'not a distinct local production candidate')


def freeze(m, revision, stage, prefix, at, arms, selected):
    """Each phase is bound to the prior phase and the exact closed evidence prefix."""
    require(stage in ARMS and revision['stage'] == stage
            and integer(revision['records']) == len(prefix)
            and revision['prefix_sha256'] == object_digest(prefix)
            and integer(revision['at_ms'], 1) >= at, 'early or wrong phase registration')
    previous = m['plan_sha256'] if stage == 'D' else m['revisions']['DVT'.index(stage)-1]['sha256']
    require(revision['previous_sha256'] == previous and revision['sha256'] ==
            object_digest({k: v for k, v in revision.items() if k != 'sha256'}), 'broken phase link')
    require(set(revision['versions']) == ARMS[stage], 'missing or changed versions')
    for arm, identity in revision['versions'].items():
        version_id(identity, arm)
        if identity['entry'] == 'mu run':
            require(identity['config_sha256'] == object_digest(launch_config('mu run', m['policy'])),
                    'unmatched production configuration')
        arms[arm] = identity
    if stage == 'V':
        prediction = revision['prediction']
        if 'local' in m['policy']:
            candidate_pair(arms['B'], arms['C'])
        else:
            require(arms['C']['source_sha256'] != arms['B']['source_sha256']
                    or arms['C']['config_sha256'] != arms['B']['config_sha256'], 'empty candidate')
        require(prediction['metric'] in ('changed', 'effective', 'retested', 'delivered', 'requests',
                                         'elapsed_ms', 'checks', 'actions')
                and prediction['direction'] in ('increase', 'decrease'), 'unregistered prediction')
        fingerprint(prediction['hypothesis_sha256'])
    if stage == 'T':
        require(selected in ('B', 'C') and arms['F'] == arms[selected],
                'incorrect adopted version')
    return revision['at_ms']


def schedule():
    """Only reveal one calibrated task at a time. Never infer a release from a missing result."""
    yield from ('R66', 'R67', 'R68')
    previous = None
    for position in cases.order():
        slot = position.split('/')[0]
        if not previous or slot[0] != previous[0]:
            if slot[0] == 'V':
                yield from ('R69', 'R70')
            yield slot[0]
            if slot[0] == 'T':
                yield from ('R71-mu', 'R71-Pi', 'R71-Codex')
        if slot != previous:
            yield 'cal-' + slot
        previous = slot
        yield position
    yield 'final'
