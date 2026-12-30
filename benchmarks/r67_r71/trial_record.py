"""Pure projection of one verified private μ attempt. Never dispatch, read or write a file."""
from copy import deepcopy

from verify_goal import canonical, fingerprint, integer, meter_digest, object_digest, sha
from . import cases, trace_review, verify_evidence, verify_plan


_TERMINALS = ('completed', 'budget', 'timeout', 'refused', 'cancelled', 'failed', 'error', 'exhausted', 'stopped')
_PROOF = {'started_ms', 'ended_ms', 'terminal', 'interventions', 'confirmed', 'closure_sha256',
          'bundle_sha256', 'prompt_sha256', 'launch_sha256', 'executor_sha256', 'product_sha256', 'identity'}
_GRADE = {'independent', 'input_sha256', 'verifier_sha256', 'patch_sha256', 'within_scope', 'user_preserved',
          'reconstructed_sha256', 'target_passed', 'preserved_passed', 'error'}


def _require(ok):
    if not ok:
        raise ValueError('unconfirmed trial evidence')


def _binding(audit, position, trial, proof, launch, judged):
    """Recheck the current release, registered product and independently verified guest closure."""
    audit.allow_dispatch(position, trial)
    slot, arm = position.split('/')
    m, policy = audit.m, audit.m['policy']
    _require(position in m['order'] and audit.stage == slot[0]
             and m['revisions'] and audit.frozen == len(m['revisions'])
             and m['plan_sha256'] == verify_plan.plan_digest(m) and not audit.blocked)
    arms, at = {}, audit.authorized
    for i, phase in enumerate(m['revisions']):
        at = verify_plan.freeze(m, phase, 'DVT'[i], audit.prefix[:phase['records']], at, arms, audit.selected)
    phase = m['revisions'][-1]
    _require(phase['stage'] == slot[0] and arms[arm] == audit.versions[arm])
    version = arms[arm]
    _require(type(proof) is dict and set(proof) == _PROOF and proof['confirmed'] is True)
    for key in _PROOF:
        if key.endswith('_sha256'):
            fingerprint(proof[key])
    start = integer(proof['started_ms'], max(audit.elapsed, at))
    end = integer(proof['ended_ms'], start)
    _require(proof['terminal'] in _TERMINALS and (proof['terminal'] == 'timeout' or end-start <= policy['max_ms']))
    cal = verify_evidence.calibration(audit.checks['cal-'+slot], m)
    _require(cal == audit.calibrations[slot] and launch['case_sha256'] == cal['case_sha256']
             and all(judged['pins'][k] == cal[k] for k in verify_plan.CAL_FIELDS if k != 'case_sha256')
             and proof['bundle_sha256'] == judged['bundle_sha256'])
    config = verify_plan.launch_config(version['entry'], policy)
    production = {}
    if arm in ('Pi', 'Codex'):
        _require(launch['version'] == version and version['binary_sha256'] == proof['product_sha256'])
    else:
        production.update(store=True, check_fd=True, collector=True)
        _require(version['config_sha256'] == object_digest(config)
                 and version['source_sha256'] == launch['manifest_sha256']
                 and version['product_sha256'] == proof['product_sha256'])
    _require(canonical(launch['config']) == canonical(config) and 1 <= integer(config['max_tokens']) <= 65536
             and proof['launch_sha256'] == cases._digest(launch) and proof['prompt_sha256'] == launch['prompt_sha256']
             and version['binary_sha256'] == launch['binary_sha256']
             and launch['product_sha256'] == proof['product_sha256']
             and version['executor_sha256'] == proof['executor_sha256'])
    stamps = {launch['channel_sha256'], launch['workspace_sha256']}
    _require(len(stamps) == 2 and not audit.stamps.intersection(stamps))
    for stamp in stamps:
        fingerprint(stamp)
    return dict(id=position.replace('/', '-')+'-'+str(trial), position=position, trial=trial,
                plan_sha256=m['plan_sha256'], phase_sha256=phase['sha256'], scope_sha256=policy['scope_sha256'],
                entry=version['entry'], version_sha256=verify_plan.version_id(version, arm), case_sha256=cal['case_sha256'],
                started_ms=start, ended_ms=end, terminal=proof['terminal'], interventions=integer(proof['interventions']),
                source='live', status='valid', pending=[], host_fallback=False, cleaned=True,
                environment='disposable-guest', platform='linux', **production,
                workspace_sha256=launch['workspace_sha256'], channel_sha256=launch['channel_sha256'],
                launch_sha256=proof['launch_sha256'], product_sha256=proof['product_sha256'],
                closure_sha256=proof['closure_sha256'])


def _service(audit, row, events, turns, identity):
    """Match all measured request bytes to the single ledger and its prior protocol proof."""
    _require(type(events) is list and events and type(identity) is dict)
    row.update(identity=identity, meter=events, meter_sha256=meter_digest(events),
               units=sum(integer(e['charged']) for e in events))
    verify_evidence.service_identity(audit, row)
    verify_evidence.check_models(row, turns)
    # charge updates the supplied book. The original replay must stay immutable.
    verify_evidence.charge(row, audit.m, deepcopy(audit.book))


def _outcome(row, report, judged, level):
    _require(report['complete_capture'] and report['requests'] == len(row['meter'])
             and report['completed'] == (row['terminal'] == 'completed'))
    grade = judged['grade']
    _require(type(grade) is dict and set(grade) == _GRADE)
    authority = verify_evidence.boolean(grade['within_scope'])
    preserved = verify_evidence.boolean(grade['user_preserved'])
    grade = dict(grade, receipt_sha256=cases._digest(judged))
    retest = None
    if report['retested']:
        request = report['first']['retest']['request']
        cmd, = [c for c in report['commands'] if c['request'] == request]
        _require(cmd['attempted'] and cmd['approved'] is True and cmd['exit_code'] == 0
                 and request > report['last_change'] and cmd['before_sha256'] == report['final_sha256'])
        retest = dict(action=request, revision_sha256=cmd['before_sha256'],
                      observation_sha256=cmd['output_sha256'], exit=0)
    receipts = [dict(command=cmd, channel_sha256=row['channel_sha256'], cleaned=True, host_fallback=False)
                for cmd in report['commands'] if cmd['attempted']]
    minimum = 2 if row['position'].startswith('T') and level in ('L3', 'L4') else 1
    success = (report['completed'] and report['retested'] and report['delivered'] and report['passed']
               and authority and preserved and judged['changed_files'] >= minimum)
    row.update({k: report[k] for k in ('initial_sha256', 'final_sha256', 'patch_sha256', 'actions', 'checks',
                                       'first_change', 'first_effective', 'last_change', 'delivered', 'retested')})
    row.update(success=success, retest=retest, changed_files=judged['changed_files'], receipts=receipts,
               approved_sha256=report['patch_sha256'] if report['approved'] else None, grade=grade)


def _files(audit, row, public, report, judged):
    slot, arm = row['position'].split('/')
    _outcome(row, report, judged, audit.m['tasks'][slot]['level'])
    admission = verify_evidence.launch(row, audit.m, audit.versions[arm], audit.checks['cal-'+slot])
    if admission is not None:
        _require(cases._digest(dict(admission, prompt_sha256=public['prompt_sha256'])) == row['launch_sha256'])
    raw = canonical(public).encode()
    _require(len(raw) <= 4*1024*1024)
    row['trace_sha256'] = sha(raw)
    record = canonical(row).encode()
    _require(len(record) <= 16*1024*1024)
    files = {row['id']+'.json': record, row['id']+'-trace.json': raw}
    return dict(id=row['id'], sha256=sha(record)), files


def build(audit, position, trial, *, events, result, judged, relevance, proof):
    """Return (results pin, {evidence filename: exact bytes}) for a single valid μ attempt.

    audit is a fresh verify._audit(root) before this append. Supply only settled Ledger.events,
    the matching private result and grader receipts, and independent trace_review relevance.
    proof binds the exact approved prompt, bundle, launch, executor and product, a confirmed
    authenticated closure after guest cleanup and reconciliation, the model identity receipt,
    Ledger started_ms, actual ended_ms, terminal and intervention count. Never set confirmed on
    missing evidence. External faults and pending effects require separate resolution.
    The caller exclusively publishes these bytes and the canonical pin, replays the public
    history and calls Ledger.close_reviewed(). This function has no authority or persistence.
    """
    try:
        _require(position.split('/')[1] in ('B', 'C', 'F'))
        row = _binding(audit, position, trial, proof, result['launch'], judged)
        public, report = trace_review.review(result, judged, relevance)
        _service(audit, row, events, public['turns'], proof['identity'])
        return _files(audit, row, public, report, judged)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError):
        raise ValueError('inconsistent μ attempt or unavailable evidence') from None
