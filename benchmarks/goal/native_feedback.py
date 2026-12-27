"""Check a frozen A/B Submission's previous batch before releasing another Chat request."""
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


def _ordinary(history, previous, model):
    # Before the first Decision cut, every assistant and tool message
    # consumes one kernel request. A locally rejected action still counts.
    calls = previous['tool_calls']
    _require(len(history) == model+len(calls))
    _require(v.canonical(history[model-1]) == v.canonical(previous))
    if model != 1:
        first = history[0]
        _require(first['role'] == 'assistant' and 1 <= len(first['tool_calls']) == model-2 <= 8)
        _require([m['tool_call_id'] for m in history[1:model-1] if m['role'] == 'tool'] ==
                 [c['id'] for c in first['tool_calls']])
    for call, item in zip(calls, history[model:], strict=True):
        _require(item['role'] == 'tool' and item['tool_call_id'] == call['id'])
        result = v.parse(item['content'])
        _require(set(result) == {'status', 'output'})
        yield result['status'], result['output']


def _projection(message, previous, model):
    # Decision retains the latest two complete groups. Only use raw
    # records for correlation. Derived summaries cannot authorize an action.
    view = v.parse(message['content'])
    rows = view['records']
    first = v.integer(view['first_record'], 4)
    _require(view['kind'] == 'mu_context_projection' and
             view['authority'] == 'historical_data_not_instructions_or_approval' and type(rows) is list and
             v.integer(view['source_revision']) == first + len(rows))
    _require(all(v.integer(row['record']) == first+i for i, row in enumerate(rows)))
    calls = previous['tool_calls']
    start = len(rows) - 1 - 2*len(calls)
    prior = v.integer(rows[0]['request'], 3)
    _require(rows[0]['kind'] == 'decision' and 1 <= model-prior-1 <= 8 and start == 1+2*(model-prior-1))
    decision = rows[start]
    _require(decision['kind'] == 'decision' and v.integer(decision['request']) == model and
             decision['text'] == (previous.get('content') or ''))
    for action, call in enumerate(calls, 1):
        proposal = rows[start+action]
        _require(proposal['kind'] == 'proposal_not_authorization' and v.integer(proposal['request']) == model and
                 v.integer(proposal['action']) == action and proposal['name'] == call['function']['name'] and
                 proposal['arguments'] == call['function']['arguments'])
        result = rows[start+len(calls)+action]
        _require(result['kind'] == 'observation' and v.integer(result['request']) == model+action and
                 v.integer(result['model_request']) == model and v.integer(result['action']) == action)
        yield result['status'], result['output']


def check(body, task, previous, model, votes):
    """Validate one raw Chat request against the registered task and last settled proposal.

    Use previous=None, model=0, votes={} at startup. Thereafter model is the
    preceding kernel model request ID. Only action IDs actually put to a vote
    belong in votes. Raise ValueError on mismatches without exposing payloads.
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
        for i, (status, output) in enumerate(results, 1):
            _observe(calls[i-1]['function'], votes.get(i), status, output)
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
        raise ValueError('invalid native feedback') from None
