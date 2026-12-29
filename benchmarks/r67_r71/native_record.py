"""Offline evidence for official Pi and Codex. Never infer a μ Store or execute a tool."""
from goal import cli_scope
from verify_goal import canonical, fingerprint, integer, object_digest, parse, sha
from r68 import trace
from . import cases, native_console, trace_review, trial_record
from .native_image import RELEASE

check = trial_record._require
fields = trace.fields
_ACTION = ('turn callback_sha256 name mode {} before_sha256 after_sha256 status bytes output_sha256')
_FIELDS = {'pi': _ACTION.format('operations error observed_sha256').split(),
           'codex': _ACTION.format('order post_sha256').split()}
_MODES = {'pi': dict(bash='execute', write='write', edit='write', read='read'),
          'codex': dict(exec_command='execute', apply_patch='write')}
_TRACE = ('schema client models votes fields actions counts blocked unobserved completed '
          'task_sha256 prompt_sha256 initial_sha256 final_sha256')
_VOTE = ('request model action name mode call_sha256 arguments_sha256 callback_sha256 '
         'proposed_sha256 before_sha256')
_INVALID = (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError)


def _action(client, vote, a, turn, orders):
    name, mode = vote['name'], vote['mode']
    check(mode in ('deny', _MODES[client][name]) and a['mode'] == mode and integer(a['turn'], 1) == turn
          and a['name'] == ('Bash' if name == 'exec_command' else name)
          and a['callback_sha256'] == vote['callback_sha256'])
    before, after = a['before_sha256'], a['after_sha256']
    if mode in ('execute', 'write'):
        fingerprint(after)
        check(before == vote['before_sha256'] and (mode == 'write' or after == before))
    else:
        check(before is after is None)
    if a['status'] is None:
        check(a['output_sha256'] is a['bytes'] is None)
    else:
        check(mode == 'execute' and integer(a['status']) <= 255 and integer(a['bytes']) <= 131072)
        fingerprint(a['output_sha256'])
    if client == 'codex':
        if mode == 'deny':
            check(a['order'] is a['post_sha256'] is None)
        else:
            fingerprint(a['post_sha256'])
            check((mode == 'execute') == (a['status'] is not None))
            orders.append((integer(a['order'], 1), turn, mode))
        return
    ops = a['operations']
    allowed = dict(bash={'exec'}, read={'access', 'readFile'}, edit={'access', 'readFile', 'writeFile'},
                   write={'mkdir', 'writeFile'})
    check(type(a['error']) is bool and ops == sorted(set(ops)) and set(ops) <= allowed[name]
          and (mode != 'deny' or (not ops and a['error']))
          and ('exec' in ops) == (a['status'] is not None))
    if not a['error']:
        check(dict(bash='exec', read='readFile', edit='writeFile', write='writeFile')[name] in ops)
    if mode == 'write' and before != after:
        check('writeFile' in ops or 'mkdir' in ops)
    fingerprint(a['observed_sha256'])
    check(vote.get('observed_sha256', a['observed_sha256']) == a['observed_sha256'])


def _inspect(raw):
    """Rebuild approval, action, command and revision order from the compact native records."""
    client, models, votes = raw['client'], raw['models'], raw['votes']
    check(raw['schema'] == 'mu-native-1' and raw['fields'] == _FIELDS[client]
          and type(raw['completed']) is type(raw['blocked']) is bool
          and not (raw['completed'] and raw['blocked'])
          and type(models) is list and 1 <= len(models) <= 70
          and type(votes) is list and type(raw['actions']) is list
          and len(raw['actions']) == len(votes) <= len(models)*8)
    for key in ('task_sha256', 'prompt_sha256', 'initial_sha256', 'final_sha256'):
        fingerprint(raw[key])
    current = raw['initial_sha256']
    changes, items, commands, orders = [], [], [], []
    seq, pos, denied, unobserved = 1, 0, 0, 0
    used = set()
    for turn, model in enumerate(models, 1):
        fields(model, 'id request client_sha256 protocol upstream_sha256 reply_sha256 wire_sha256')
        check(model['id'] == str(turn) and integer(model['request'], 1) == seq
              and model['protocol'] == ('chat' if client == 'pi' else 'responses'))
        for key in ('client_sha256', 'upstream_sha256', 'reply_sha256', 'wire_sha256'):
            fingerprint(model[key])
        seq += 1
        proposals = []
        while pos < len(votes) and votes[pos]['model'] == model['request']:
            v = votes[pos]
            observed = turn != len(models)
            fields(v, _VOTE+(' observed_sha256' if observed else ''))
            check(integer(v['request'], 1) == seq and integer(v['model'], 1) == model['request']
                  and v['before_sha256'] == current and v['call_sha256'] not in used)
            used.add(v['call_sha256'])
            for key in ('call_sha256', 'callback_sha256', 'arguments_sha256', 'proposed_sha256'):
                fingerprint(v[key])
            proposals.append(integer(v['action'], 1))
            values = raw['actions'][pos]
            check(type(values) is list)
            a = dict(zip(raw['fields'], values, strict=True))
            _action(client, v, a, turn, orders)
            mode, status = v['mode'], a['status']
            denied += int(mode == 'deny')
            if mode == 'write' and current != a['after_sha256']:
                changes.append((seq, current, a['after_sha256']))
                current = a['after_sha256']
            if observed:
                fingerprint(v['observed_sha256'])
                if status is not None or (mode == 'read' and not a['error']):
                    items.append(dict(request=seq, observation_sha256=v['observed_sha256'],
                                      exit_code=status, status='error' if status else 'ok'))
            else:
                unobserved += 1
            if status is not None:
                commands.append(dict(request=seq, before_sha256=current, exit_code=status,
                                     attempted=True, approved=True, output_sha256=a['output_sha256']))
            pos += 1
            seq += 1
        check(len(proposals) <= 8 and sorted(proposals) == list(range(1, len(proposals)+1)))
    # Parallel read-only commands may finish in either order. An edit cannot
    # cross a pending command, another edit or the next model boundary.
    check(sorted(order for order, _, _ in orders) == list(range(1, len(orders)+1)))
    for i, (order, turn, _) in enumerate(orders, 1):
        if i != order:
            check(all(x[1:] == (turn, 'execute') for x in orders[min(i, order)-1:max(i, order)]))
    check(pos == len(votes) and current == raw['final_sha256']
          and canonical(raw['counts']) == canonical([len(models), len(votes)-denied, denied])
          and integer(raw['unobserved']) == unobserved and not (raw['completed'] and unobserved))
    return changes, items, commands


def _private(result):
    raw, launch = result['trace'], result['launch']
    fields(raw, _TRACE)
    check(raw['client'] == launch['version']['entry'] and raw['task_sha256'] == launch['case_sha256']
          and raw['prompt_sha256'] == launch['prompt_sha256'] and raw['initial_sha256'] == launch['input_sha256']
          and integer(result['exit']) in (0, 1) and raw['completed'] == (result['exit'] == 0))
    changes, items, _ = _inspect(raw)
    check(type(result['observations']) is list and type(result['changes']) is list)
    for (req, before, after), delta in zip(changes, result['changes'], strict=True):
        fields(delta, 'request before_sha256 after_sha256 files')
        check(integer(delta['request'], 1) == req and delta['before_sha256'] == before
              and delta['after_sha256'] == after and type(delta['files']) is dict and delta['files'])
    pending = {v['request']: v for v in raw['votes'] if 'observed_sha256' in v}
    rows = {}
    for row in result['observations']:
        fields(row, 'request tool arguments output')
        req = integer(row['request'], 1)
        v = pending.pop(req)
        name = row['tool']
        check(name == v['name'] and type(row['output']) is str and object_digest(row['output']) == v['observed_sha256'])
        args = parse(row['arguments'])
        check(type(args) is dict and row['arguments'] == cases._encode(args).decode())
        patch = name == 'apply_patch'
        if patch:
            fields(args, 'input')
        data = args['input'].encode() if patch else canonical(args).encode()
        check(sha(data) == v['arguments_sha256'] and (not patch or v['proposed_sha256'] == v['arguments_sha256']))
        if v['mode'] != 'deny':
            scope = cli_scope._classify(raw['client'], name, data, patch)
            check(native_console._mode(name, args, dict(scope=scope)) == v['mode'])
        rows[req] = row
    check(not pending)
    return [dict(rows[item['request']], **item) for item in items]


def observations(result):
    """Return private successful reads and executed commands that entered the next model input."""
    try:
        return _private(result)
    except _INVALID:
        raise ValueError('invalid private native observation records') from None


def check_votes(result, actions):
    """Reconcile every desktop decision with the authenticated guest, including terminal denials."""
    try:
        check(type(actions) is list)
        for decision, vote in zip(actions, result['trace']['votes'], strict=True):
            fields(decision, 'item revision_sha256 allowed')
            item = decision['item']
            fields(item, 'request model action tool args')
            check(all(integer(item[k], 1) == integer(vote[k], 1) for k in ('request', 'model', 'action'))
                  and item['tool'] == vote['name'] and decision['revision_sha256'] == vote['before_sha256']
                  and decision['allowed'] is (vote['mode'] != 'deny') and type(item['args']) is dict)
            if item['tool'] == 'apply_patch':
                fields(item['args'], 'input')
                digest = sha(item['args']['input'].encode())
            else:
                digest = object_digest(item['args'])
            check(digest == vote['arguments_sha256'])
        return True
    except _INVALID:
        raise ValueError('unmatched native approval') from None


def analyze(raw):
    """Replay a redacted native receipt. No project, private output or tool arguments required."""
    fields(raw, _TRACE+' review')
    changes, items, commands = _inspect(raw)
    review = raw['review']
    fields(review, 'relevance contributions delivery')
    decisions = review['relevance']
    labels = {d['request']: dict(observation_sha256=d['observation_sha256'], proof_sha256=d['proof_sha256'],
                                 facts=d['kinds']) for d in decisions}
    checked, facts = trace_review._labels(items, labels)
    check(checked is not None and canonical(checked) == canonical(decisions))
    first = {}
    start, final = raw['initial_sha256'], raw['final_sha256']
    last = changes[-1][0] if changes else None
    # Like μ, a relevant failure invalidates every earlier passing test.
    # Codex can start adjacent approved checks in a different order.
    order = {v['request']: a[raw['fields'].index('order')] if raw['client'] == 'codex' else v['request']
             for v, a in zip(raw['votes'], raw['actions'], strict=True) if v['mode'] == 'execute'}
    checks = [f for f in facts if f['kind'] in ('test', 'failure') and f['request'] > (last or 0)]
    for fact in sorted(checks, key=lambda f: order[f['request']]):
        if fact['kind'] == 'failure':
            first.pop('retest', None)
        elif start != final:
            first.setdefault('retest', dict(request=fact['request']))
    result = dict(initial_sha256=start, final_sha256=final, task_sha256=raw['task_sha256'],
                  requests=len(raw['models']), actions=len(raw['actions']), checks=len(commands),
                  first_change=changes[0][0] if changes else None, last_change=last, first_effective=None,
                  retested='retest' in first, completed=raw['completed'], commands=commands, first=first,
                  complete_capture=True)
    delivery = review['delivery']
    check(type(delivery) is dict and delivery['approved'] == delivery['delivered'])
    if delivery['delivered']:
        check(0 < integer(delivery['approved_ns']) < integer(delivery['delivered_ns']) < 2**63)
    trace._delivery(delivery, first, result, lambda ns: ns, True)
    contributions = review['contributions']
    revisions = []
    for (req, _, after), grade in zip(changes, contributions['rows'], strict=True):
        proof = grade['proof_sha256'] if grade['effective'] is True else None
        if proof and result['first_effective'] is None:
            result['first_effective'] = req
        revisions.append((req, after, proof))
    trace._contributions(contributions, revisions, result)
    return result


def _version(launch):
    v = launch['version']
    client = v['entry']
    fields(v, 'entry release source_sha256 adapter_sha256 binary_sha256 config_sha256 executor_sha256'
           + (' node_sha256' if client == 'pi' else ''))
    for key in v:
        if key.endswith('_sha256'):
            fingerprint(v[key])
    manifest = launch['manifest_sha256']
    fingerprint(manifest)
    check(v['release'] == RELEASE[client] and v['executor_sha256'] == cases._digest([manifest, v['adapter_sha256']])
          and launch['channel_sha256'] == cases._digest([launch['workspace_sha256'], manifest, launch['config'], v]))


def build(audit, position, trial, *, events, result, judged, relevance, proof):
    """As trial_record.build for a closed Pi or Codex run with its exact launch.version frozen.

    Use native_record.observations for relevance. observation_sha256 hashes the native
    rendered text as a JSON string. Supply {} for an explicitly reviewed empty set.
    The product digest is the original client binary. Codex requires a Responses probe.
    """
    try:
        check(position.split('/')[1] in ('Pi', 'Codex'))
        launch, raw = result['launch'], result['trace']
        _version(launch)
        row = trial_record._binding(audit, position, trial, proof, launch, judged)
        check(raw['final_sha256'] == judged['final_sha256']
              and judged['pins']['deps_sha256'] == launch['deps_sha256']
              and judged['attempt_sha256'] == cases._digest({k: result[k] for k in ('changes', 'delivery')}))
        fingerprint(launch['deps_sha256'])
        decisions, _ = trace_review._labels(_private(result), relevance)
        check(decisions is not None)
        grades = judged['changes']
        check(judged['review_complete'] is all(g['effective'] is not None for g in grades))
        contributions = dict(target_total=judged['pins']['target_total'],
                             preserved_total=judged['pins']['preserved_total'], rows=grades)
        review = dict(relevance=decisions, contributions=contributions, delivery=trace_review._delivery(result, judged))
        public = dict(raw, review=review)
        report = analyze(public)
        row.update(request_limit=launch['config']['requests'], prompt_sha256=launch['prompt_sha256'])
        _verify_trial(row, public)
        trial_record._service(audit, row, events, raw['models'], proof['identity'])
        return trial_record._files(audit, row, public, report, judged)
    except _INVALID:
        raise ValueError('inconsistent native attempt or unavailable evidence') from None


def _verify_trial(row, raw):
    check(raw['client'] == row['entry'] and raw['prompt_sha256'] == row['prompt_sha256']
          and (not raw['blocked'] or (len(raw['models']) == row['request_limit'] and row['terminal'] == 'budget')))


def replay(row, raw):
    """Replay the action stream for the expected client, terminal and request limit."""
    result = analyze(raw)
    _verify_trial(row, raw)
    return result
