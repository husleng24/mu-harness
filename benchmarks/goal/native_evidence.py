"""Join one measured μ trial to its live meter, independent grade and R39 trace.

Offline only. Never dispatch, retry, settle, publish or close a study position.
"""
import base64
from copy import deepcopy

from clients import native_result
from diagnosis import diagnose
from . import native_feedback
from .attempt import PLATFORM
from .journal import v


def _fields(row, names):
    v.require(type(row) is dict and set(row) == set(names.split()), 'unexpected evidence fields')


def _launch(plan, task, version, launch, boot, receipt, grader):
    policy, assignment = plan['policy'], plan['tasks'][task]
    v.check_launch(plan, version, launch)
    v.check_control(plan, v.grader_group(task), 'grade_'+task, grader)
    facts = {k: assignment[k] for k in v.TASK_DIGESTS}
    v.require(v.live(launch) and v.live(boot) and policy['service'] == 'DeepSeek'
              and plan['plan_sha256'] == v.plan_digest(plan)
              and all(v.canonical(launch[k]) == v.canonical(policy[k]) for k in PLATFORM)
              and all(launch[k] == facts[k] for k in facts) and boot['facts'] == facts
              and boot['task_sha256'] == facts['prompt_sha256'] == v.sha(boot['prompt'].encode())
              and boot['task'] == task and boot['binary_sha256'] == launch['binary_sha256']
              and boot['head'] == grader['identity']['head'] and boot['tree'] == grader['identity']['tree']
              and boot['max_requests'] == policy['max_requests'] and boot['max_tokens'] == policy['max_tokens']
              and receipt['launch_sha256'] == v.object_digest(boot), 'different diagnostic launch')
    if version in ('Pi', 'Codex'):
        path = 'clients/pi/dist/bundle/cli.js' if version == 'Pi' else 'clients/codex/bin/codex'
        v.require(boot['name'] == version.lower() and boot['binary_sha256'] == boot['entries'][path]
                  and boot['config_sha256'] == plan['versions'][version]['config_sha256'],
                  'different external client')
    else:
        v.require(boot['name'] == v.MU_SLOT[version] and boot['binary_sha256'] == boot['builds'][boot['name']],
                  'different μ build')
    guest = receipt['guest']
    v.require(v.live(guest) and guest['arch'] == boot['arch'] == launch['arch'] == 'x86_64'
              and guest['accelerator'] == boot['accelerator'] == policy['accelerator'] == 'kvm'
              and guest['builds'] == boot['builds'] and receipt['unmounted'] is True
              and v.integer(guest['guest_exit']) == v.integer(guest['final_populated']) == 0,
              'unconfirmed native teardown')
    v.fingerprint(receipt['log_sha256'])


def _delivery(plan, task, record, proof, commands, grader):
    _fields(record, 'status base tip tree patch_sha256 bundle_sha256')
    collected = record['status'] == 'collected'
    assignment, policy, identity = plan['tasks'][task], plan['policy'], grader['identity']
    _fields(proof, 'base tree patch_sha256 input_sha256 verifier_sha256 job_sha256 log_sha256 guest_exit '
            'accelerator rewards arch cpu memory_mib initrd_sha256 elapsed_ms task checksum delivery'
            + (' tip ancestor bundle_sha256' if collected else '') + (' database' if task == 'D3' else ''))
    if task == 'D3':
        v.check_database(proof)
    _fields(proof['rewards'], 'reward p2p_passed p2p_total f2p_passed f2p_total')
    for k in ('job_sha256', 'log_sha256', 'initrd_sha256'):
        v.fingerprint(proof[k])
    for k in ('tip', 'tree'):
        v.fingerprint(record[k], 40)
    v.require(proof['task'] == task and proof['arch'] == 'x86_64' and proof['accelerator'] == 'kvm'
              and proof['base'] == record['base'] == identity['head']
              and all(proof[k] == assignment[k] for k in ('input_sha256', 'verifier_sha256', 'checksum'))
              and v.integer(proof['guest_exit']) == 0 and v.integer(proof['elapsed_ms']) < 1800000
              and v.integer(proof['cpu']) == policy['cpu']
              and v.integer(proof['memory_mib'])*2**20 == policy['memory_bytes'],
              'unmatched independent grade')
    status = record['status']
    if status != 'no_commit':
        v.require(any(cmd['mode'] == 'git' for cmd in commands.values()),
                  'missing separate Git authorization')
    if collected:
        v.require(proof['delivery'] == 'commit' and all(proof[k] == record[k] for k in record if k != 'status'),
                  'grade of a different commit')
        outcome = 'verified'
    else:
        # The graded diff is the empty delivered diff. A changed but
        # undelivered working tree remains visible in the action trace.
        nop = grader['rows'][0]
        v.require(status in ('no_commit', 'empty_commit', 'non_ancestor', 'bundle_capacity')
                  and (record['tip'] == record['base']) == (status == 'no_commit')
                  and record['patch_sha256'] == record['bundle_sha256'] == ''
                  and (status == 'non_ancestor' or (record['tree'] == identity['tree']) ==
                       (status in ('no_commit', 'empty_commit')))
                  and proof['delivery'] == 'none' and proof['tree'] == identity['tree']
                  and all(proof[k] == nop[k] for k in ('job_sha256', 'initrd_sha256', 'patch_sha256')),
                  'unverified non-delivery')
        outcome = 'missing' if status in ('no_commit', 'empty_commit') else 'unavailable'
    return dict(required='commit', outcome=outcome, proof_sha256=v.object_digest([record, proof]))


def decisions(local, rows, confirmed_ms, retested):
    """Bind Scope.votes to the corresponding journal and separately observed execution.

    Use integer authorization request IDs for both maps. confirmed_ms covers
    every vote, including 0. retested covers each approved ordinary command.
    Supply actual findings from command review. Never infer that a proposed
    test ran from a matching command name, exit status or success message.
    """
    intents = [r['intent'] for r in rows if r['intent']['kind'] == 'authorization']
    v.require(all(type(k) is int for k in (*confirmed_ms, *retested))
              and set(confirmed_ms) == {i['request'] for i in intents}
              and set(retested) == {d['request'] for d in local if d['mode'] == 'execute'},
              'incomplete execution review')
    votes = {}
    for decision, item in zip(local, intents, strict=True):
        key, mode = item['request'], decision['mode']
        v.require(key not in votes and mode in ('open', 'approve', 'execute', 'git', 'deny')
                  and item['allowed'] is (mode != 'deny') and type(decision['human']) is bool
                  and type(retested.get(key, False)) is bool
                  and all(decision[k] == item[k] for k in ('seq', 'request', 'model', 'action',
                                                            'name_sha256', 'arguments_sha256')),
                  'different local decision')
        votes[key] = dict(mode=mode, manual=decision['human'], retest=retested.get(key, False),
                          confirmed_ms=v.integer(confirmed_ms[key]))
    return votes


def _decision(request, decision):
    _fields(decision, 'mode manual retest confirmed_ms')
    mode = decision['mode']
    v.integer(decision['confirmed_ms'])
    v.require(type(decision['manual']) is bool and type(decision['retest']) is bool
              and (not decision['retest'] or mode == 'execute')
              and (mode == 'open' if not request else mode in ('approve', 'execute', 'git', 'deny')),
              'unconfirmed authorization')
    return mode


def _command(commands, request, mode):
    cmd = commands.get(str(request))
    _fields(cmd, 'mode status bytes')
    v.require(cmd['mode'] == mode and v.integer(cmd['status']) <= 255 and v.integer(cmd['bytes']) <= 131072,
              'unmatched execution')


def _votes(rows, votes, end, events, ended):
    v.require(all(type(k) is int for k in votes), 'expected integer authorization IDs')
    models, approvals, commands, measurements = {}, {}, set(), set()
    latest = 0
    for row in rows:
        item, at = row['intent'], row['at_ms']
        request = item['request']
        if item['kind'] == 'model':
            event = events[len(models)]
            v.require(event['id'] == item['id'] and latest <= event['reserved_ms'] <= event['settled_ms'] <= at,
                      'unmatched model settlement')
            latest = models[request] = at
            continue
        decision = votes[request]
        mode, latest_seen = _decision(request, decision), decision['confirmed_ms']
        v.require(latest <= at <= latest_seen and item['allowed'] == (mode != 'deny'), 'unconfirmed authorization')
        latest = latest_seen
        approvals[request] = item['allowed']
        if mode in ('execute', 'git'):
            v.require(item['name_sha256'] == v.sha(b'bash'), 'unmatched execution')
            _command(end['commands'], request, mode)
            commands.add(str(request))
            measurements.add(str(request))
        elif mode == 'approve':
            v.require(item['name_sha256'] != v.sha(b'bash'), 'missing command mode')
            if item['name_sha256'] in (v.sha(b'write_file'), v.sha(b'apply_edits')):
                measurements.add(str(request))
    v.require(latest <= v.integer(ended) and approvals.keys() == votes.keys() and len(models) == len(events)
              and commands == end['commands'].keys() and measurements == end['changes'].keys(),
              'missing or additional action evidence')
    return models


def _activity(turns, rows, events, votes, end, ended):
    models = _votes(rows, votes, end, events, ended)
    measured = []
    for turn, event in zip(turns, events, strict=True):
        _fields(event, ' '.join(v.METER_FIELDS)+' max_input max_output reserved_ms settled_ms')
        measured.append(dict(event, elapsed_ms=models[turn['request']]-events[0]['reserved_ms']))
        for call in turn['calls']:
            request = call['observation']
            v.require('retest_sha256' not in call, 'unreviewed retest')
            pair = end['changes'].get(str(request))
            if pair is None:
                v.require('before_sha256' not in call and 'after_sha256' not in call, 'invented change')
            else:
                _fields(pair, 'before_sha256 after_sha256')
                v.require(all(call[k] == pair[k] for k in pair), 'unmatched change')
                if votes[request]['retest']:
                    call['retest_sha256'] = pair['before_sha256']
    return _metrics(turns, measured, votes, ended)


def _metrics(turns, events, votes, ended):
    first = events[0]['reserved_ms']
    latest = votes[0]['confirmed_ms']
    approvals = {k: d['mode'] != 'deny' for k, d in votes.items()}
    revision = None
    seen, observed = set(), set()
    activity, facts = [], []
    for i, (turn, event) in enumerate(zip(turns, events, strict=True)):
        _fields(turn, 'request event_id bytes input_sha256 response_sha256 calls'
                + (' decision' if 'decision' in turn else ''))
        v.require(turn['event_id'] == event['id'] and v.integer(turn.get('decision', 0)) <= 3,
                  'invalid dispatch identity')
        until = events[i+1]['reserved_ms'] if i+1 < len(events) else ended
        elapsed = v.integer(event['elapsed_ms'])
        v.require(latest <= event['reserved_ms'] <= event['settled_ms'] <= first+elapsed <= until,
                  'activity outside measured interval')
        latest = event['settled_ms']
        repeated = edits = manual = 0
        retested = False
        for call in turn['calls']:
            v.require(set(call) <= set('action tool_id proposal_sha256 observation status approved output_bytes '
                                       'shown_request visible_output_sha256 before_sha256 after_sha256 retest_sha256'.split()),
                      'unexpected capture fields')
            v.fingerprint(call['tool_id'])
            signature = call['proposal_sha256']
            repeated += signature in seen
            seen.add(signature)
            request = call['observation']
            v.require(call.get('approved') is approvals.get(request)
                      and (request is None or request == turn['request']+call['action']), 'different action')
            decision = votes.get(request)
            if decision:
                v.require(latest <= decision['confirmed_ms'] <= until, 'late or disordered vote')
                latest = decision['confirmed_ms']
                observed.add(request)
                manual += int(votes[request]['manual'] and approvals[request])
            if 'shown_request' in call:
                # The complete visible output was checked by AttemptCapture.
                # Its presence says nothing about which facts the model used.
                facts.append(dict(observation=request, request=call['shown_request'], captured=True, retained=True,
                                  shown=True, proof_sha256=call['visible_output_sha256']))
            changed = 'before_sha256' in call or 'after_sha256' in call
            v.require(('retest_sha256' in call) == bool(decision and decision['retest'])
                      and (not changed or approvals.get(request))
                      and (changed or not decision or decision['mode'] not in ('execute', 'git')),
                      'different action measurement')
            if not changed:
                continue
            before, after = call['before_sha256'], call['after_sha256']
            v.require(revision is None or before == revision, 'unmatched change')
            if before != after:
                if not edits:
                    elapsed = votes[request]['confirmed_ms']-first
                revision, retested = after, False
                edits += 1
            if decision['retest']:
                v.require(call['retest_sha256'] == before == after and call['status'] in ('ok', 'error'),
                          'unconfirmed retest revision')
                retested = before == revision
        activity.append(dict(event, edits=edits, repeated=repeated, approvals=manual,
                             retested=retested, elapsed_ms=elapsed))
    v.require(observed == set(approvals)-{0}, 'authorization without observation')
    return activity, facts


def _reason(stop, native):
    return stop['kind'] if stop['kind'] != 'other' else native['failure'] or native['state']


def replay(plan, data, trace, grader, hosted):
    """Recompute public μ measurements after score() and trace identity checks.

    Journal timestamps, private grants and the full guest transcript remain
    private. Without an edit only the interval for model release is public.
    Never infer execution from a vote or reconstruct missing private rows.
    """
    native, commands = trace['native'], trace['commands']
    task, events = data['task'], data['events']
    ended = v.integer(trace['ended_ms'])
    v.require(native['intents_sha256'] == hosted['intents_sha256'] and native['unknown_effects'] is False
              and v.integer(native['posts']) == len(events)
              and _reason(trace['stop'], native) == data['stop']
              and (native['state'] == 'completed') == (data['stop'] == 'complete')
              and ended == events[0]['reserved_ms'] + data['elapsed_ms']
              and all(data[k] == plan['tasks'][task][k] for k in v.TASK_DIGESTS)
              and all(v.canonical(data[k]) == v.canonical(plan['policy'][k]) for k in PLATFORM), 'different measured trial')

    votes = {int(k): d for k, d in trace['votes'].items()}
    v.require(set(map(str, votes)) == trace['votes'].keys() and 0 in votes, 'missing or ambiguous opening')
    allowed = 0
    executed = set()
    for request, decision in votes.items():
        mode = _decision(request, decision)
        if request and mode != 'deny':
            allowed += 1
        if mode in ('execute', 'git'):
            _command(commands, request, mode)
            executed.add(str(request))
    v.require(executed == commands.keys() and allowed == v.integer(native['allowed'])
              and len(votes)-1-allowed == v.integer(native['denied']), 'different published decisions')

    fields = v.METER_FIELDS + ('max_input', 'max_output', 'reserved_ms', 'settled_ms', 'elapsed_ms')
    measured = [{k: event[k] for k in fields} for event in events]
    activity, facts = _metrics(trace['turns'], measured, votes, ended)
    v.require(v.canonical(activity) == v.canonical(events) and v.canonical(facts) == v.canonical(trace['facts']),
              'different published activity')

    key = 'commit_receipt' if data['verified'] else 'nop_receipt'
    v.require(set(data) & {'commit_receipt', 'nop_receipt'} == {key}, 'missing or conflicting grade')
    grade = data[key]
    delivery = _delivery(plan, task, data['collection'], grade, commands, grader)
    v.require(delivery == trace['delivery'] and data['verified'] == (delivery['outcome'] == 'verified')
              and data['delivery'] == grade['delivery'] and data['diff_sha256'] == grade['patch_sha256']
              and v.canonical(data['rewards']) == v.canonical(grade['rewards']), 'different published grade')


def review(manifest, position, launch, boot, raw, capture, rows, events, votes, *, ended_ms, grader, clearance,
           trial=1, replaces_sha256=None):
    """Return row, artifact, trace and score for one attempt from a trusted desktop.

    Require the exact admitted manifest and Attempt launch, verify_launch's boot,
    authenticated native_receipt.review bytes, and unmodified AttemptCapture.finish
    with its changes from that receipt. Pass Journal.events and native_intents for
    this stream alone, and the already verified calibration control as grader.
    votes maps each integer authorization request (including 0) to mode (str),
    manual and retest (bool), and confirmed_ms at the first subsequent ready
    boundary. Use decisions() to reconcile Scope.votes and the command review.
    ended_ms is the confirmed close time. Times are desktop UTC milliseconds.
    Elapsed time starts at the first reservation. Each event marks its first
    measured change or, absent a change, its model reply intent. Approvals
    count positive human action votes, excluding the separate opening consent.
    Repetition counts exact repeated proposals, including denied proposals.

    clearance binds independent proof of live origin, isolation, authorization,
    cleanup and no pending effects. The caller verifies this proof, both endpoints
    and the entire private journal. This function cannot authenticate the caller.
    Never publish a synthetic test. For a reviewed live trial write canonical JSON
    plus LF to artifact['trace'] and row['artifact'], append the row, verify the
    whole study and only then close_reviewed. For an approved replacement pass
    the trial number and replaces_sha256 from the preceding reviewed invalid
    artifact. An amendment alone does not prove that the first trial was invalid.
    """
    try:
        v.require(position in v.MU_TRIALS and type(raw) is bytes and 0 < len(raw) <= 262144,
                  'unsupported diagnostic')
        if v.integer(trial, 1) > 1:
            v.fingerprint(replaces_sha256)
            v.require(v.amendment_links(manifest).get((position, trial)) == replaces_sha256,
                      'different replacement amendment')
        else:
            v.require(replaces_sha256 is None, 'unexpected replacement digest')
        stage, task, version = position.split('/')
        _fields(clearance, 'source isolated authorized pending cleanup proof_sha256')
        v.fingerprint(clearance['proof_sha256'])
        v.require(clearance['source'] == 'live' and clearance['pending'] is False
                  and all(clearance[k] is True for k in ('isolated', 'authorized', 'cleanup')),
                  'unconfirmed live review')
        receipt = v.parse(raw)
        _fields(receipt, 'launch_sha256 log_sha256 guest unmounted end collection independent')
        _launch(manifest, task, version, launch, boot, receipt, grader)
        policy, end = manifest['policy'], receipt['end']
        _fields(end, 'returncode counts stderr changes commands')
        _fields(capture, 'native turns stop')
        native = native_result.check(base64.b64decode(end['stderr'], validate=True), end['returncode'],
                                     tuple(end['counts']), rows, position=position, stream=rows[0]['stream'],
                                     requests=policy['max_requests'], task_sha256=boot['task_sha256'], trial=trial,
                                     extended=native_feedback.recent(manifest, position))
        v.require(v.canonical(native) == v.canonical(capture['native']) and not native['unknown_effects']
                  and native['posts'] == len(events) > 0, 'unmatched or unresolved native result')
        turns, stop = deepcopy(capture['turns']), capture['stop']
        _fields(stop, 'kind attempts dispatches request finish host_error host_api memory_error'
                + (' error_sha256' if stop['kind'] == 'request_capacity' else ''))
        v.require((stop['kind'] == 'complete') == (native['state'] == 'completed')
                  and all(type(stop[k]) is int for k in ('request', 'finish', 'host_error', 'host_api'))
                  and stop['memory_error'] in ('none', 'unknown'), 'conflicting stopping evidence')
        activity, facts = _activity(turns, rows, events, votes, end, ended_ms)
        grade = receipt['independent']
        delivery = _delivery(manifest, task, receipt['collection'], grade, end['commands'], grader)
        shared = dict(kind='autonomous', source=clearance['source'], trial=trial, task=task, version=version,
                      version_sha256=launch['version_sha256'], ledger_sha256=v.meter_digest(events))
        if trial > 1:
            shared['replaces_sha256'] = replaces_sha256
        trace = dict(shared, scope_sha256=manifest['plan_sha256'], turns=turns, facts=facts, stop=stop,
                     delivery=delivery, native=native, votes={str(k): d for k, d in votes.items()},
                     commands=end['commands'], ended_ms=ended_ms)
        result = result_record(manifest, position, launch, raw, receipt, shared, trace, grader, clearance,
                               activity, ended_ms, _reason(stop, native), delivery)
        diagnose.analyze(trace, result['artifact'])
        return result
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError, OverflowError):
        raise ValueError('invalid native trial evidence') from None


def result_record(manifest, position, launch, raw, receipt, shared, trace, grader, clearance, activity,
                  ended_ms, reason, delivery):
    """Score either client family after its own execution evidence and the common grader have been checked."""
    events = activity
    stage, task, version = position.split('/')
    trial = shared['trial']
    grade = receipt['independent']
    name = position.replace('/', '-').lower()+f'-{trial}'
    verified = delivery['outcome'] == 'verified'
    passed = v.rewards(manifest['tasks'][task], grade['rewards'])
    commit = manifest['versions'][version]['commit']
    data = dict(shared, **{k: launch[k] for k in (*v.LAUNCH, *v.TASK_DIGESTS, *PLATFORM)},
                **{k: clearance[k] for k in ('authorized', 'isolated', 'cleanup', 'pending')},
                platform='linux', commit=commit, plan_sha256=manifest['plan_sha256'],
                proof_sha256=clearance['proof_sha256'], receipt_sha256=v.sha(raw),
                launch_sha256=receipt['launch_sha256'], log_sha256=receipt['log_sha256'],
                trace=f'evidence/trace-{name}.json', trace_sha256=v.object_digest(trace),
                events=activity, dispatches=len(events), elapsed_ms=ended_ms-events[0]['reserved_ms'], stop=reason,
                independent=True, collection=receipt['collection'], rewards=grade['rewards'],
                delivery=grade['delivery'], diff_sha256=grade['patch_sha256'], verified=verified,
                success=reason == 'complete' and verified and passed)
    if verified:
        data.update(commit_receipt=grade, git_commit=grade['tip'], delivered_sha256=grade['patch_sha256'])
    else:
        data.update(nop_receipt=grade)
    row = dict(stage=stage, task=task, version=version, platform='linux', commit=commit, kind='trial',
               trial=trial, artifact=f'evidence/trial-{name}.json', sha256=v.sha((v.canonical(data)+'\n').encode()))
    if trial > 1:
        row['replaces_sha256'] = shared['replaces_sha256']
    score = v.score(manifest, row, data, dict(units=0, requests=set(), traces=set()), grader)
    return dict(row=row, artifact=data, trace=trace, score=score)
