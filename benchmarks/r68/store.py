"""Read closed Store files and reconcile side-channel evidence. Never execute a proposal."""
from contextlib import closing
from pathlib import Path
import sqlite3

from clients.attempt_capture import admitted_calls
from goal import native_feedback
from goal.journal import v


def require(ok):
    if not ok:
        raise ValueError('inconsistent R68 sources')


def _events(events):
    # Bound by one Chat request and reply per dispatch and one vote and
    # measured result per action. Unknown external timestamps stay absent.
    require(type(events) is list and 1 <= len(events) <= 1 + 70*(2+2*8))
    start = prev = v.integer(events[0]['ns'])
    require(events[0]['kind'] == 'start')
    indexed = {}
    for e in events[1:]:
        ns = v.integer(e['ns'])
        require(ns >= prev)
        prev = ns
        key = (e['kind'], v.integer(e['request'], 1))
        require(key not in indexed)
        indexed[key] = e | dict(elapsed=ns-start)
    return indexed


def _snapshot(path, run):
    # Use one read transaction, after the exclusive Store writer closes.
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        meta, = db.execute('SELECT parent,goal,finish,host_error,session_error FROM runs WHERE id=?', (run,))
        records = list(db.execute('''SELECT idx,request,kind,decision,model,action,status,name,body,published
                                   FROM records WHERE run=? AND stream=0 ORDER BY idx LIMIT 1192''', (run,)))
        attempts = list(db.execute('''SELECT request,first_idx,kind,model,action,reviewed
                                     FROM attempts WHERE run=? AND stream=0 ORDER BY request LIMIT 631''', (run,)))
    require(len(records) <= 1+70*17 and len(attempts) <= 70*9)
    require(all(r['idx'] == i and r['published'] in (0, 1) for i, r in enumerate(records)))
    indexed = {a['request']: a for a in attempts}
    require(len(indexed) == len(attempts))
    return meta, records, indexed


def _wire(events, turn, kind):
    event = events.pop((kind, turn['model']), None)
    raw = event['body'] if event else None
    if event:
        require(type(raw) is bytes and 0 < len(raw) <= (262144 if kind == 'model' else 1048576))
    turn['input_sha256' if kind == 'model' else 'reply_sha256'] = v.sha(raw) if event else None
    turn['sent_ns' if kind == 'model' else 'reply_ns'] = event['elapsed'] if event else None
    return raw


def _visible(raw, envelope, prior, previous):
    if not raw:
        return
    system, user, *history = v.parse(raw)['messages']
    require(system['role'] == 'system' and user['role'] == 'user' and user['content'] == envelope)
    if not prior:
        require(not history)
    elif previous:
        batch = native_feedback.published_batch(history, previous, prior['model'])
        for call, row in zip(prior['calls'], batch, strict=True):
            require(call['status'] == row['status'] and v.sha(row['output'].encode()) == call['output_sha256'])
            call['shown_request'] = prior['model']+1+len(batch)


def _exit_code(row, operation):
    try:
        payload = v.parse(row['body'])
    except ValueError:
        return None
    if payload.get('checked') is not True:
        return None
    code = v.integer(payload['exit_code'])
    require(payload['started'] is True and not any(payload[key] for key in (
        'signal', 'launch_errno', 'timed_out', 'cancelled', 'output_incomplete')))
    require(payload['error'] == ('process_exit' if code else 'none'))
    require(operation == ('checked' if code else 'effect'))
    return code


def _edit_failure(proposal, obs, attempt):
    # Only the Store's settled attempt can establish the failure kind. Check the
    # native evidence before redaction discards the error and proposal text.
    require(proposal['name'] == 'apply_edits' and attempt['reviewed'] == 0
            and obs and obs['published'] and obs['status'] == 'error')
    edits = v.parse(proposal['body'])['edits']
    receipt = v.parse(obs['body'])
    require(type(edits) is list and 1 <= len(edits) <= 8
            and receipt['applied'] is False and receipt['change'] is None
            and receipt['durability_confirmed'] is False and receipt['cleanup_pending'] is False
            and receipt['cleanup_error'] == 'none')
    if attempt['kind'] == 'missing':
        require(receipt['error'] == 'target_missing' and 'edit_index' not in receipt)
    else:
        index = v.integer(receipt['edit_index'], 1)
        require(index <= len(edits) and (receipt['error'] in ('no_match', 'multiple_matches')
                or (receipt['error'] == 'overlapping_edits' and index > 1)))


def _call(proposal, obs, attempt, events, wire_call):
    model, action = proposal['request'], proposal['action']
    name = proposal['name']
    fn = dict(name=name, arguments=proposal['body'])
    request = model+action
    category = {'apply_edits':'edit', 'write_file':'edit', 'read_file':'read', 'bash':'command'}.get(name, 'other')
    vote = events.pop(('vote', request), None)
    result = events.pop(('result', request), None)
    if vote:
        require((v.integer(vote['model']), v.integer(vote['action']), vote['tool']) == (model, action, name)
                and v.canonical(vote['args']) == v.canonical(v.parse(fn['arguments'])))
    call = dict(model=model, request=request, action=action, category=category, proposal_sha256=v.object_digest(fn),
                tool_id=None, approved=vote['allowed'] if vote else None, vote_ns=vote['elapsed'] if vote else None,
                result_ns=result['elapsed'] if result else None, before_sha256=vote['before_sha256'] if vote else None,
                after_sha256=result['after_sha256'] if result else None, operation=None, status=None,
                output_sha256=None, observation=None, shown_request=None, rejection=None, exit_code=None)
    if wire_call:
        require(wire_call['action'] == action and wire_call['proposal_sha256'] == call['proposal_sha256'])
        call['tool_id'] = wire_call['tool_id']
    if attempt:
        require((attempt['model'], attempt['action']) == (model, action))
        call['operation'] = attempt['kind']
        if attempt['kind'] in ('conflict', 'missing'):
            _edit_failure(proposal, obs, attempt)
    if obs:
        require((obs['model'], obs['action'], obs['request']) == (model, action, request))
        if attempt:
            require(attempt['first_idx'] == obs['idx'])
        if obs['published']:
            call.update(status=obs['status'], output_sha256=v.sha(obs['body'].encode()), observation=obs['idx'])
            if not attempt:
                call['rejection'] = native_feedback.rejection_stage(fn, call['approved'], obs['status'], obs['body'])
            elif category == 'command':
                call['exit_code'] = _exit_code(obs, attempt['kind'])
                if attempt['kind'] == 'checked':
                    require(attempt['reviewed'] == 0)
    return call


def read_run(path, run, task_sha256, initial_sha256, events, review):
    """Read the main Host's primary stream. Keep unpublished observations out of model history."""
    try:
        meta, rows, attempts = _snapshot(path, v.integer(run, 1))
    except (sqlite3.Error, OSError):
        raise ValueError('unavailable R68 Store') from None
    events = _events(events)
    user = rows[0]
    require(user['kind'] == 'user' and user['request'] == 0 and user['published'])
    require(v.parse(user['body'])['task'] == meta['goal'])
    previous, turns = None, []
    idx = 1
    for model in sorted(a['request'] for a in attempts.values() if a['kind'] == 'model'):
        attempt = attempts.pop(model)
        require(attempt['first_idx'] == idx and attempt['model'] is None and attempt['action'] is None)
        turn = dict(model=model, record=None, decision=None, calls=[])
        _visible(_wire(events, turn, 'model'), user['body'], turns[-1] if turns else None, previous)
        wire = _wire(events, turn, 'reply')
        turns.append(turn)
        previous = None
        if idx == len(rows):
            continue
        decision = rows[idx]
        require(decision['kind'] == 'decision' and decision['request'] == model)
        idx += 1
        begin = idx
        while idx < len(rows) and rows[idx]['kind'] == 'proposal':
            require(rows[idx]['request'] == model and rows[idx]['published'] == decision['published'])
            idx += 1
        proposals = rows[begin:idx]
        if not decision['published']:
            require(idx == len(rows))
            continue
        turn.update(record=decision['idx'], decision=decision['decision'])
        if wire and proposals:
            choice, = v.parse(wire)['choices']
            previous = choice['message']
            require(previous['role'] == 'assistant' and (previous.get('content') or '') == decision['body'])
            calls = admitted_calls(previous)
        else:
            calls = [None]*len(proposals)
        for proposal, wire_call in zip(proposals, calls, strict=True):
            request = model + proposal['action']
            obs = rows[idx] if idx < len(rows) and rows[idx]['kind'] == 'observation' else None
            if obs:
                idx += 1
            turn['calls'].append(_call(proposal, obs, attempts.pop(request, None), events, wire_call))
    require(idx == len(rows) and not events and not attempts)
    return dict(schema='mu-r68-1', task_sha256=task_sha256, prompt_sha256=v.sha(meta['goal'].encode()),
                run=run, parent=meta['parent'], initial_sha256=initial_sha256, turns=turns, review=review,
                completed=all(meta[key] == 0 for key in ('finish', 'host_error', 'session_error')))
