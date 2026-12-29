"""Check a frozen μ Submission's previous batch before releasing another Chat request."""
from .journal import v


# Only these guards run before or after a vote in the A/B file and Bash
# profile. They return fixed diagnostics, not untrusted project output.
_RULES = {
    'Cannot verify the proposed rule scope',
    'Directory rule path or depth exceeds capacity',
    'Cannot verify AGENTS.md. Inspect workspace identity, permissions, links, size and encoding.',
    'Read the new directory rules in the previous observation before proposing this action again.',
    'AGENTS.md is no longer visible. Read the target at offset 0 before proposing this action.',
    "New or changed AGENTS.md. Use read_file on the target or its directory's AGENTS.md, then reconsider.",
}
_WRITE = {
    'Cannot inspect the write target for approval', 'Cannot allocate write review',
    'Write review directory close failed', 'Write review file close failed', 'Write review file exceeds capacity',
    'Cannot reopen workspace file; /proc/self/fd is required', 'Workspace file read failed',
    'Workspace file changed during read', 'Workspace file close failed',
}
_BEFORE = {
    'Write target changed since observation. Read the entire file before proposing an overwrite.',
    'Earlier write evidence exceeded capacity. Read the entire file before proposing an overwrite.',
    'An earlier action in this batch observed or changed this target. Review its result before overwriting.',
    'Unverified file contents. Read the entire file before proposing an overwrite.',
}
_AFTER = {'Write target changed during approval. Read the entire file before proposing an overwrite.'}


def _require(ok):
    if not ok:
        raise ValueError('invalid native feedback')


def _observe(fn, vote, status, output):
    _require(type(output) is str and status in ('ok', 'error', 'denied'))
    if vote is False:
        _require(status == 'denied' and output == 'permission denied')
    elif status == 'denied':
        name = fn['name']
        _require((name in ('bash', 'apply_edits', 'write_file') and output in _RULES) or
                 (name == 'write_file' and v.parse(fn['arguments']).get('overwrite') is True and
                  (output in _WRITE or output in (_AFTER if vote else _BEFORE))))
    elif vote is None:
        # The Host rejects an unknown tool or invalid arguments before asking.
        _require(status == 'error' and output == 'invalid tool or arguments')
    else:
        _require(not (status == 'error' and output == 'invalid tool or arguments'))


def recent(plan, position):
    """Use only the frozen study version, never a hint from the request."""
    version = position.split('/')[-1]
    if version != 'F':
        return version == 'C'
    return v.final_product(plan) == 'C'


def _ordinary(history, previous, model):
    # Before the first cut, one assistant or tool message per kernel request.
    groups, start = [], 0
    while start < len(history):
        decision = history[start]
        calls = decision['tool_calls']
        _require(decision['role'] == 'assistant' and type(calls) is list and 1 <= len(calls) <= 8)
        _require(len({call['id'] for call in calls}) == len(calls))
        end = start + 1 + len(calls)
        if end == len(history):
            _require(start+1 == model and v.canonical(decision) == v.canonical(previous))
        batch = []
        for call, item in zip(calls, history[start+1:end], strict=True):
            _require(item['role'] == 'tool' and item['tool_call_id'] == call['id'])
            result = v.parse(item['content'])
            _require(set(result) == {'status', 'output'})
            batch.append(result)
        groups.append(batch)
        _require(len(groups) <= 3)
        start = end
    return groups


def _projection(message, previous, model, *, minimum=2, maximum=3):
    # A retained suffix must contain complete, consecutive groups. Derived
    # summaries never supply votes, action identities or observation sizes.
    view = v.parse(message['content'])
    rows = view['records']
    first = v.integer(view['first_record'], 4)
    _require(view['kind'] == 'mu_context_projection' and
             view['authority'] == 'historical_data_not_instructions_or_approval' and type(rows) is list and
             v.integer(view['source_revision']) == first + len(rows))
    _require(all(v.integer(row['record']) == first+i for i, row in enumerate(rows)))
    request = v.integer(rows[0]['request'], 3)
    # Each dropped decision consumed one request/record and each action
    # consumed one request and two records. Record zero holds the task.
    dropped = 2*request-1-first
    _require(1 <= dropped and 2*dropped <= request-1 <= 9*dropped)
    groups, start = [], 0
    while start < len(rows):
        decision = rows[start]
        _require(decision['kind'] == 'decision' and v.integer(decision['request']) == request)
        split = start+1
        while split < len(rows) and rows[split]['kind'] == 'proposal_not_authorization':
            split += 1
        width = split-start-1
        _require(1 <= width <= 8 and split+width <= len(rows))
        batch = rows[split:split+width]
        latest = split+width == len(rows)
        if latest:
            _require(request == model and decision['text'] == (previous.get('content') or '')
                     and width == len(previous['tool_calls']))
        for action, result in enumerate(batch, 1):
            proposal = rows[start+action]
            _require(v.integer(proposal['request']) == request and v.integer(proposal['action']) == action)
            if latest:
                fn = previous['tool_calls'][action-1]['function']
                _require(proposal['name'] == fn['name'] and proposal['arguments'] == fn['arguments'])
            _require(result['kind'] == 'observation' and v.integer(result['request']) == request+action and
                     v.integer(result['model_request']) == request and v.integer(result['action']) == action)
        groups.append(batch)
        _require(len(groups) <= maximum)
        start = split+width
        request += 1+width
    _require(len(groups) >= minimum)
    return groups


def retain_three(sizes):
    """Frozen C keeps an extra group only within the measured observation byte bounds."""
    return len(sizes) == 3 and sizes[0] > 8192 and sum(sizes) <= 65536


def _window(groups, extended):
    _require(type(extended) is bool and groups)
    sizes = []
    for batch in groups:
        _require(all(row['status'] in ('ok', 'error', 'denied') and type(row['output']) is str for row in batch))
        sizes.append(sum(len(row['output'].encode()) for row in batch))
    if len(groups) == 3:
        _require(extended and retain_three(sizes))
    return groups[-1]


def check(body, task, previous, model, votes, *, extended=False):
    """Validate one raw Chat request against the registered task and last settled proposal.

    Use previous=None, model=0, votes={} at startup. Thereafter model is the
    preceding kernel model request ID. Only action IDs actually put to a vote
    belong in votes. Set extended only
    for the registered C policy. Raise ValueError without exposing payloads.
    """
    try:
        _require(type(body) is bytes and 0 < len(body) <= 262144 and type(task) is bytes
                 and 0 < len(task) <= 16384 and b'\0' not in task and type(model) is int and type(votes) is dict)
        system, user, *history = v.parse(body.decode('utf-8'))['messages']
        _require(system['role'] == 'system' and user['role'] == 'user')
        envelope = v.parse(user['content'])
        _require(set(envelope) == {'task', 'workspace_rules'} and envelope['task'].encode() == task)
        rules = envelope['workspace_rules']
        _require(rules is None or (set(rules) == {'source', 'content'} and
                 rules['source'] == 'workspace-root/AGENTS.md' and type(rules['content']) is str))
        if previous is None:
            _require(model == 0 and not votes and not history)
            return
        calls = previous['tool_calls']
        _require(model > 0 and previous['role'] == 'assistant' and type(calls) is list and 1 <= len(calls) <= 8)
        _require(len({c['id'] for c in calls}) == len(calls))
        _require(all(type(k) is int and 1 <= k <= len(calls) and type(b) is bool for k, b in votes.items()))
        if len(history) == 1 and history[0]['role'] == 'user':
            results = _projection(history[0], previous, model)
        else:
            results = _ordinary(history, previous, model)
        for i, row in enumerate(_window(results, extended), 1):
            _observe(calls[i-1]['function'], votes.get(i), row['status'], row['output'])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
        raise ValueError('invalid native feedback') from None


def published_batch(history, previous, model):
    """Match a captured latest batch for offline comparison with Store.

    The experiment's window policy may change. Only a whole matching group
    identifies the observations. A derived summary alone supplies no proof.
    """
    width = len(previous['tool_calls'])
    if len(history) == 1 and history[0]['role'] == 'user':
        return _projection(history[0], previous, model, minimum=1, maximum=70)[-1]
    # The adapter can also append native messages to an earlier projection.
    # Reuse the same matching rules on the native suffix, where the first
    # element now occupies local position one.
    batch, = _ordinary(history[-width-1:], previous, 1)
    return batch


def rejection_stage(function, vote, status, output):
    """Classify a published local rejection without an execution attempt."""
    if vote is None and status == 'denied' and output == 'permission denied':
        return 'unknown'
    _observe(function, vote, status, output)
    if vote is False:
        return 'denied'
    if status == 'denied':
        return 'guard_after' if vote else 'guard_before'
    _require(vote is None and status == 'error')
    return 'invalid'
