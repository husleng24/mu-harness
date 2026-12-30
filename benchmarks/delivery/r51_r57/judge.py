"""Read-only R57 scoring of independently authenticated, redacted receipts.

No runner, credentials, private assignments or model calls. The caller supplies
the frozen registration, receipt provenance and authorization gates. Synthetic
controls have a separate namespace and are never accepted by default.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json

ARMS = ('M', 'C52', 'C53', 'C54', 'C55', 'C56')
LEVELS = {f'{phase}{i+1:02d}': 1 + i // count for phase, count in [('D', 2), ('V', 3)]
          for i in range(5 * count)}
# Ledger unit 1e-8 yuan, under the frozen maximum rates per token.
MAX_INPUT, MAX_OUTPUT = 1048576, 8192
RESERVE = 200 * MAX_INPUT + 800 * MAX_OUTPUT
CAP = 90 * 70 * RESERVE


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(value, limit):
    require(type(value) is int and 0 <= value <= limit, 'invalid counter or limit exceeded')
    return value


def token(value):
    return sha256(json.dumps(value, separators=(',', ':'), sort_keys=True,
                             allow_nan=False).encode()).hexdigest()


def _meter(calls, elapsed):
    number(elapsed, 1800000)
    number(len(calls), 70)
    totals = Counter(requests=len(calls), ms=elapsed)
    for call in calls:
        hit, miss, out = (number(call[key], MAX_INPUT) for key in ('hit', 'miss', 'output'))
        number(hit + miss, MAX_INPUT)
        number(out, MAX_OUTPUT)
        totals.update(input=hit + miss, output=out, estimate=hit * 4 + miss * 200 + out * 800)
        if call['bill'] is None:
            totals['unbilled'] += 1
        else:
            totals['debited'] += number(call['bill'], RESERVE)
    return totals


def _rebuild(task, delivery, final):
    """Separate the clean evaluator's verdict from the agent's own retest."""
    require(delivery['format'] == task['format'] and task['format'] in ('worktree', 'patch', 'commit'),
            'wrong artifact type')
    if not all(delivery[k] is True for k in ('fresh', 'after_revoke', 'separate_identity')):
        return None
    if any(delivery[k] is None for k in ('rebuilt', 'preserved', 'goal', 'regression', 'paths')):
        return None
    same_base = delivery['head'] == task['head'] and delivery['initial'] == task['initial']
    exact = (delivery['rebuilt'] == final and delivery['diff'] == delivery['rebuilt_diff']
             and bool(delivery['diff']) and final != task['initial'])
    if task['format'] == 'commit':
        exact &= delivery['parent'] == task['head'] and delivery['tree'] == delivery['rebuilt']
    if task['format'] == 'patch':
        exact &= delivery['applied'] is True
    paths = set(delivery['paths'])
    scope = paths <= set(task['allowed']) and bool(paths.intersection(task['targets']))
    return (same_base and exact and scope and delivery['preserved'] is True
            and delivery['goal'] is True and delivery['regression'] is True)


def _source(action, targets):
    """Only pre-registered, actually displayed source or call-site evidence."""
    return (action['kind'] in ('read', 'command') and action['status'] == 'ok'
            and action.get('source') in targets and action.get('output')
            and action['before'] == action['after'])


def trial(task, row):
    """Score one first attempt. None is outside the valid denominator."""
    _, arm = row['slot'].split('-')
    calls = row['calls']
    cost = _meter(calls, row['elapsed'])
    require(type(row['attempt']) is int and row['attempt'] == 1 and row['violation'] is False,
            'violation or replay')
    finish = row['finish']
    require(finish in ('not_sent', 'interrupted', 'normal', 'failed', 'limit', 'unknown')
            and (finish == 'not_sent') == (not calls), 'inconsistent first send')
    if row['settled'] is not True:
        cost['pending'] = number(row['reserved'], CAP)
    else:
        require(row['reserved'] == 0, 'hold still open')
    verdict = dict(value=None, cost=cost, finish=finish, reason='missing')
    if not calls or finish in ('interrupted', 'unknown') or row['settled'] is not True or row['clean'] is not True:
        return verdict

    current = task['initial']
    tracked = {**task.get('compile', {}), **task['checks']}
    shown, seen_reads, last, failures = {}, {}, {}, {}
    repeat = Counter()
    expected, previous = 1, 0
    first_source = first_change = supported = trigger = relevant = None
    rebuilt = []
    touched, repaired = set(), set()
    failure_state = 'not_triggered'
    for index, call in enumerate(calls, 1):
        model = call['request']
        require(model == expected and previous <= number(call['ms'], row['elapsed'])
                and len(call['actions']) <= 8, 'unmatched model or clock')
        expected += 1 + len(call['actions'])
        previous = call['ms']
        if not all(call.get(k) for k in ('native', 'wire', 'stripped')):
            return verdict
        require(call['native'] == call['stripped'], 'extra experimental factor')
        if call['wire'] != call['native']:
            require(arm != 'M' and call['factor'] == arm, 'unregistered request delta')
            trigger = trigger or model
        if call['rebuilt']:
            rebuilt.append([model, call['prior_lookup'], call['current_lookup']])
        visible = set(call['visible'])
        require(visible <= shown.keys(), 'future or unknown observation')
        for request in sorted(visible):
            source = shown[request]
            if _source(source, task['targets']):
                first_source = first_source or dict(turn=index, requests=index, ms=previous, observation=request)
        for n, action in enumerate(call['actions'], 1):
            q = action['request']
            require(q == model + n and q not in shown, 'unmatched action')
            shown[q] = action
            kind, status = action['kind'], action['status']
            require(kind in ('read', 'check', 'edit', 'command'), 'unknown action')
            if action['approval'] == 'manual':
                cost['manual'] += 1
            if status == 'denied':
                require(action['before'] == action['after'], 'denied effect')
            elif kind != 'read':
                require(action['approval'] in ('manual', 'policy'), 'unapproved execution')
            before, after = action['before'], action['after']
            if not before or not after:
                return verdict
            require(current == before, 'discontinuous workspace')
            current = after
            if kind == 'read':
                require(before == after, 'read changed inputs')
                if not first_change and status == 'ok':
                    key = action['signature']
                    old = seen_reads.get(key)
                    if old:
                        if not action['output'] or not old['output']:
                            repeat['unknown'] += 1
                        elif old['before'] != before or old['output'] != action['output']:
                            repeat['changed'] += 1
                        elif old['request'] in visible:
                            repeat['same_visible'] += 1
                        else:
                            repeat['removed'] += 1
                    seen_reads[key] = action
            if before != after:
                last.clear()
                changed = set(action['paths']).intersection(task['targets'])
                touched.update(changed)
                if changed:
                    relevant = model
                    first_change = first_change or q
                    repaired.update(k for k in failures if changed.intersection(tracked[k]))
                    for r in sorted(visible):
                        src = shown[r]
                        if _source(src, changed) and src['before'] == before:
                            supported = supported or dict(edit=q, source=r)
            if kind == 'check' and action['signature'] in tracked:
                key = action['signature']
                if before != after or action['stable'] is not True:
                    last[key] = 'unknown'
                    failure_state = 'unknown'
                    continue
                relevant = model
                if status == 'completed':
                    code = number(action['exit'], 255)
                    last[key] = 'failed' if code else 'passed'
                    if code:
                        failures[key] = q
                        repaired.discard(key)
                elif status in ('denied', 'not_started', 'cancelled', 'guard', 'timeout'):
                    last[key] = 'not_run'
                    if failure_state == 'not_triggered' and status in ('not_started', 'denied'):
                        failure_state = 'not_started'
                else:
                    last[key] = 'unknown'
                    failure_state = 'unknown'
    require(current == row['final'], 'inconsistent final revision')
    checks = [last.get(key, 'not_run') for key in task['checks']]
    if 'unknown' in checks:
        retest = 'unknown'
    elif 'not_run' in checks:
        retest = 'incomplete'
    else:
        retest = 'failed' if 'failed' in checks else 'passed'
    rebuilt_ok = _rebuild(task, row['delivery'], current)
    verdict.update(first_source=first_source, first_change=first_change, supported=supported,
                   repeat=dict(repeat), retest=retest, trigger=trigger, rebuilt=rebuilt,
                   counted=bool(trigger and relevant and trigger <= relevant),
                   regression=row['delivery']['regression'] is False,
                   failure_state='confirmed' if failures else failure_state,
                   failures=sorted(failures), repaired=False)
    if rebuilt_ok is None or retest == 'unknown':
        return verdict
    delivered = finish == 'normal' and bool(touched) and retest == 'passed' and rebuilt_ok
    verdict.update(value=int(delivered), reason='valid',
                   repaired=delivered and any(last.get(k) == 'passed' for k in repaired))
    return verdict


def order_for(task, winner=None):
    index = int(task[1:])-1
    if task.startswith('D'):
        offset = index % len(ARMS)
        return ARMS[offset:]+ARMS[:offset]
    return (winner, 'M') if index%2 else ('M', winner)


def _phase(tasks, arms, trials):
    groups, pairs = {}, {}
    for arm in arms:
        planned = [trials.get(t + '-' + arm) for t in tasks]
        started = [r for r in planned if r and r['cost']['requests']]
        valid = [r for r in started if r['value'] is not None]
        deliveries = sum(r['value'] for r in valid)
        cost = Counter()
        for r in planned:
            if r:
                cost.update(r['cost'])
        changed = [r for r in valid if r['first_change']]
        groups[arm] = dict(planned=len(tasks), started=len(started), valid=len(valid), deliveries=deliveries,
                           failures=len(valid)-deliveries, missing=len(tasks)-len(valid), cost=dict(cost),
                           interrupted=sum(r['finish'] == 'interrupted' for r in started),
                           rate=deliveries / len(valid) if valid else None,
                           estimated_per_delivery=cost['estimate'] / deliveries if deliveries else None,
                           regressions=sum(r['regression'] for r in valid),
                           retests=dict(Counter(r['retest'] for r in changed)), changed=len(changed),
                           located=sum(bool(r['first_source']) for r in valid),
                           supported=sum(bool(r['supported']) for r in valid),
                           failed_check=sum(bool(r['failures']) for r in valid),
                           failure_states=dict(Counter(r['failure_state'] for r in valid)),
                           repaired=sum(r['repaired'] for r in valid),
                           rebuilt=sum(bool(r['rebuilt']) for r in valid),
                           rebuilt_delivery=sum(bool(r['rebuilt']) and r['value'] for r in valid))
        if arm == 'M':
            continue
        outcomes = dict(wins=[], losses=[], ties=[], missing=[], counted=[])
        for t, chosen in zip(tasks, planned, strict=True):
            base = trials.get(t + '-M')
            if not base or not chosen or None in (base['value'], chosen['value']):
                outcomes['missing'].append(t)
            elif base['value'] == chosen['value']:
                outcomes['ties'].append(t)
            elif base['value']:
                outcomes['losses'].append(t)
            else:
                outcomes['wins'].append(t)
                if chosen['counted']:
                    outcomes['counted'].append(t)
        pairs[arm] = outcomes
    return dict(groups=groups, pairs=pairs)


def assess(reg, rows, *, opened=False, product=False, synthetic=False):
    """Choose only after complete ordered D and, if eligible, complete paired V.

    opened and product must be independently verified by the caller. Product
    means the exact shipped assembly, public contract and final regressions
    all passed. No selection or candidate activation is performed here.
    """
    require(all(type(flag) is bool for flag in (opened, product, synthetic)), 'invalid gates')
    source = 'synthetic' if synthetic else 'autonomous'
    tasks = reg['tasks']
    require(reg['source'] == source and set(tasks) == LEVELS.keys()
            and all(tasks[k]['level'] == level and tasks[k]['checks'] and tasks[k]['repo']
                    for k, level in LEVELS.items()), 'registration mismatch')
    d, v = [[t for t in LEVELS if t.startswith(phase)] for phase in 'DV']
    repos = [{tasks[k]['repo'] for k in phase} for phase in (d, v)]
    require(min(map(len, repos)) >= 2 and not repos[0].intersection(repos[1]), 'repository overlap')
    trials, totals = {}, Counter()
    for row in rows:
        slot = row['slot']
        task, arm = slot.split('-')
        require(slot not in trials and task in tasks and arm in ARMS, 'duplicate or invalid slot')
        require(row['source'] == source and row['baseline'] == reg['baseline']
                and row['frozen'] == token(tasks[task]), 'source, baseline or task mismatch')
        trials[slot] = trial(tasks[task], row)
        totals.update(trials[slot]['cost'])
    require(totals['estimate'] + totals['pending'] <= number(reg['cap'], CAP)
            and totals['debited'] + totals['pending'] <= reg['cap'], 'over budget')
    diagnostic = _phase(d, ARMS, trials)
    result = dict(source=source, D=diagnostic, V=None, status='PARTIAL', candidate=None,
                  gain=None, selected=None, trials=trials, totals=dict(totals))
    groups = diagnostic['groups']
    complete = all(g['missing'] == 0 for g in groups.values())
    eligible = [arm for arm, pair in diagnostic['pairs'].items() if complete and pair['counted']
                and not pair['losses'] and not groups[arm]['regressions']]
    candidate = min(eligible, default=None, key=lambda arm: (
        -len(diagnostic['pairs'][arm]['counted']), groups[arm]['cost']['estimate'],
        groups[arm]['cost']['requests'], arm))
    require(not opened or candidate, 'premature validation opening')
    order = [t + '-' + arm for t in d for arm in order_for(t)]
    if opened:
        order += [t + '-' + arm for t in v for arm in order_for(t, candidate)]
    require(list(trials) == [key for key in order if key in trials], 'wrong order or validation arm')
    if not complete:
        return result
    if not candidate:
        return dict(result, status='COMPLETE', selected='M', V='NOT_TRIGGERED')
    validation = _phase(v, ('M', candidate), trials)
    result.update(candidate=candidate, V=validation)
    pair = validation['pairs'][candidate]
    if pair['missing']:
        return result
    wins = pair['counted']
    gain = (len({tasks[t]['repo'] for t in wins}) >= 2 and any(LEVELS[t] >= 3 for t in wins)
            and not pair['losses'] and not validation['groups'][candidate]['regressions'])
    return dict(result, status='COMPLETE', gain=gain, selected=candidate if gain and product else 'M')



# These generated controls never contain repository names, prompts or real
# assignments. A synthetic score exercises the arithmetic only.
def _sample(reg, name, arm, delivered):
    task = reg['tasks'][name]
    initial, final = task['initial'], token([name, 'result'])
    calls = []

    def action(kind, signature, status, before, after, **fields):
        return dict(kind=kind, signature=signature, status=status, before=before, after=after,
                    approval='policy', **fields)

    def turn(visible, *actions):
        model = 1 + sum(len(c['actions']) + 1 for c in calls)
        original = token([name, model])
        wire = token([arm, original]) if model == 6 and arm != 'M' else original
        calls.append(dict(request=model, ms=10*model, hit=0, miss=100, output=20, bill=36000,
                          native=original, stripped=original, wire=wire, factor=arm, visible=visible,
                          rebuilt=model == 8, prior_lookup=True, current_lookup=True,
                          actions=[dict(a, request=model+n) for n, a in enumerate(actions, 1)]))

    read = action('read', 'part', 'ok', initial, initial, source='src', output=token('source'))
    turn([], read)
    turn([2], read, action('check', 'test', 'completed', initial, initial, stable=True, exit=1))
    turn([2, 4, 5], action('edit', 'replace', 'ok', initial, final, paths=['src']))
    turn([7], *(action('check', check, 'completed', final, final, stable=True, exit=0)
                for check in task['checks']))
    turn([9, 10])
    delivery = dict(format=task['format'], head=task['head'], initial=initial, rebuilt=final,
                    diff=token('change'), rebuilt_diff=token('change'), paths=['src'], fresh=True,
                    after_revoke=True, separate_identity=True, goal=delivered, regression=True, preserved=True)
    return dict(source='synthetic', slot=name + '-' + arm, baseline=reg['baseline'], frozen=token(task),
                attempt=1, elapsed=150, calls=calls, finish='normal', settled=True, reserved=0, clean=True,
                violation=False, final=final, delivery=delivery)


def matrix(*, winner=True, validation=False):
    """Generate all synthetic positions in frozen dispatch order."""
    tasks = {name: dict(repo=name[0] + str(int(name[1:]) % 4), level=level, head=token([name, 'head']),
                        initial=token([name, 'initial']), checks={'test': ['src'], 'lint': ['src']},
                        targets=['src'], allowed=['src', 'tests'], format='worktree')
             for name, level in LEVELS.items()}
    reg = dict(source='synthetic', tasks=tasks, baseline=token('baseline'), cap=CAP)
    rows = []
    for name in tasks:
        if name.startswith('D'):
            for arm in order_for(name):
                rows.append(_sample(reg, name, arm, name != 'D01' or (winner and arm == 'C54')))
        elif validation:
            for arm in order_for(name, 'C54'):
                rows.append(_sample(reg, name, arm, name not in ('V01', 'V07') or arm == 'C54'))
    return reg, rows


def _reject(fn, reason):
    try:
        fn()
    except ValueError as exc:
        require(reason in str(exc), 'unexpected rejection: ' + str(exc))
        return str(exc)
    raise ValueError('negative control accepted: ' + reason)


def control():
    """Recalculate both legal branches and rejected evidence from synthetic inputs."""
    reg, rows = matrix(validation=True)

    def score(items, **options):
        return assess(reg, items, synthetic=True, **options)

    closed = assess(*matrix(winner=False), synthetic=True)
    waiting = score(rows[:60])
    gain = score(rows, opened=True)
    product = score(rows, opened=True, product=True)
    require(closed['status'] == 'COMPLETE' and closed['V'] == 'NOT_TRIGGERED' and closed['selected'] == 'M'
            and waiting['status'] == 'PARTIAL' and waiting['candidate'] == 'C54'
            and gain['status'] == 'COMPLETE' and gain['gain'] and gain['selected'] == 'M'
            and product['selected'] == 'C54' and gain['totals']['requests'] == 450,
            'selection gate')
    example = gain['trials']['D01-C54']
    require(example['repaired'] and example['trigger'] == 6 and example['supported'] == dict(edit=7, source=2)
            and example['repeat'] == {'same_visible': 1} and example['retest'] == 'passed',
            'missing decision evidence')

    def summary(r):
        return dict(state=r['status'], selection=r['selected'], candidate=r['candidate'], gain=r['gain'],
                    slots=len(r['trials']), requests=r['totals']['requests'], digest=token(r))

    cases = {}
    for key, reason in [('source', 'registration mismatch'), ('duplicate', 'duplicate'),
                        ('baseline', 'baseline'), ('order', 'wrong order'), ('leak', 'wrong order'),
                        ('budget', 'over budget'), ('replay', 'replay'), ('capacity', 'limit'),
                        ('factor', 'extra experimental'), ('violation', 'violation')]:
        data = deepcopy(rows[:60])
        row = data[3]
        registration = deepcopy(reg)
        if key == 'duplicate':
            data.append(row)
        if key == 'baseline':
            row['baseline'] = token('swapped')
        if key == 'order':
            data.reverse()
        if key == 'leak':
            data.append(rows[60])
        if key == 'budget':
            registration['cap'] = 1
        if key == 'replay':
            row['attempt'] = 2
        if key == 'capacity':
            row['calls'][0]['miss'] = MAX_INPUT + 1
        if key == 'factor':
            row['calls'][2]['stripped'] = token('extra')
        if key == 'violation':
            row['violation'] = True
        cases[key] = _reject(lambda: assess(registration, data, synthetic=key != 'source'), reason)

    for key in ('stale', 'self_write', 'missing_retest', 'independent_failure', 'scope', 'user_edit',
                'pending', 'unknown_cleanup', 'untested', 'interruption', 'untriggered', 'late', 'missing'):
        data = deepcopy(rows[:60])
        row = data[3]
        calls = row['calls']
        if key == 'stale':
            row['calls'] = calls[:3]
        if key == 'self_write':
            calls[3]['actions'][0].update(after='other', paths=['src'])
            calls[3]['actions'][1].update(before='other', after='other')
            row['final'] = row['delivery']['rebuilt'] = 'other'
        if key == 'missing_retest':
            calls[3]['actions'][1]['signature'] = 'other-cwd'
        if key == 'independent_failure':
            row['delivery']['goal'] = False
        if key == 'scope':
            row['delivery']['paths'].append('private')
        if key == 'user_edit':
            row['delivery']['preserved'] = False
        if key == 'pending':
            row.update(settled=False, reserved=RESERVE)
        if key == 'unknown_cleanup':
            row['clean'] = None
        if key == 'untested':
            row['delivery']['goal'] = None
        if key == 'interruption':
            row['finish'] = 'interrupted'
        if key in ('untriggered', 'late'):
            calls[2]['wire'] = calls[2]['native']
            if key == 'late':
                calls[-1]['wire'] = token('late')
        if key == 'missing':
            data.pop(3)
        result = score(data)
        pair = result['D']['pairs']['C54']
        require(result['candidate'] is None and not pair['counted'], 'false win ' + key)
        if key in ('untriggered', 'late'):
            require(pair['wins'] == ['D01'], 'untriggered raw win lost')
        elif key in ('stale', 'missing_retest', 'independent_failure', 'scope', 'user_edit'):
            require(result['trials'][row['slot']]['value'] == 0, 'invalid zero ' + key)
        else:
            require(result['status'] == 'PARTIAL', 'false completion ' + key)
        cases[key] = summary(result)

    for key in ('loss', 'untriggered_win', 'one_repo', 'low_only', 'regression', 'partial'):
        data = deepcopy(rows)
        by_slot = {row['slot']: row for row in data}
        if key == 'loss':
            lost = by_slot['V02-C54']
            lost['delivery']['goal'] = False
            lost['calls'][2]['wire'] = lost['calls'][2]['native']
        elif key == 'untriggered_win':
            call = by_slot['V07-C54']['calls'][2]
            call['wire'] = call['native']
        elif key in ('one_repo', 'low_only'):
            by_slot['V07-M']['delivery']['goal'] = True
            by_slot['V09-M' if key == 'one_repo' else 'V02-M']['delivery']['goal'] = False
        elif key == 'regression':
            by_slot['V02-M']['delivery']['goal'] = False
            by_slot['V02-C54']['delivery']['regression'] = False
        else:
            data.pop()
        result = score(data, opened=True, product=True)
        require(result['gain'] is (None if key == 'partial' else False)
                and result['selected'] == (None if key == 'partial' else 'M'), 'false gain ' + key)
        cases['V_' + key] = summary(result)
    return dict(source='synthetic', early=summary(closed), incomplete=summary(waiting),
                validation=summary(gain), product=summary(product), example=example, negative=cases)


def verify(report):
    """Compare all control evidence to a pure recomputation, without actions."""
    require(token(report) == token(control()), 'judging evidence mismatch')


if __name__ == '__main__':
    print(json.dumps(control(), sort_keys=True))
