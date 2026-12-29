"""Independent pre-registration screen. No model, client release or receipt modification."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import os

from . import cases, cases_assets
from .cases import _encode, _hash, _read, _read_bytes, _require, _unique


def _outcome(receipt, key, pins):
    fields = {'cleanup', 'pins', 'bundle_sha256'}
    _require(type(receipt) is dict and fields <= receipt.keys() and receipt['cleanup'] is True
             and receipt['bundle_sha256'] == key and _encode(receipt['pins']) == _encode(pins),
             'unresolved or mismatched candidate')
    if 'error' in receipt:
        _require(receipt.keys() == fields | {'error'} and receipt['error'] in ('import', 'build', 'tests'),
                 'unknown preflight failure')
        return receipt['error']
    _require(receipt.keys() == fields | {'controls'}, 'incomplete preflight')
    pair = receipt['controls']
    _require(type(pair) is dict and pair.keys() == {'nop', 'oracle'}, 'incomplete control pair')
    for counts in pair.values():
        _require(type(counts) is dict and counts.keys() == {'target_passed', 'preserved_passed'},
                 'incomplete test counts')
        for name in ('target', 'preserved'):
            passed = counts[name + '_passed']
            _require(type(passed) is int and 0 <= passed <= pins[name + '_total'], 'invalid test counts')
    if any(c['preserved_passed'] != pins['preserved_total'] for c in pair.values()):
        return 'old_tests'
    if pair['nop']['target_passed'] != 0 or pair['oracle']['target_passed'] != pins['target_total']:
        return 'target_tests'
    return 'eligible'


def choose(catalog, candidates, receipts):
    """Use the earliest eligible projects in each level. A missing receipt blocks its suffix."""
    required = Counter(cases.levels().values())
    selected = []
    events = Counter()
    waiting = set()
    seen = set()
    for key, row in candidates:
        _require(_hash(key) and key not in seen, 'invalid or repeated candidate')
        seen.add(key)
        level = row['level']
        pins = {k: row[k] for k in cases.ARTIFACTS + cases.COUNTS}
        if key not in receipts:
            if required[level]:
                waiting.add(level)
            continue
        status = _outcome(receipts[key], key, pins)
        events[status] += 1
        if level not in waiting and required[level] and status == 'eligible':
            selected.append(row)
            required[level] -= 1
    _require(set(receipts) <= seen, 'unexpected preflight')
    summary = dict(candidates=len(seen), receipts=len(receipts), events=dict(events),
                   missing=dict(required), selected=len(selected))
    if any(required.values()):
        return summary, None
    filtered = dict(catalog, pool=selected)
    cases.select(filtered)
    return summary, filtered


def screen(private_root, queue_pins):
    """Audit independently pinned queues in order. The caller verifies transport and teardown."""
    root = Path(private_root)
    candidates, receipts, catalog = [], {}, None
    _require(queue_pins, 'preflight queue pins required')
    for index, (queue_pin, catalog_pin) in enumerate(queue_pins):
        prefix = '' if index == 0 else f'reserve-{index}-'
        raw = _read_bytes(root / (prefix + 'preflight.json'), cases.POOL_LIMIT)
        _require(sha256(raw).hexdigest() == queue_pin, 'preflight order changed')
        queue = json.loads(raw.decode(), object_pairs_hook=_unique)
        metadata = _read_bytes(root / (prefix + 'candidate_catalog.json'), cases.POOL_LIMIT)
        _require(sha256(metadata).hexdigest() == catalog_pin, 'candidate metadata changed')
        data = json.loads(metadata.decode(), object_pairs_hook=_unique)
        scope = dict(seed=data['seed'], exclusions=data['exclusions'])
        _require(catalog is None or catalog == scope, 'changed selection seed or exclusions')
        catalog = scope
        for item, row in zip(queue, data['pool'], strict=True):
            key = item['item_key']
            _require(item['level'] == row['level'] and _hash(key), 'changed candidate')
            cases.fingerprints(row)
            _, _, _, pins = cases_assets.precheck(root, key)
            _require(_encode(pins) == _encode({k: row[k] for k in cases.ARTIFACTS + cases.COUNTS}),
                     'different candidate artifacts')
            candidates.append((key, row))
            path = root / 'prechecked' / (key + '.json')
            if os.path.lexists(path):
                receipts[key] = _read(path, cases.SEAL_LIMIT)
    summary, selected = choose(catalog, candidates, receipts)
    summary['receipts_sha256'] = cases._digest(receipts)
    if selected is not None:
        # A rejected candidate may still bridge two otherwise distinct projects.
        groups = {r['id']: group for r, group in cases._eligible([r for _, r in candidates],
                                                                catalog['exclusions'])}
        chosen = selected['pool']
        _require(len({groups[r['id']] for r in chosen if r['id'] in groups}) == len(chosen),
                 'selection conflicts with full exclusion inventory')
        keys = {row['id']: key for key, row in candidates}
        for row in chosen:
            _require(_judge_key(root, row) == keys[row['id']], 'wrong preflight locator')
            _client(root, row)
    return summary, selected


def _client(private_root, release):
    initial = release['input_sha256']
    raw = _read_bytes(Path(private_root) / 'client' / initial, cases_assets.PAYLOAD_LIMIT)
    cases_assets.unpack_client(raw, initial, release['deps_sha256'])
    return raw


def client_input(root, vault, private_root, position, trial=1):
    """Validate the next client body. No dependency on the judge directory or preflight pool."""
    release = cases.release(root, vault, position, trial)
    return release, _client(private_root, release)


def _judge_key(base, grant):
    key = _read(base / 'judge' / grant['input_sha256'], cases.SEAL_LIMIT)
    _require(_hash(key), 'bad judge locator')
    return key


def _judge(private_root, grant):
    base = Path(private_root)
    key = _judge_key(base, grant)
    raw = _read_bytes(base / 'bundles' / key, cases_assets.PAYLOAD_LIMIT)
    _, _, _, pins = cases_assets.unpack(raw, key)
    _require(_encode({k: grant[k] for k in pins}) == _encode(pins), 'wrong grading bundle')
    return grant, raw


def grader_input(root, vault, private_root, slot):
    """Return a single sealed calibration body only to the independent grader."""
    return _judge(private_root, cases.calibration(root, vault, slot))


def trial_grader_input(root, vault, private_root, position, trial=1):
    """Read one judge bundle after the client stops, before its result closes the position."""
    from .verify import next_position
    from .verify_plan import CAL_FIELDS
    manifest = next_position(root, position, trial)
    slot = position.split('/')[0]
    tasks = manifest['tasks']
    row = cases._open(vault, tasks, slot)['case']
    grant = dict(slot=slot, case_sha256=tasks[slot]['case_sha256'],
                 **{k: row[k] for k in cases.ARTIFACTS + cases.COUNTS})
    _require(_encode(manifest['calibrations'][slot]) == _encode({k: grant[k] for k in CAL_FIELDS}),
             'wrong calibration')
    return _judge(private_root, grant)
