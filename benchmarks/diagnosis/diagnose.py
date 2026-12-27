"""Correlate public μ request IDs with a sanitized R39 trace. Never execute or retry work."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_goal import DIAGNOSTICS, ORDER, fingerprint, integer, label, live, object_digest, parse, recorded, require

CAPACITY = b'Chat request exceeds byte capacity before transmission'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def classify(fact, call):
    """A missing trace field cannot establish absence from model context."""
    if call['status'] != 'ok' or not fact.get('proof_sha256'):
        return 'unknown'
    fingerprint(fact['proof_sha256'])
    stages = [('captured', 'not_captured'), ('retained', 'evicted'),
              ('shown', 'not_shown'), ('used', 'visible_unused')]
    for i, (key, reason) in enumerate(stages):
        if fact.get(key) is None:
            return 'unknown'
        require(type(fact[key]) is bool, 'invalid observation state')
        if not fact[key]:
            require(not any(fact.get(k) for k, _ in stages[i+1:]), 'contradictory observation states')
            return reason
    return 'used'


def termination(stop, turns, last_request):
    require(integer(stop['attempts']) == len(turns) and integer(stop['dispatches']) >= len(turns),
            'incomplete request trace')
    kind = stop['kind']
    require(kind in ('request_capacity', 'memory_budget', 'complete', 'other'), 'unknown stop code')
    if kind == 'request_capacity':
        require(stop['dispatches'] == len(turns)+1 and integer(stop['request'], 1) > last_request
                and integer(stop['finish']) == 3 and stop['memory_error'] == 'none'
                and integer(stop['host_error']) == integer(stop['host_api']) == 0
                and stop['error_sha256'] == digest(CAPACITY), 'unproven pre-transmission capacity failure')
    elif kind == 'memory_budget':
        require(stop['memory_error'] == 'budget', 'unproven memory budget')
    elif kind == 'complete':
        require(turns and not turns[-1]['calls'] and integer(stop['request'], 1) == last_request
                and integer(stop['finish']) == 0 and stop['memory_error'] == 'none'
                and integer(stop['host_error']) == integer(stop['host_api']) == 0
                and stop['dispatches'] == len(turns), 'inconsistent completion')
    else:
        return 'unknown'
    return kind


def linked(trace, artifact):
    # The raw trial and its version and meter were checked by the goal verifier.
    require(artifact and artifact['kind'] == 'autonomous' and trace['source'] == artifact['source'] == 'live'
            and live(artifact) and live(trace) and artifact['stop'] != 'external_invalid'
            and artifact['trace_sha256'] == object_digest(trace)
            and integer(trace['trial'], 1) == artifact['trial']
            and all(trace[k] == artifact[k] for k in ('version', 'task', 'version_sha256', 'ledger_sha256'))
            and artifact['plan_sha256'] == trace['scope_sha256']
            and [e['id'] for e in artifact['events']] == [t['event_id'] for t in trace['turns']],
            'missing or inconsistent trial link')
    if 'native' in trace or 'replaces_sha256' in artifact:
        position = trace.get('native', {}).get('position')
        trial = trace['trial']
        require(position in DIAGNOSTICS and position.split('/')[1:] == [trace['task'], trace['version']]
                and (trial in (1, 2) or (position == ORDER[0] and trial == 3)), 'different native diagnostic')
        prefix = position.replace('/', '-') + f'-{trial}-'
        require(all(t['event_id'] == prefix+str(n) for n, t in enumerate(trace['turns'], 1)),
                'different native trial events')
        if trial > 1:
            fingerprint(trace.get('replaces_sha256'))
            require(trace['replaces_sha256'] == artifact.get('replaces_sha256'), 'different original artifact')
        else:
            require('replaces_sha256' not in trace and 'replaces_sha256' not in artifact, 'unexpected replacement')
    for field in ('version_sha256', 'ledger_sha256'):
        fingerprint(trace[field])
    terminal = artifact['stop']
    if terminal not in ('complete', 'request_capacity', 'memory_budget'):
        terminal = 'other'
    # A denied proposal is real even when its tool never ran.
    require(trace['stop']['kind'] == terminal and recorded(trace['stop'])
            and all(live(turn) and all(recorded(call) for call in turn['calls']) for turn in trace['turns'])
            and all(recorded(fact) for fact in trace['facts']), 'simulated trace or conflicting stop')
    proof = trace['delivery']
    if proof:
        require(recorded(proof) and proof['required'] == 'commit', 'unexpected diagnostic delivery')
        if proof.get('proof_sha256'):
            require((proof['outcome'] == 'verified') == (artifact['verified'] and artifact['delivery'] == 'commit'),
                    'delivery conflicts with independent verification')


def analyze(trace, artifact=None):
    turns = trace['turns']
    label(trace['task'])
    fingerprint(trace['scope_sha256'])
    require(type(turns) is list and trace['kind'] in ('synthetic', 'autonomous'), 'untyped trace')
    if trace['kind'] == 'autonomous':
        linked(trace, artifact)
    else:
        require(artifact is None, 'synthetic observations cannot be attached to a live trial')
    requests, events, observations = set(), set(), {}
    last_request, revision, retested = 0, None, None
    for turn in turns:
        request = integer(turn['request'], 1)
        event = label(turn['event_id'])
        require(request > last_request and event not in events, 'reused or out-of-order model request')
        requests.add(request)
        events.add(event)
        last_request = request
        integer(turn['bytes'], 1)
        for name in ('input_sha256', 'response_sha256'):
            fingerprint(turn[name])
        actions, tools = set(), set()
        for call in turn['calls']:
            action = integer(call['action'], 1)
            tool = label(call['tool_id'])
            require(action not in actions and tool not in tools, 'duplicate action within model request')
            actions.add(action)
            tools.add(tool)
            fingerprint(call['proposal_sha256'])
            if call['status'] == 'unknown':
                require(call['observation'] is None, 'unbound observation')
                continue
            require(call['status'] in ('ok', 'error', 'denied'), 'unknown action status')
            observation = integer(call['observation'], 1)
            require(observation > last_request, 'duplicate or late observation')
            integer(call['output_bytes'])
            observations[observation] = call
            last_request = observation
            if 'after_sha256' in call or 'before_sha256' in call:
                fingerprint(call['before_sha256'])
                fingerprint(call['after_sha256'])
                if call['after_sha256'] != call['before_sha256']:
                    revision, retested = call['after_sha256'], None
            if 'retest_sha256' in call:
                fingerprint(call['retest_sha256'])
                if call['retest_sha256'] == revision and call['status'] != 'denied':
                    retested = True
    for observation, call in observations.items():
        if 'shown_request' in call or 'visible_output_sha256' in call:
            shown = integer(call.get('shown_request'), 1)
            fingerprint(call.get('visible_output_sha256'))
            require(shown in requests and shown > observation, 'unknown visibility target')
    findings = []
    for fact in trace['facts']:
        source, target = integer(fact['observation'], 1), integer(fact['request'], 1)
        require(source in observations and target in requests and source < target, 'invalid evidence linkage')
        findings.append(dict(observation=source, request=target, classification=classify(fact, observations[source])))
    delivery = 'unknown'
    proof = trace['delivery']
    if proof and proof.get('proof_sha256'):
        fingerprint(proof['proof_sha256'])
        require(proof['required'] in ('commit', 'patch', 'worktree')
                and proof['outcome'] in ('verified', 'missing', 'denied', 'unconfirmed', 'unavailable'),
                'invalid delivery proof')
        delivery = proof['outcome']
    return dict(kind=trace['kind'], task=trace['task'], last_decision=turns[-1]['request'] if turns else None,
                last_observation=max(observations, default=None), observations=len(observations),
                retested=retested, revision=revision, facts=findings, delivery=delivery,
                stop=termination(trace['stop'], turns, last_request))


def repetitions(turns):
    """Pair a repeated proposal with its nearest predecessor, including within a batch."""
    previous = {}
    for turn in turns:
        decision = turn['request']
        for call in turn['calls']:
            sig = call['proposal_sha256']
            if sig in previous:
                origin, prior = previous[sig]
                yield origin, prior, decision, call
            previous[sig] = decision, call


def counterevidence(trace):
    """Count repeats after a success or refusal and retain a concrete witness of each case.

    A public trace proves the first request that included an observation. A
    later repeat may still see it. Only the private view can decide that.
    """
    groups, gaps = {}, {}
    # A single decision can have several observations. Request numbers
    # therefore measure a different distance from the raw group window.
    turns = {turn['request']: i for i, turn in enumerate(trace['turns'])}
    for origin, prior, decision, call in repetitions(trace['turns']):
        if origin == decision:
            key = 'same_batch'
        else:
            key = prior['status']
            if prior.get('shown_request') == decision:
                key += '_first_shown_in_repeating_turn'
        witness = dict(origin=origin, previous=prior['observation'], decision=decision,
                       observation=call['observation'])
        gap = turns[decision] - turns[origin]
        groups.setdefault(key, dict(count=0, first=witness))['count'] += 1
        gaps.setdefault(gap, dict(gap=gap, count=0, first=witness))['count'] += 1
    return dict(trace_sha256=object_digest(trace), groups=groups,
                turn_gaps=[gaps[k] for k in sorted(gaps)])


def _compare_turns(left, right):
    """Compare positions, not raw IDs, which are local to each execution."""
    gap = None
    for i, (a, b) in enumerate(zip(left['turns'], right['turns']), 1):
        def signals(row):
            return dict(input=row['input_sha256'], proposal=[c['proposal_sha256'] for c in row['calls']],
                        response=row['response_sha256'])
        before, after = signals(a), signals(b)
        for field in before:
            if before[field] != after[field]:
                return dict(turn=i, field=field, left=a['request'], right=b['request']), gap
        for j, (old, new) in enumerate(zip(a['calls'], b['calls']), 1):
            # One-sided proof cannot establish a change in the action's outcome.
            for key in ('approved', 'before_sha256', 'status', 'output_bytes', 'after_sha256', 'visible_output_sha256'):
                x, y = old.get(key), new.get(key)
                if x == y:
                    continue
                if x is not None and y is not None:
                    return dict(turn=i, field='outcome', left=a['request'], right=b['request']), gap
                if gap is None:
                    gap = dict(turn=i, action=j, field=key, missing='left' if x is None else 'right')
    if len(left['turns']) != len(right['turns']) or left['stop']['kind'] != right['stop']['kind']:
        return dict(turn=min(len(left['turns']), len(right['turns'])) + 1, field='stop'), gap
    return None, gap


def first_difference(left, right):
    return _compare_turns(left, right)[0]


def compare(left, right, left_artifact=None, right_artifact=None):
    require(all(left[k] == right[k] for k in ('kind', 'task', 'scope_sha256')), 'unmatched comparison')
    if left['kind'] == 'autonomous':
        require(left['version'] == 'A' and right['version'] == 'B' and left['task'] in ('D1', 'D2', 'D3'),
                'R39 requires an A/B diagnostic pair')
    a, b = analyze(left, left_artifact), analyze(right, right_artifact)
    divergence, gap = _compare_turns(left, right)
    if divergence is None and [f['classification'] for f in a['facts']] != [f['classification'] for f in b['facts']]:
        divergence = dict(field='facts')
    if divergence is None and a['delivery'] != b['delivery']:
        divergence = dict(field='delivery')
    result = dict(left=a, right=b, first_difference=divergence)
    if left['kind'] == 'autonomous':
        result['counterevidence'] = dict(A=counterevidence(left), B=counterevidence(right))
    if gap is not None:
        result['first_evidence_gap'] = gap
    return result


def load(trace, evidence):
    raw = trace.read_bytes()
    artifact = parse(evidence.read_bytes()) if evidence else None
    trace = parse(raw)
    if artifact is not None:
        require(artifact['trace_sha256'] == object_digest(trace), 'trace digest mismatch')
    return trace, artifact


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path, nargs='?')
    parser.add_argument('--left-evidence', type=Path)
    parser.add_argument('--right-evidence', type=Path)
    args = parser.parse_args()
    try:
        a, proof = load(args.left, args.left_evidence)
        if args.right:
            b, other = load(args.right, args.right_evidence)
            result = compare(a, b, proof, other)
        else:
            require(args.right_evidence is None, 'missing second trace')
            result = analyze(a, proof)
        print(json.dumps(result, sort_keys=True))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))
