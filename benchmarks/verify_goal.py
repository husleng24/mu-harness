import hashlib
import json
from live import deep_swe

A = '0735d53e7afc9754ead90e02f3c68e640028962c'
D = deep_swe.runner.DEEP_SWE


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, 'invalid nonnegative count')
    return value


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def parse(data):
    def unique(pairs):
        obj = dict(pairs)
        require(len(pairs) == len(obj), 'duplicate JSON key')
        return obj
    value = json.loads(data, object_pairs_hook=unique)
    require(type(value) is dict, 'expected JSON object')
    canonical(value)  # Reject non-finite numbers, even inside metadata.
    return value


def rewards(task, scores):
    for prefix in ('p2p', 'f2p'):
        total = task[prefix+'_total']
        require(integer(scores[prefix+'_total']) == total and integer(scores[prefix+'_passed']) <= total,
                'wrong verifier counts')
    require(integer(scores['reward']) <= 1, 'invalid reward')
    return scores['reward'] == 1 and all(scores[k+'_passed'] == task[k+'_total'] for k in ('f2p', 'p2p'))
