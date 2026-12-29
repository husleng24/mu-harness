"""Offline reconciliation for the frozen, non-Store μ Submission client."""
import re

from goal import native_feedback
from goal.journal import v


# At most 70 decisions, 8 observations per decision and four metadata lines.
MAX_BYTES = 32768
_AUTH = {'position', 'kind', 'seq', 'request', 'model', 'action', 'name_sha256', 'arguments_sha256', 'allowed'}
_MODEL = {'position', 'kind', 'request', 'id', 'protocol', 'client_sha256', 'request_sha256',
          'reply_sha256', 'wire_sha256'}
_FAILURE = {'input', 'request', 'request_capacity', 'transport', 'timeout', 'cancelled', 'wire_capacity',
            'http_budget', 'http', 'protocol', 'length', 'unsupported_field', 'duplicate_id', 'action_limit',
            'arguments', 'output_capacity', 'history', 'unknown'}


def _require(ok):
    if not ok:
        raise ValueError('inconsistent native result')


def _integer(value):
    _require(type(value) is int and 0 <= value < 2**63)
    return value


def _digest(value):
    _require(type(value) is str and len(value) == 64 and re.fullmatch('[0-9a-f]{64}', value))


def _intents(rows, counts, position, stream, requests, task, trial):
    _require(type(position) is str and (position in v.MU_TRIALS or position == 'R41/F/linux/transport'))
    _require(_integer(trial) in (1, 2) or (trial == 3 and position == "R34/D1/A"))
    prefix = position.replace('/', '-') + f'-{trial}-'
    _require(_integer(stream) and 1 <= _integer(requests) <= 70)
    _require(type(rows) is list and 1 <= len(rows) <= 1+9*requests)
    _require(type(counts) is tuple and len(counts) == 3 and all(_integer(n) <= 8*requests for n in counts))
    _digest(task)
    models, votes = [], {}
    last = stamp = 0
    for i, row in enumerate(rows, 1):
        _require(type(row) is dict and row.keys() == {'stream', 'sequence', 'at_ms', 'intent'}
                 and _integer(row['stream']) == stream and _integer(row['sequence']) == i
                 and _integer(row['at_ms']) >= stamp)
        stamp = row['at_ms']
        item = row['intent']
        _require(type(item) is dict and item['position'] == position)
        request = _integer(item['request'])
        _require(request == 0 if i == 1 else last < request <= requests*9)
        last = request
        if item['kind'] == 'authorization':
            _require(item.keys() == _AUTH and _integer(item['seq']) == i and type(item['allowed']) is bool)
            for key in ('name_sha256', 'arguments_sha256'):
                _digest(item[key])
            model, action = _integer(item['model']), _integer(item['action'])
            if i == 1:
                _require(model == action == 0 and item['name_sha256'] == v.sha(b'open')
                         and item['arguments_sha256'] == task)
                _require(item['allowed'] or len(rows) == 1)
            else:
                _require(models and models[-1] == model and 1 <= action <= 8 and request == model+action)
                votes[request] = item['allowed']
        else:
            _require(i > 1 and item.keys() == _MODEL and item['kind'] == 'model' and item['protocol'] == 'chat')
            for key in ('request_sha256', 'reply_sha256', 'client_sha256', 'wire_sha256'):
                _digest(item[key])
            _require(item['client_sha256'] == item['request_sha256'] and item['reply_sha256'] == item['wire_sha256'])
            models.append(request)
            _require(len(models) <= requests and item['id'] == prefix+str(len(models)))
    allowed = sum(votes.values())
    _require(counts == (len(models), allowed, len(votes)-allowed))
    return rows[0]['intent']['allowed'], models, votes


def _number(text):
    _require(re.fullmatch('0|[1-9][0-9]{0,4}', text))
    return int(text)


def _fields(line, tag, keys):
    name, *fields = line.split(' ')
    _require(name == tag)
    result = {}
    for pair, key in zip(fields, keys.split(), strict=True):
        actual, value = pair.split('=')
        _require(actual == key)
        if tag == 'ATTEMPT' and key == 'stage':
            result[key] = value
        else:
            result[key] = -1 if key == 'finish' and value == '-1' else _number(value)
    return result


def _history(lines, models, votes):
    # Missing votes are legal for validation errors and pre-approval guards.
    # A second guard may still deny an approved request. Count only OBS rows.
    decisions, observed = [], dict(ok=0, error=0, denied=0)
    first_sizes = []
    model, kind, failure = 0, None, None
    for request, line in enumerate(lines, 1):
        tag, *parts = line.split(' ')
        if tag == 'DECISION':
            _require(not decisions or (kind == 0 and request > model+1))
            ident, kind, size = map(_number, parts[:-1])
            _require(ident == request and kind <= 3 and size <= 65536 and (kind != 1 or size > 0))
            if kind == 3:
                failure = parts[-1]
                _require(failure in _FAILURE and size)
            else:
                _require(parts[-1] == '-')
            model = request
            decisions.append(request)
            if len(decisions) <= 3:
                first_sizes.append(0)
        else:
            ident, origin, action, status, size = map(_number, parts)
            _require(tag == 'OBS' and kind == 0 and origin == model and ident == request == model+action
                     and 1 <= action <= 8 and status <= 2 and size <= 32768)
            vote = votes.get(request)
            if vote is False:
                _require(status == 2 and size == len(b'permission denied'))
            elif status == 2:
                _require(size and size != len(b'permission denied'))
            elif vote is None:
                _require(status == 1 and size == len(b'invalid tool or arguments'))
            observed[('ok', 'error', 'denied')[status]] += 1
            if len(decisions) <= 3:
                first_sizes[-1] += size
    # A local adapter failure can be committed before the next Chat post.
    if len(decisions) == len(models)+1:
        _require(failure in ('input', 'request', 'request_capacity') and decisions[:-1] == models)
    else:
        _require(decisions == models and failure not in ('request', 'request_capacity'))
    return decisions, kind, failure, observed, first_sizes


def _terminal(lines, attempt, models, votes, requests, extended):
    submission = _fields(lines[0], 'SUBMISSION',
                         'dispatched api ready incomplete cancelled archive_error pending_unknown check_error settlement_error')
    session = _fields(lines[1], 'SESSION', 'error dispatches summaries has_main')
    host = _fields(lines[2], 'HOST', 'kind error stage kernel finish request executed missing archived pending generation')
    history = lines[3:]
    decisions, kind, failure, outcomes, first_sizes = _history(history, models, votes)
    _require(all(n in (0, 1) for n in submission.values()) and submission['dispatched'] and not submission['api'])
    _require(session['has_main'] == 1 and not session['summaries'] and session['error'] <= 5
             and session['dispatches'] == len(decisions) <= requests)
    _require(host['kind'] <= 1 and host['error'] <= 11 and host['stage'] <= 7 and host['kernel'] <= 6
             and host['finish'] <= 6 and not host['archived'] and host['pending'] <= 9
             and host['executed'] <= 1 and host['missing'] <= host['executed'])
    # Only the fourth request can still fit the entire history in C's
    # extended suffix. Later requests always project, even when the cut
    # stays put. A failed decision never activates the candidate snapshot.
    initial = 4 if extended and native_feedback.retain_three(first_sizes) else 3
    _require(host['generation'] == max(0, len(decisions)-initial-int(kind == 3)))
    missing = [request for request in votes if request > len(history)]
    _require(not missing or missing == [len(history)+1] and kind == 0)
    unknown = (submission['pending_unknown'] or submission['settlement_error'] or host['pending']
               or host['missing'] or not attempt['closed'] or attempt['channel_failed']
               or any(votes[n] for n in missing))
    ready = False
    state = 'failed'
    if session['error'] == 3:
        # Session rejected the next model request at its dispatch barrier.
        # The corresponding Host is aborted by its caller, not completed.
        _require(host['kind'] == 1 and host['error'] == 7 and host['stage'] == 5 and not host['kernel']
                 and host['finish'] == -1 and host['request'] == len(history)+1 and not host['executed']
                 and not host['pending'] and not missing and kind == 0 and len(history) > decisions[-1]
                 and len(models) == requests)
        state = 'budget'
    elif host['kind'] == 0:
        # finish_run switches to MU_HOST_STAGE_CLEANUP on a clean kernel finish.
        _require(not host['error'] and host['stage'] == 4 and not host['kernel'] and not session['error']
                 and not host['executed'] and not host['pending'] and not missing
                 and host['request'] == len(history) and host['finish'] in (0, 1, 3)
                 and kind == {0: 1, 1: 2, 3: 3}[host['finish']])
        if not any(submission[k] for k in ('incomplete', 'cancelled', 'archive_error', 'pending_unknown',
                                           'check_error', 'settlement_error')):
            state = {1: 'completed', 2: 'refused', 3: 'failed'}[kind]
            ready = state == 'completed'
    else:
        _require(host['error'] and host['request'] in (len(history), len(history)+1))
        if host['executed']:
            _require(votes.get(host['request']) is True)
    _require(submission['ready'] == ready)
    return ('unknown' if unknown else state), failure, state == 'budget', outcomes


def check(raw, returncode, counts, rows, *, position, stream, requests, task_sha256, trial=1, extended=None):
    """Reconcile one bounded stderr capture against one trusted native stream.

    Supply the actual exit code, serve_submission tuple, the selected stream's
    native_intents rows, and independent launch identifiers. Supply a non-default trial
    only for a separately approved replacement. For F, supply extended from
    the selected, independently measured build. The IDs bind that selection
    to this stream but cannot establish authorization. Read MAX_BYTES+1
    bytes at most from that launch's exclusive pipe. The driver must verify
    EOF, process identity and teardown. Identical diagnostic bytes contain no
    stream identifier and cannot independently establish freshness.
    ValueError means no usable result. Stop and reconcile uncertain effects.
    Protocol completion and OBS status cannot establish filesystem changes,
    permission to continue, independent grading, delivery or task success.
    unknown_effects marks unresolved native evidence, not a project audit.
    """
    try:
        opened, models, votes = _intents(rows, counts, position, stream, requests, task_sha256, trial)
        if not position.endswith('/F') and position != 'R41/F/linux/transport':
            expected = position.endswith('/C')
            _require(extended is None or extended is expected)
            extended = expected
        _require(type(extended) is bool)
        _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and raw.endswith(b'\n'))
        _require(type(returncode) is int and returncode in (0, 1, 3))
        lines = raw[:-1].decode('ascii').split('\n')
        _require(1 <= len(lines) <= 4+9*requests and all(0 < len(line) <= 256 for line in lines))
        attempt = _fields(lines.pop(), 'ATTEMPT', 'stage seq posts replies allowed denied channel_failed closed completed')
        _require(attempt['seq'] == len(rows) and attempt['posts'] == attempt['replies'] == counts[0]
                 and (attempt['allowed'], attempt['denied']) == counts[1:]
                 and attempt['channel_failed'] <= 1 and attempt['closed'] <= 1)
        if attempt['stage'] == 'result':
            _require(opened and len(lines) >= 3)
            state, failure, budget, observed = _terminal(lines, attempt, models, votes, requests, extended)
        else:
            observed = dict(ok=0, error=0, denied=0)
            failure, budget = None, False
            _require(not lines and len(rows) == 1)
            _require(attempt['stage'] in ('open', 'run') if opened else attempt['stage'] == 'consent_denied')
            state = 'failed' if opened else 'consent_denied'
            if not attempt['closed'] or attempt['channel_failed']:
                state = 'unknown'
        _require(attempt['completed'] == (state == 'completed'))
        budget_exit = budget and attempt['closed'] and not attempt['channel_failed']
        expected = 0 if state == 'completed' else 3 if budget_exit else 1
        _require(returncode == expected)
        return dict(position=position, stream=stream, state=state, unknown_effects=state == 'unknown',
                    posts=counts[0], allowed=counts[1], denied=counts[2], observations=observed,
                    failure=failure, stderr_sha256=v.sha(raw), intents_sha256=v.object_digest(rows))
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
        raise ValueError('invalid native attempt evidence') from None
