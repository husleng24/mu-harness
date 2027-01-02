"""Replay one redacted Store Run without models, authority or workspace access."""
import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal.journal import v


def capture(db, run, *, task_sha256, initial_sha256, events, review):
    """Join private Store and side-channel events offline. Return only a checked, redacted trace."""
    from r68.store import read_run
    try:
        trace = read_run(db, run, task_sha256, initial_sha256, events, v.parse(v.canonical(review)))
        analyze(trace)
        return trace
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, RecursionError, OverflowError):
        raise ValueError('invalid R68 sources') from None


def check(ok):
    if not ok:
        raise ValueError('inconsistent R68 trace')


def fields(row, keys):
    check(type(row) is dict and set(row) == set(keys.split()))


def digest(value):
    if value is not None:
        v.fingerprint(value)


def _facts(review):
    check(type(review) is dict and review.keys() <= {'complete', 'facts', 'delivery', 'contributions', 'relevance'})
    check(type(review.get('complete', False)) is bool)
    check(type(review.get('facts', [])) is list and len(review.get('facts', [])) <= 70*8*4)
    result = {}
    for item in review.get('facts', []):
        fields(item, 'request kind proof_sha256')
        request = v.integer(item['request'], 1)
        v.fingerprint(item['proof_sha256'])
        key = item['kind']
        check(key in ('relevant', 'failure', 'effective', 'test') and key not in result.setdefault(request, {}))
        result[request][key] = item['proof_sha256']
    return result


def _call(c, model, action, record, next_turn):
    fields(c, 'model request action category proposal_sha256 tool_id approved vote_ns result_ns '
              'before_sha256 after_sha256 operation status output_sha256 observation shown_request '
              'rejection exit_code')
    request = model+action
    check((v.integer(c['model']), v.integer(c['action']), v.integer(c['request'])) == (model, action, request))
    v.fingerprint(c['proposal_sha256'])
    for field in ('tool_id', 'before_sha256', 'after_sha256', 'output_sha256'):
        digest(c[field])
    vote, op, obs = c['approved'], c['operation'], c['observation']
    status, rejected, category = c['status'], c['rejection'], c['category']
    check(category in ('read', 'command', 'edit', 'other'))
    check(op in (None, 'read', 'effect', 'checked', 'conflict', 'missing') and (vote is None or type(vote) is bool))
    check((vote is None) == (c['vote_ns'] is None) == (c['before_sha256'] is None))
    check((c['result_ns'] is None) == (c['after_sha256'] is None))
    if op:
        check(vote is not False and not rejected and status != 'denied')
        if op in ('conflict', 'missing'):
            check(category == 'edit' and status == 'error' and rejected is None)
        if category != 'other':
            check((op == 'read') == (category == 'read'))
    if vote is False:
        check(status in (None, 'denied'))
    if obs is not None:
        check(v.integer(obs) == record and status in ('ok', 'error', 'denied') and c['output_sha256'])
        if not op:
            if status == 'error':
                check(rejected == 'invalid' and vote is None)
            else:
                expected = 'guard_before' if vote is None else 'guard_after' if vote else 'denied'
                check(status == 'denied' and (rejected == expected or
                                              (vote is None and rejected == 'unknown')))
    else:
        check(status is None and rejected is None and c['output_sha256'] is None and not next_turn)
    code = c['exit_code']
    if code is not None:
        check(category == 'command' and v.integer(code) <= 255 and
              (op, status) == (('checked', 'error') if code else ('effect', 'ok')))
    else:
        check(op != 'checked')
    if c['shown_request'] is not None:
        check(next_turn and next_turn['input_sha256'] and v.integer(c['shown_request']) == next_turn['model'] and obs)
    if c['after_sha256'] is not None:
        check(vote is not None)
        if not op or category == 'read' or code is not None or op in ('conflict', 'missing'):
            check(c['before_sha256'] == c['after_sha256'])


def _relevance(review, observations):
    """Require a decision even for a reviewed item with no qualifying facts."""
    evidence = review['relevance']
    if not review['complete']:
        check(evidence is None and all(not labels for _, _, labels in observations))
        return
    check(type(evidence) is list)
    for item, (request, output, labels) in zip(evidence, observations, strict=True):
        fields(item, 'request observation_sha256 proof_sha256 kinds')
        check(v.integer(item['request'], 1) == request and item['observation_sha256'] == output)
        v.fingerprint(item['proof_sha256'])
        check(item['kinds'] == sorted(labels) and all(proof == item['proof_sha256'] for proof in labels.values()))


def _contributions(data, revisions, result):
    """Verify the independent result for every change, including known grading errors."""
    fields(data, 'target_total preserved_total rows')
    targets, old = v.integer(data['target_total'], 1), v.integer(data['preserved_total'], 1)
    check(type(data['rows']) is list)
    previous, unknown, found = 0, False, False
    for item, (request, after, proof) in zip(data['rows'], revisions, strict=True):
        fields(item, 'request after_sha256 target_passed preserved_passed effective error proof_sha256')
        v.fingerprint(item['proof_sha256'])
        check(v.integer(item['request'], 1) == request and item['after_sha256'] == after)
        target, preserved = item['target_passed'], item['preserved_passed']
        if item['error'] is None:
            check(v.integer(target) <= targets and v.integer(preserved) <= old)
        else:
            check(item['error'] in ('syntax', 'tests', 'scope', 'user') and target is preserved is None)
        effective = None if target is None or previous is None else target > previous and preserved == old
        check(item['effective'] is effective and proof == (item['proof_sha256'] if effective else None))
        unknown |= not found and effective is None
        found |= effective is True
        previous = target
    if unknown:
        # A later contribution can be independently verified without establishing it was first.
        result['first_effective'] = None
        result['first']['effective'] = dict(state='unknown')
    if result['delivered']:
        check(revisions and result['passed'] is (target == targets and preserved == old))


def _delivery(delivery, first, result, at, separate):
    if delivery is None:
        check(not separate)
        return
    fields(delivery, 'approved delivered passed final_sha256 patch_sha256 proof_sha256 '
                     'approved_ns delivered_ns graded_ns' + (' grade_elapsed_ns' if separate else ''))
    v.fingerprint(delivery['proof_sha256'])
    digest(delivery['patch_sha256'])
    check(delivery['final_sha256'] == result['final_sha256'] and result['final_sha256'])
    check(all(type(delivery[key]) is bool for key in ('approved', 'delivered', 'passed')))
    check(not delivery['delivered'] or (delivery['approved'] and delivery['patch_sha256'] and
                                       result['initial_sha256'] != result['final_sha256']))
    check(not delivery['passed'] or delivery['delivered'])
    if separate:
        # A different guest measured grading duration. It has no timestamp
        # on this Run's clock. Independent success does not imply a CLI retest.
        check(delivery['graded_ns'] is None and v.integer(delivery['grade_elapsed_ns'], 1) < 2**63)
    else:
        check(not delivery['passed'] or (result['retested'] and result['completed']))
    for key in ('approved', 'delivered', 'passed', 'patch_sha256'):
        result[key] = delivery[key]
    for key, ns in (('approved', 'approved_ns'), ('delivered', 'delivered_ns'), ('passed', 'graded_ns')):
        elapsed = at(delivery[ns])
        if result[key]:
            check(elapsed is not None or separate and key == 'passed')
            first[key] = dict(state='observed', models_before=result['requests'], elapsed_ns=elapsed,
                              evidence=delivery['proof_sha256'])
        elif key != 'passed':
            check(elapsed is None)


def _stop(result, edits, incomplete, last, changed, reviewed):
    if result['passed'] and result['retested'] and result['completed'] and result['complete_capture']:
        return 'passed'
    if last and last['observation'] is None and last['operation']:
        return 'observation_missing'
    if last and last['observation'] and last['shown_request'] is None and not result['completed']:
        return 'feedback_missing'
    if incomplete:
        return 'unknown'
    if not edits:
        return 'not_proposed'
    if not changed:
        return edits[-1]['rejection'] or ('no_change' if edits[-1]['operation'] else 'unknown')
    if result['initial_sha256'] == result['final_sha256']:
        return 'reverted'
    if not result['retested']:
        return 'not_retested' if reviewed else 'unknown'
    if not result['completed']:
        return 'not_completed'
    return 'grade_failed' if result['delivered'] else 'not_delivered'


def _replay(t):
    fields(t, 'schema task_sha256 prompt_sha256 run parent initial_sha256 turns completed review')
    check(t['schema'] == 'mu-r68-1' and type(t['completed']) is bool)
    for key in ('task_sha256', 'prompt_sha256', 'initial_sha256'):
        v.fingerprint(t[key])
    check(v.integer(t['parent']) < v.integer(t['run'], 1))
    review, turns = t['review'], t['turns']
    facts = _facts(review)
    check(type(turns) is list and len(turns) <= 70)
    first, edits, commands, revisions, observations = {}, [], [], [], []
    result = {key: t[key] for key in ('run', 'parent', 'task_sha256', 'prompt_sha256', 'initial_sha256', 'completed')}
    result.update(first=first, commands=commands, requests=sum(t['input_sha256'] is not None for t in turns),
                  dispatches=len(turns), actions=0, executed=0, last_change=None,
                  first_change=None, first_effective=None, retested=False, approved=False,
                  delivered=False, passed=False, patch_sha256=None, repeated=0, max_stale=0)
    now = streak = 0
    incomplete = False
    covered = bool(turns)
    proposals, evidence = set(), set()
    model = record = 1
    last = None
    revision = t['initial_sha256']

    def at(ns):
        nonlocal now
        if ns is not None:
            check(now <= v.integer(ns) < 2**63)
            now = ns
        return ns

    for n, turn in enumerate(turns, 1):
        fields(turn, 'model record decision calls input_sha256 reply_sha256 sent_ns reply_ns')
        check(v.integer(turn['model']) == model)
        following = turns[n] if n < len(turns) else None
        calls = turn['calls']
        check(type(calls) is list and len(calls) <= 8 and (calls or not following))
        ids = [c['tool_id'] for c in calls if c['tool_id'] is not None]
        check(len(set(ids)) == len(ids))
        if turn['record'] is None:
            check(not following and not calls and turn['decision'] is None)
        else:
            check(v.integer(turn['record']) == record and v.integer(turn['decision']) <= 3)
            check((turn['decision'] == 0) == bool(calls))
        for key, ns in (('input_sha256', 'sent_ns'), ('reply_sha256', 'reply_ns')):
            digest(turn[key])
            check((turn[key] is None) == (at(turn[ns]) is None))
        covered &= bool(turn['input_sha256'] and (not calls or turn['reply_sha256']))
        stale = bool(calls)
        gap = False
        for action, c in enumerate(calls, 1):
            _call(c, model, action, record+len(calls)+action, following)
            req, cat, obs = c['request'], c['category'], c['observation']
            check(not gap or not (obs or c['operation'] or c['approved'] is not None))
            gap = obs is None
            labels = facts.pop(req, {})
            vote_ns, result_ns = at(c['vote_ns']), at(c['result_ns'])
            op, vote = c['operation'], c['approved']
            covered &= bool((not following or c['shown_request']) and c['tool_id'] and c['rejection'] != 'unknown' and
                            (not op or cat not in ('command', 'edit') or vote is True))
            done = op and obs is not None
            if done and ((cat == 'read' and c['status'] == 'ok') or
                         (cat == 'command' and c['exit_code'] is not None)):
                observations.append((req, c['output_sha256'], labels))
            result['actions'] += 1
            result['executed'] += int(bool(done))
            if obs or op or vote is not None:
                last = c

            def noted(key, ns, proof=None, **facts):
                first.setdefault(key, dict(state='observed', models_before=n, elapsed_ns=ns,
                    request=req, model=model, action=action, evidence=proof or c['proposal_sha256'],
                    record=obs if proof and obs else record+action, **facts))

            before, after = c['before_sha256'], c['after_sha256']
            if before:
                check(revision is None or before == revision)
                revision = before
            previous = revision
            if op in ('effect', 'checked', 'conflict', 'missing'):
                revision = after
                if not before or not after:
                    incomplete = True
            changed = bool(before and after and before != after)
            if cat == 'command':
                if op and c['exit_code'] is None:
                    covered &= c['status'] != 'ok' and not changed
                commands.append({key: c[key] for key in ('request', 'model', 'action', 'approved', 'status',
                    'exit_code', 'before_sha256', 'proposal_sha256', 'output_sha256')} | dict(attempted=bool(op)))
                if changed:
                    noted('command_change', result_ns, after)
            if cat == 'edit':
                edits.append(c)
                noted('edit_proposed', turn['reply_ns'])
                if vote is not None or op or c['rejection'] in ('guard_before', 'invalid'):
                    noted('edit_validated', vote_ns, valid=c['rejection'] != 'invalid')
                if vote is not None:
                    noted('edit_vote', vote_ns, allowed=vote)
                if done:
                    noted('edit_executed', result_ns, c['output_sha256'])
            if changed:
                check(cat in ('command', 'edit') and vote and op)
                revisions.append((req, after, labels.get('effective')))
                if not incomplete:
                    noted('changed', result_ns, after)
                    result['last_change'] = req
                    if not result['first_change']:
                        result['first_change'] = req
            if changed or incomplete or 'failure' in labels:
                result['retested'] = False
                first.pop('retest', None)
            if c['shown_request']:
                noted('feedback', following['sent_ns'], c['output_sha256'], shown_request=c['shown_request'])
            for kind, proof in labels.items():
                check(done)
                if kind == 'relevant':
                    check(cat in ('read', 'command') and c['status'] == 'ok')
                elif kind == 'effective':
                    check(changed and not incomplete)
                    result['first_effective'] = result['first_effective'] or req
                elif kind == 'failure':
                    check(c['exit_code'] and vote and before == after)
                    if c['shown_request']:
                        noted('failure_shown', following['sent_ns'], proof, shown_request=c['shown_request'])
                elif kind == 'test':
                    check(c['exit_code'] == 0 and vote and before == after and before)
                    if result['first_change'] and not incomplete and revision != t['initial_sha256']:
                        result['retested'] = True
                        noted('retest', result_ns, proof)
                noted(kind, result_ns, proof,
                      observed_by_ns=result_ns if result_ns is not None else
                      following['sent_ns'] if c['shown_request'] else None)
            proposal = c['proposal_sha256']
            result['repeated'] += int(proposal in proposals)
            proposals.add(proposal)
            signal = (previous, proposal, vote, c['status'], c['output_sha256'], revision)
            stale &= bool(obs and previous and revision and signal in evidence)
            evidence.add(signal)
        streak = streak+1 if stale else 0
        result['max_stale'] = max(result['max_stale'], streak)
        model += 1+len(calls)
        record += 1+2*len(calls)
    check(not facts and (not t['completed'] or (turns and turns[-1]['decision'] == 1)))
    result['checks'] = sum(c['exit_code'] is not None for c in commands)
    result['edit_proposals'] = len(edits)
    result['edit_attempts'] = sum(c['operation'] is not None for c in edits)
    result['edit_executions'] = sum(bool(c['operation'] and c['observation']) for c in edits)
    result['final_sha256'] = revision
    separate = 'contributions' in review
    check(('relevance' in review) == separate)
    _delivery(review.get('delivery'), first, result, at, separate)
    if separate:
        _relevance(review, observations)
        _contributions(review['contributions'], revisions, result)
    reviewed = review.get('complete', False)
    check(not result['passed'] or separate or covered and reviewed and not incomplete)
    result['complete_capture'] = covered and reviewed and not incomplete
    result['stop'] = _stop(result, edits, incomplete, last, result['first_change'], reviewed)
    for key in ('relevant', 'failure', 'failure_shown', 'feedback', 'edit_proposed', 'edit_validated',
                'edit_vote', 'edit_executed', 'command_change', 'changed', 'effective', 'retest',
                'approved', 'delivered', 'passed'):
        state = 'absent'
        if key.startswith('edit_') and key != 'edit_proposed' and not edits:
            state = 'not_applicable'
        elif key in ('relevant', 'failure', 'effective', 'retest') and not reviewed:
            state = 'unknown'
        elif key == 'failure_shown' and first['failure']['state'] != 'observed':
            state = 'not_applicable' if reviewed else 'unknown'
        elif key in ('effective', 'retest') and not result['first_change'] and not incomplete:
            state = 'not_applicable'
        elif key in ('changed', 'command_change', 'retest') and incomplete:
            state = 'unknown'
        elif key in ('feedback', 'failure_shown') and any(not row['input_sha256'] for row in turns[1:]):
            state = 'unknown'
        first.setdefault(key, dict(state=state))
    return result


def analyze(trace):
    """Validate a redacted trace, reconcile evidence and return one Run's metrics."""
    try:
        return _replay(trace)
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, RecursionError, OverflowError):
        raise ValueError('invalid R68 trace') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    args = parser.parse_args(argv)
    try:
        with args.trace.open('rb') as src:
            raw = src.read(4*1024*1024+1)
        check(len(raw) <= 4*1024*1024)
        print(v.canonical(analyze(v.parse(raw))))
        return 0
    except (OSError, ValueError, RecursionError, OverflowError):
        print('invalid R68 trace', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
