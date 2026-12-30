"""Join one-turn CLI activity records with the study's per-action authorization history."""
import re


PROPOSAL = re.compile(r'(proposed|uncommitted-proposal) model=(\d+) action=(\d+) tool=([\w-]+)')
OBSERVED = re.compile(r'(observed|uncommitted) request=(\d+) model=(\d+) action=(\d+) '
                      r'status=(ok|error|denied)( .*)?')
MISSING = re.compile(r'request=(\d+) executed=[01] observation=missing')
PROCESS = re.compile(r' forked=(yes|no) child_exit=(unknown|\d+) launch_errno=(\d+) signal=(\d+) '
                     r'timed_out=(yes|no) cancelled=(yes|no) prior_same_command=(?:unknown|\d+) '
                     r'last_replacement=\d+ file_effects=unknown')
CHANGE = re.compile(r' applied=(yes|no|unknown) durable=(yes|no) cleanup_pending=(yes|no) '
                    r'path=(?:unknown|"[^"]*")')
WRITES = {'write_file', 'apply_edits'}
REVIEWED = WRITES | {'bash', 'read_job'}
TOOLS = REVIEWED | {'read_file', 'search_text', 'find_paths', 'read_evidence', 'unknown',
                    'load_skill', 'start_process', 'send_job_input', 'stop_job', 'delegate'}
REVIEW = {'request', 'model', 'action', 'name', 'allowed', 'before', 'check', 'signature'}
EMPTY = dict(request=None, before=None, after=None, allowed=None, check=None, signature=None,
             forked=None, launch_errno=None, signal=None, timed_out=None, cancelled=None, exit=None,
             applied=None, durable=None, cleanup_pending=None)


def _require(condition):
    if not condition:
        raise ValueError('invalid or mismatched CLI activity')


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def _details(row, status, detail):
    name = row['name']
    if status == 'denied':
        _require(not detail)
        if name in WRITES:
            row['applied'] = False
        return
    if name in WRITES:
        if detail == ' applied=unknown evidence=unavailable':
            return
        m = CHANGE.fullmatch(detail)
        _require(m)
        row.update(applied={'yes': True, 'no': False, 'unknown': None}[m[1]],
                   durable=m[2] == 'yes', cleanup_pending=m[3] == 'yes')
    elif name == 'bash':
        if detail == ' forked=unknown evidence=unavailable':
            return
        m = PROCESS.fullmatch(detail)
        _require(m)
        code = None if m[2] == 'unknown' else int(m[2])
        _require(code is None or code <= 255)
        row.update(forked=m[1] == 'yes', launch_errno=int(m[3]), signal=int(m[4]),
                   timed_out=m[5] == 'yes', cancelled=m[6] == 'yes')
        # A failed exec may have forked and returned 127. A killed or cancelled
        # child can also have a numeric exit, but it is not a completed check.
        if row['forked'] and not (row['launch_errno'] or row['signal'] or row['timed_out'] or row['cancelled']):
            row['exit'] = code
    else:
        _require(not detail)


def _activity(diagnostic):
    rows = []
    observed = 0
    model = count = 0
    summarized = False
    for line in diagnostic.split('\n'):
        if not line.startswith('activity '):
            continue
        _require(line.startswith('activity turn=0 '))
        event = line[len('activity turn=0 '):]
        if event.startswith('committed '):
            _require(not summarized)
            summarized = True
            continue  # Aggregate totals never identify a requested command.
        m = PROPOSAL.fullmatch(event)
        if m:
            kind, q, a, name = m.groups()
            _require(not summarized or kind == 'uncommitted-proposal')
            if model != int(q):
                _require(observed == len(rows) and int(q) == model + count + 1)
                model, count = int(q), 0
            count += 1
            _require(int(a) == count and observed == len(rows) - count + 1)
            if name.startswith('mcp__'):
                name = 'unknown'
            _require(name in TOOLS)
            status = 'proposed' if kind == 'proposed' else 'uncommitted'
            rows.append(dict(EMPTY, model=model, action=count, name=name, status=status))
            continue
        _require(observed < len(rows))
        row = rows[observed]
        m = MISSING.fullmatch(event)
        if m:
            _require(int(m[1]) == row['model'] + row['action'])
            row.update(status='uncommitted', request=int(m[1]))
            observed += 1
            continue
        m = OBSERVED.fullmatch(event)
        _require(m)
        kind, request, q, a, status, detail = m.groups()
        _require(int(q) == row['model'] and int(a) == row['action'] and int(request) == int(q)+int(a))
        row['request'] = int(request)
        if kind == 'observed':
            _require(not summarized and row['status'] == 'proposed')
            row['status'] = status
            _details(row, status, detail or '')
        else:
            row['status'] = 'uncommitted'
        observed += 1
    return rows


def actions(diagnostic, approvals, final_revision):
    """Return redacted rows in proposal order, or raise ValueError on inconsistent evidence.

    Only reviewed actions have version boundaries. In the study's serial CLI
    without background jobs, the next review observes the preceding effect,
    even inside a batch. The caller must independently attest final_revision.
    Missing or unpublished receipts cannot prove a successful operation.
    """
    _require(isinstance(diagnostic, str) and isinstance(approvals, list) and _hash(final_revision))
    rows = _activity(diagnostic)
    by_request = {row['model'] + row['action']: row for row in rows}
    previous = elapsed = 0
    for approval in approvals:
        _require(type(approval) is dict and set(approval) in (REVIEW, REVIEW | {'ms'})
                 and type(approval['allowed']) is bool
                 and all(type(approval[k]) is int for k in ('request', 'model', 'action'))
                 and _hash(approval['before']) and _hash(approval['signature']))
        if 'ms' in approval:
            _require(type(approval['ms']) is int and elapsed <= approval['ms'])
            elapsed = approval['ms']
        q, index = approval['request'], approval['check']
        _require(q > previous and q in by_request)
        row = by_request[q]
        _require(row['name'] in REVIEWED and all(row[k] == approval[k] for k in ('model','action','name'))
                 and (index is None or row['name'] == 'bash' and type(index) is int and index >= 0))
        if previous:
            by_request[previous]['after'] = approval['before']
        row.update({k: approval[k] for k in REVIEW}, after=final_revision)
        if row['status'] == 'proposed':
            row['status'] = 'uncommitted'
        previous = q
    for row in rows:
        if row['name'] not in REVIEWED:
            continue
        allowed = row['allowed']
        if allowed is False:
            _require(row['status'] in ('denied', 'uncommitted'))
        if allowed is None:
            _require(row['status'] != 'ok' and not row['applied'] and row['forked'] is None)
        if row['status'] == 'denied' or row['applied'] is False or row['forked'] is False or row['name'] == 'read_job':
            _require(row['before'] == row['after'])
    return rows
