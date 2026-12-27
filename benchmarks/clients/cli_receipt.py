"""Validate client-specific execution facts before collecting a candidate for grading."""
from goal.journal import v
import pi_job

_ALLOWED = {'read': {'read'}, 'edit': {'write'}, 'write': {'write'}, 'bash': {'execute', 'git'}}
_STEPS = {'read': {'access', 'readFile'}, 'edit': {'access', 'readFile', 'writeFile'},
          'write': {'mkdir', 'writeFile'}, 'bash': {'exec'}}
_LAST = {'read': 'readFile', 'write': 'writeFile', 'edit': 'writeFile', 'bash': 'exec'}


def _pi(record):
    name, mode = record['name'], record['mode']
    ops, error = record['operations'], record['error']
    v.require(type(name) is str and name in _ALLOWED and type(mode) is str and type(error) is bool
              and type(ops) is list and all(type(op) is str for op in ops)
              and sorted(set(ops)) == ops and set(ops) <= _STEPS[name], 'unknown Pi operation')
    if mode == 'deny':
        v.require(error and not ops, 'executed denied proposal')
    else:
        v.require(mode in _ALLOWED[name] and (error or _LAST[name] in ops)
                  and (name != 'edit' or 'writeFile' not in ops or 'readFile' in ops), 'unconfirmed Pi action')
    if 'exec' in ops:
        v.require(v.integer(record['status']) <= 255 and v.integer(record['bytes']) <= 131072,
                  'unconfirmed CLI command')
        v.fingerprint(record['output_sha256'])
    else:
        v.require(record['status'] is record['bytes'] is record['output_sha256'] is None, 'unmatched command')
    return mode == 'git' and 'exec' in ops


def check_pi(end):
    """Return whether a separately reviewed Git command ran. The desktop compares every vote."""
    v.require(type(end) is dict and set(end) == {'returncode', 'counts', 'blocked', 'unobserved', 'actions'}
              and type(end['counts']) is list and len(end['counts']) == 3
              and type(end['actions']) is list, 'unexpected Pi receipt')
    model, yes, no = map(v.integer, end['counts'])
    rc = v.integer(end['returncode'])
    v.require(1 <= model <= 70 and rc in (0, 1) and len(end['actions']) == yes+no <= model*8
              and type(end['blocked']) is bool and (not end['blocked'] or (rc == 1 and model == 70)),
              'incorrect Pi terminal state')
    previous = count = denied = 0
    git = False
    callbacks = set()
    after = None
    for fields in end['actions']:
        v.require(type(fields) is list and len(fields) == len(pi_job.FIELDS), 'invalid Pi action')
        record = dict(zip(pi_job.FIELDS, fields))
        turn = v.integer(record['turn'], 1)
        count = count+1 if turn == previous else 1
        v.require(previous <= turn <= model and count <= 8, 'wrong Pi turn')
        previous = turn
        key = record['callback_sha256']
        v.fingerprint(key)
        v.require(key not in callbacks, 'repeated Pi callback')
        callbacks.add(key)
        v.fingerprint(record['observed_sha256'])
        git |= _pi(record)
        denied += record['mode'] == 'deny'
        before, current = record['before_sha256'], record['after_sha256']
        if record['mode'] in ('write', 'execute', 'git'):
            v.fingerprint(before)
            v.fingerprint(current)
            v.require(after is None or before == after, 'unexplained project change')
            after = current
        else:
            v.require(before is current is None, 'unexpected Pi revision')
    pending = count if previous == model else 0
    v.require(denied == no and pending == v.integer(end['unobserved']) and (rc or not pending),
              'unmatched Pi feedback')
    return git
