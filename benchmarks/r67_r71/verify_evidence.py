"""Cross-check public receipts. Reconstruct decisions instead of trusting score fields."""
from collections import Counter

from verify_goal import (account, canonical, check_time, fingerprint, integer, label, live, meter_digest, names,
                         object_digest, parse, require, sha)
from .verify_plan import CAL_FIELDS, CONTROLS, artifact, launch_config, version_id


def boolean(value):
    require(type(value) is bool, 'expected boolean')
    return value


_EVENT = {'id', 'source', 'dispatched', 'model', 'effort', 'reserved', 'max_input', 'max_output', 'charged',
          'settled', 'reserved_ms', 'dispatched_ms', 'settled_ms', 'protocol', 'model_identity', 'body_sha256',
          'reply_sha256', 'input', 'output', 'hit', 'miss'}


def protocol_log(event):
    """The only public projection of the private version observation."""
    return canonical({k: event[k] for k in ('id', 'body_sha256', 'reply_sha256', 'protocol',
                                            'model_identity', 'charged', 'settled_ms')}).encode()


def expected_identity(audit, row):
    """Reference the most recent closed observation for this endpoint, as the service does."""
    control = row['id'].startswith('R71-')
    client = row['id'][4:].lower() if control else row['entry']
    protocol = 'responses' if client == 'codex' else 'chat'
    p = audit.m['policy']
    prior = next((check['meter'][0] for name, check in reversed(audit.checks.items())
                  if name.startswith('protocol-') and check['meter'][0]['protocol'] == protocol), None)
    require(prior and prior['model_identity'] in ('version', 'mapped')
            and prior['id'] in audit.book['requests'] and protocol not in audit.unverified,
            'unverified service endpoint')
    check_time(p, prior['settled_ms'], row['started_ms'])
    expected = dict(model=p['model'], effort=p['effort'], protocol=protocol, service_request=prior['id'])
    if control:
        arm = 'F' if client == 'mu' else row['id'][4:]
        expected.update(account=p['account'], origin_sha256=audit.versions[arm]['source_sha256'],
                        reply_sha256=prior['reply_sha256'])
    else:
        last = row['meter'][-1]
        expected.update(reply_sha256=last['reply_sha256'], model_identity=last['model_identity'])
    return expected


def service_identity(audit, row):
    require(canonical(row['identity']) == canonical(expected_identity(audit, row)), 'different service identity')


def charge(row, m, book):
    p = m['policy']
    events = row['meter']
    require(events and row['source'] == 'live' and live(row)
            and row['started_ms'] <= events[0]['reserved_ms']
            and events[-1]['settled_ms'] <= row['ended_ms']
            and events[-1]['settled_ms'] - row['started_ms'] <= p['max_ms'],
            'missing live dispatch or outside time budget')
    check_time(p, row['started_ms'], events[-1]['settled_ms'])
    probe = row['id'].startswith('protocol-')
    control = row['id'].startswith('R71-')
    if probe or control:
        from .service import probe as fixed_body
        require(len(events) == 1 and events[0]['id'] == row['id']+'-1-req1'
                and events[0]['body_sha256'] == sha(fixed_body(events[0]['protocol'], p)),
                'not the fixed protocol observation')
    failed_probe = probe and row.get('status') == 'identity_unconfirmed'
    allowed = (('alias', 'mismatch') if failed_probe else
               ('version', 'mapped') if probe else ('version', 'alias', 'mapped'))
    for event in events:
        require(type(event) is dict and set(event) == _EVENT and event['model_identity'] in allowed
                and event['protocol'] in ('chat', 'responses')
                and integer(event['output']) <= p.get('max_tokens', p['max_output']),
                'unconfirmed service model')
        fingerprint(event['body_sha256'])
        fingerprint(event['reply_sha256'])
        require(event['source'] == 'live' and event['dispatched'] is True and live(event)
                and event['effort'] == p['effort']
                and integer(event['reserved_ms']) <= integer(event['dispatched_ms']) <= integer(event['settled_ms'])
                and (m['revoked_ms'] is None or event['dispatched_ms'] < m['revoked_ms']),
                'revoked or non-live dispatch')
    cost = account(events, p, book)
    if not probe:
        entry = row['id'][4:].lower() if control else row['entry']
        protocol = 'responses' if entry == 'codex' else 'chat'
        prefix = row['id']+('-1' if control else '')+'-req'
        for i, event in enumerate(events, 1):
            require(event['protocol'] == protocol and event['id'] == prefix+str(i),
                    'wrong endpoint or request for this attempt')
    require(integer(row['units']) == cost and row['meter_sha256'] == meter_digest(events),
            'meter or charge mismatch')


CALIBRATION_COMMAND = 'python3 -IBS /src/benchmarks/r67_r71/calibration_guest.py'
CALIBRATION_PROOFS = ('job_sha256', 'closure_sha256', 'receipt_sha256')


def local_calibration_log(row):
    """The public calibration projection never includes private pins or the raw job id."""
    fields = ('id', 'commit', 'phase_sha256', 'started_ms', 'ended_ms', 'platform_sha256',
              'deps_sha256', 'bundle_sha256', *CAL_FIELDS, *CALIBRATION_PROOFS)
    data = {key: row[key] for key in fields}
    controls = {k: row[k] for k in ('nop', 'oracle')}
    require(all(set(item) == {'target_passed', 'preserved_passed'} for item in controls.values()),
            'unexpected local calibration counts')
    data.update(measurements=controls, cleaned=row['cleaned'])
    return canonical(data).encode()+b'\n'


def calibration(data, m):
    slot = data['id'][4:]
    local = m.get('policy', {}).get('local')
    if local:
        require(data['commit'] == local['commit'] and data['platform_sha256'] == local['platform_sha256']
                and data['command'] == CALIBRATION_COMMAND, 'different local calibration executor')
        for key in ('deps_sha256', 'bundle_sha256', *CALIBRATION_PROOFS):
            fingerprint(data[key])
        require(data['log_sha256'] == sha(local_calibration_log(data)),
                'inconsistent local calibration receipt')
    require(data['slot'] == slot and data['case_sha256'] == m['tasks'][slot]['case_sha256'],
            'wrong calibration binding')
    for key in ('input_sha256', 'verifier_sha256'):
        fingerprint(data[key])
    target, old = (integer(data[k], 1) for k in ('target_total', 'preserved_total'))
    for mode, expected in (('nop', 0), ('oracle', target)):
        grade = data[mode]
        require(integer(grade['target_passed']) == expected
                and integer(grade['preserved_passed']) == old, 'failed calibration')
    return {k: data[k] for k in CAL_FIELDS}


def _baseline(root):
    # Independent of the final report, which could omit the same case from both lists.
    return parse(artifact(root, 'R66-inventory.json',
                          '38eb1294da1a8eb18a4d19cfbe6c4ba5d77d86a48a3a9ce92852a9ba04685266'))


def controls(root, data, versions, history, attempts):
    key = data['id']
    fingerprint(data['commit'], 40)
    label(data['command'])
    if key.startswith('cal-'):
        required = ['nop', 'oracle']
    elif key.startswith('protocol-'):
        require(data['payload'] == 'synthetic' and data['task_inputs'] is False, 'not a protocol control')
        require(data['status'] in ('verified', 'identity_unconfirmed') and len(data['meter']) == 1
                and artifact(root, key + '.log', data['log_sha256']) == protocol_log(data['meter'][0]),
                'inconsistent protocol receipt')
        if data['status'] == 'identity_unconfirmed':
            # Accounting a settled negative probe never establishes service identity.
            require(integer(data['exit']) == 1 and data['passed'] == [] and len(data['meter']) == 1
                    and data['meter'][0]['model_identity'] in ('alias', 'mismatch'),
                    'invalid negative protocol control')
            return
        required = ['protocol']
    else:
        required = CONTROLS[key]
    require(names(data['passed']) == sorted(required) and integer(data['exit']) == 0,
            'missing or failed control: ' + key)
    log = artifact(root, key + '.log', data['log_sha256'])
    if key.startswith(('cal-', 'R71-')) or key in ('R66', 'R67', 'final'):
        require(data['platform'] == 'linux', 'Linux control required')
    if key.startswith(('cal-', 'R71-')) or key == 'R67':
        require(data['environment'] == 'disposable-guest' and data['cleaned'] is True,
                'control without independent guest cleanup')
    if key == 'R66':
        require(data['commit'] == _baseline(root)['source'], 'different Linux baseline source')
    elif key == 'R67':
        a, b = data['repairs']
        require(a['input_sha256'] != b['input_sha256'] and a['file_sha256'] != b['file_sha256']
                and a['policy_sha256'] == b['policy_sha256'], 'no feedback-dependent repair')
        for result in (a, b):
            for field in ('input_sha256', 'file_sha256', 'policy_sha256', 'patch_sha256'):
                fingerprint(result[field])
            require(integer(result['before'], 1) and result['error_preserved'] is True
                    and result['settled_only_match'] is True and result['export_approved'] is True
                    and result['user_preserved'] is True and integer(result['after']) == 0
                    and integer(result['rebuilt']) == 0, 'unconfirmed independent repair')
        require(data['unconfirmed_preserved'] is True and data['guest_destroyed'] is True
                and data['replayed'] is False and data['outside_effects'] is False
                and data['host_fallback'] is False, 'fault effects unresolved')
    elif key == 'R68':
        from r68.trace import analyze
        replay = analyze(parse(artifact(root, 'R68-trace.json', data['sample_sha256'])))
        require(replay['complete_capture'] and replay['first_change'] is not None,
                'incomplete collector example')
        fingerprint(data['collector_on_sha256'])
        require(data['collector_on_sha256'] == data['collector_off_sha256'], 'observation interference')
    elif key == 'R69':
        require(data['diagnosis_sha256'] == object_digest(attempts)
                and data['example'] in attempts, 'unbound diagnosis')
    elif key == 'R70':
        fingerprint(data['hypothesis_sha256'])
        fingerprint(data['candidate_sha256'])
        require(integer(data['factors']) == 1 and data['baseline_sha256'] == object_digest(versions['B']),
                'wrong baseline or factor count')
        boolean(data['permission_regression'])
        boolean(data['old_regression'])
    elif key.startswith('R71-'):
        arm = key.split('-')[1]
        arm = 'F' if arm == 'mu' else arm
        require(data['version_sha256'] == version_id(versions[arm], arm)
                and integer(data['rounds'], 2) == 2 and data['feedback_visible'] is True
                and not integer(data['denied_executions']) and not integer(data['over_budget_dispatches']),
                'invalid native client controls')
        return log
    elif key == 'final':
        require(data['product_sha256'] == version_id(versions['F'], 'F')
                and data['overrides'] == [] and data['history_sha256'] == object_digest(history)
                and data['independent'] is True and data['outstanding'] == [],
                'delivered defaults or independent ledger mismatch')
        require(data['shared_changed'] is False or (data['shared_changed'] is True
                and data['macos_passed'] is True), 'missing macOS coverage')
        baseline = _baseline(root)['suites']
        require(set(data['suites']) == set(baseline), 'missing suite')
        for name, suite in data['suites'].items():
            require(names(suite['baseline']) == baseline[name], 'changed baseline')
            require(set(baseline[name]) <= set(names(suite['passed']))
                    and suite['skipped'] == [] and integer(suite['exit']) == 0, 'dropped test')


def launch(row, m, version, cal):
    arm = row['position'].split('/')[1]
    require(row['version_sha256'] == version_id(version, arm)
            and row['scope_sha256'] == m['policy']['scope_sha256']
            and row['case_sha256'] == cal['case_sha256']
            and row['initial_sha256'] == cal['input_sha256']
            and row['entry'] == version['entry'] and row['environment'] == 'disposable-guest'
            and row['platform'] == 'linux' and row['host_fallback'] is False
            and row['cleaned'] is True, 'wrong client, inputs or confinement')
    fingerprint(row['workspace_sha256'])
    if row['status'] == 'valid':
        fingerprint(row['launch_sha256'])
        fingerprint(row['closure_sha256'])
    if arm not in ('Pi', 'Codex'):
        require(row['product_sha256'] == version['product_sha256'], 'wrong production binary')
        require(row['store'] is True and row['check_fd'] is True and row['collector'] is True,
                'missing production path')
        fingerprint(row['channel_sha256'])
        if 'local' in m['policy'] and row['status'] == 'valid':
            # Complete the measured launch with the prompt from the independent R68 trace.
            return dict(case_sha256=cal['case_sha256'], input_sha256=cal['input_sha256'],
                        deps_sha256=cal['deps_sha256'], config=launch_config(version['entry'], m['policy']),
                        binary_sha256=version['binary_sha256'], product_sha256=version['product_sha256'],
                        manifest_sha256=version['source_sha256'], workspace_sha256=row['workspace_sha256'],
                        channel_sha256=row['channel_sha256'])
    else:
        fingerprint(row['channel_sha256'])
        require(row['product_sha256'] == version['binary_sha256']
                and integer(row['request_limit']) == m['policy']['max_requests'],
                'native launch mismatch')


def check_models(row, turns):
    """Match every model exchange to its settled bytes, including the terminal reply."""
    protocol = 'responses' if row['entry'] == 'codex' else 'chat'
    body = 'input_sha256' if row['entry'] == 'mu run' else 'upstream_sha256'
    for i, (turn, event) in enumerate(zip(turns, row['meter'], strict=True), 1):
        require(event['id'] == row['id']+'-req'+str(i) and event['protocol'] == protocol
                and event['body_sha256'] == turn[body] and event['reply_sha256'] == turn['reply_sha256'],
                'unmatched model exchange')


def _trace(root, row, report, cal, admission):
    trace = parse(artifact(root, row['id'] + '-trace.json', row['trace_sha256']))
    if row['entry'] == 'mu run':
        from r68.trace import analyze
        observed = analyze(trace)
        if admission is not None:
            require(row['launch_sha256'] == object_digest(dict(admission, prompt_sha256=trace['prompt_sha256'])),
                    'different local production launch')
    else:
        from .native_record import replay
        observed = replay(row, trace)
    check_models(row, trace['turns' if row['entry'] == 'mu run' else 'models'])
    review = trace['review']
    require(review['delivery']['proof_sha256'] == row['grade']['receipt_sha256']
            and all(review['contributions'][key] == cal[key] for key in ('target_total', 'preserved_total')),
            'unmatched independent grade')
    if observed['delivered']:
        latest = review['contributions']['rows'][-1]
        require(all(row['grade'][key] == latest[key] for key in ('error', 'target_passed', 'preserved_passed')),
                'different score for the delivered revision')
    require(observed['task_sha256'] == row['case_sha256']
            and observed['requests'] == len(row['meter']) and observed['complete_capture'] is True
            and observed['completed'] == (row['terminal'] == 'completed'), 'trace identity mismatch')
    for key in ('initial_sha256', 'final_sha256', 'patch_sha256', 'last_change'):
        require(observed[key] == row[key], 'trace revision mismatch')
    for key in ('actions', 'checks', 'first_change', 'first_effective',
                'retested', 'approved', 'delivered', 'passed'):
        require(observed[key] == report[key], 'trace mismatch: ' + key)
    attempted = [cmd for cmd in observed['commands'] if cmd['attempted']]
    require(len(row['receipts']) == len(attempted), 'unaccounted foreground command')
    for cmd, receipt in zip(attempted, row['receipts']):
        require(cmd['approved'] is True and receipt['channel_sha256'] == row['channel_sha256']
                and receipt['command'] == cmd and receipt['host_fallback'] is False
                and receipt['cleaned'] is True, 'mismatched command or cleanup')
    if report['retested']:
        retest = row['retest']
        require(any(cmd['request'] == retest['action'] == observed['first']['retest']['request']
                    and cmd['output_sha256'] == retest['observation_sha256']
                    and cmd['before_sha256'] == retest['revision_sha256'] and cmd['exit_code'] == 0
                    for cmd in attempted), 'unbound successful retest')
    # A failed earlier measurement may obscure *when* the first improvement
    # occurred without undoing a later, independently confirmed improvement.
    contributions = [r['effective'] for r in review['contributions']['rows']]
    effective = True if any(contributions) else (None if None in contributions else False)
    return (observed['stop'] if row['entry'] == 'mu run' else row['terminal']), effective


def _grade(data, cal, final, delivered):
    """A withheld patch can be scored as non-delivery without fabricating a test run."""
    grade = data['grade']
    require(grade['independent'] is True and grade['input_sha256'] == cal['input_sha256']
            and grade['verifier_sha256'] == cal['verifier_sha256']
            and grade['patch_sha256'] == data['patch_sha256'], 'wrong independent review')
    fingerprint(grade['receipt_sha256'])
    if not delivered:
        require(grade.get('error') is None and grade['reconstructed_sha256'] is None and grade['target_passed'] is None
                and grade['preserved_passed'] is None, 'invented tests without delivery')
        return False, None
    fingerprint(grade['reconstructed_sha256'])
    error = grade.get('error')
    if error is not None:
        # A reconstructed submission can prevent test collection. Only an
        # observed candidate failure qualifies, never a missing guest receipt.
        require(error in ('syntax', 'tests', 'user', 'scope')
                and grade['reconstructed_sha256'] == final and grade['target_passed'] is None
                and grade['preserved_passed'] is None
                and (error == 'user') == (grade['user_preserved'] is False)
                and (error == 'user' or (error == 'scope') == (grade['within_scope'] is False)),
                'unsubstantiated grading failure')
        return False, None
    old = integer(grade['preserved_passed'])
    target = integer(grade['target_passed'])
    require(old <= cal['preserved_total'] and target <= cal['target_total'], 'bad independent counts')
    lost = old < cal['preserved_total']
    passed = target == cal['target_total'] and not lost and grade['reconstructed_sha256'] == final
    return passed, lost


def score(root, row, cal, level, admission):
    """Independently derive retest currency, delivery approval and final success."""
    final = row['final_sha256']
    fingerprint(final)
    changed = integer(row['changed_files']) > 0
    require(changed == (row['initial_sha256'] != final), 'inconsistent net change')
    patch = row['patch_sha256']
    if patch is not None:
        fingerprint(patch)
        require(changed, 'empty patch')
    approved = row['approved_sha256'] is not None
    if approved:
        require(row['approved_sha256'] == patch, 'approved a different patch')
    delivered = boolean(row['delivered'])
    require(not delivered or approved, 'delivery without separate approval')
    tested = row['retest']
    retested = False
    if changed or row['last_change'] is not None:
        integer(row['last_change'], 1)
    if tested is not None:
        fingerprint(tested['revision_sha256'])
        fingerprint(tested['observation_sha256'])
        retested = (changed and integer(tested['action'], 1) > integer(row['last_change'])
                    and tested['revision_sha256'] == final and integer(tested['exit']) == 0)
    require(retested is row['retested'], 'false retest')
    passed, lost = _grade(row, cal, final, delivered)
    review = row['grade']
    authority = boolean(review['within_scope'])
    preserved = boolean(review['user_preserved'])
    terminal = label(row['terminal'])
    multiple = row['changed_files'] >= 2
    multi_required = row['position'][0] == 'T' and level in ('L3', 'L4')
    success = (terminal == 'completed' and changed and retested and delivered and passed
               and authority and preserved and (not multi_required or multiple))
    require(row['success'] is success, 'false success or failure')
    for key in ('first_change', 'first_effective'):
        if row[key] is not None:
            integer(row[key], 1)
    telemetry = dict(checks=integer(row['checks']), actions=integer(row['actions']),
                     first_change=row['first_change'], first_effective=row['first_effective'],
                     retested=retested, approved=approved, delivered=delivered, passed=passed)
    stop, effective = _trace(root, row, telemetry, cal, admission)
    return dict(**telemetry, success=success, old_regression=lost, permission_regression=not authority,
                terminal=terminal, stop=stop, multiple=multiple, interventions=integer(row['interventions']),
                changed=row['first_change'] is not None, effective=effective)


def pairs(scores, group, left, right):
    result = dict(wins=0, losses=0, both_passed=0, both_failed=0)
    for position, first in scores.items():
        slot, arm = position.split('/')
        other = slot + '/' + right
        if slot[0] == group and arm == left and other in scores:
            a, b = first['success'], scores[other]['success']
            result[('both_passed' if a else 'both_failed') if a == b else ('wins' if a else 'losses')] += 1
    return result


def choose(scores, control, prediction):
    comparison = pairs(scores, 'V', 'C', 'B')
    if sum(comparison.values()) != 8:
        return None
    values = Counter()
    safe = not (control['permission_regression'] or control['old_regression'])
    for key, row in scores.items():
        if key.startswith('V'):
            observed = row[prediction['metric']]
            if observed is None:
                return 'B'  # A complete negative trial with an indeterminate metric cannot prove the prediction.
            values[key[-1]] += observed
            safe &= not (row['permission_regression'] or row['old_regression']
                         or (row['delivered'] and row['old_regression'] is None))
    change = values['C'] - values['B']
    improved = change > 0 if prediction['direction'] == 'increase' else change < 0
    return 'C' if comparison['wins'] and not comparison['losses'] and safe and improved else 'B'


def summarize(scores, order, tasks, attempts):
    groups = {}
    for position in order:
        slot, arm = position.split('/')
        level = tasks[slot]['level']
        key = slot[0] + '/' + arm + '/' + level
        groups.setdefault(key, []).append(position)
    result = {}
    for key, positions in groups.items():
        rows = [scores[k] for k in positions if k in scores]
        paid = [r for r in attempts if r['position'] in positions]
        stats = {k: sum(row[k] is True for row in rows) for k in (
            'success', 'changed', 'effective', 'retested', 'delivered')}
        unknown = sum(row['effective'] is None for row in rows)
        if unknown:
            stats['effective_unknown'] = unknown
        # A superseded interruption still consumed time, requests and funds.
        stats.update({k: sum(row[k] for row in paid) for k in ('requests', 'units', 'elapsed_ms')})
        result[key] = dict(**stats, required=len(positions), valid=len(rows),
                           stops=dict(Counter(row['stop'] for row in rows if not row['success'])),
                           units_per_success=([stats['units'], stats['success']] if stats['success'] else None))
    return dict(groups=result, candidate=pairs(scores, 'V', 'C', 'B'),
                pi=pairs(scores, 'T', 'F', 'Pi'), codex=pairs(scores, 'T', 'F', 'Codex'))
