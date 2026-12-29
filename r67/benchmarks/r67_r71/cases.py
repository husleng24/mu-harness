"""R69–R71 private case selection and one-position release. No network or execution."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import unicodedata


ROUND = 'mu-r67-r71-v1'
MIX = {'D': (5, 5, 5, 5), 'V': (2, 2, 2, 2), 'T': (5, 1, 1, 1)}
CLIENTS = {'D': ['B'], 'V': ['B', 'C'], 'T': ['F', 'Pi', 'Codex']}
ARTIFACTS = ('baseline_sha256', 'user_sha256', 'input_sha256', 'deps_sha256', 'target_sha256',
             'preserved_sha256', 'verifier_sha256', 'reference_sha256')
COUNTS = ('target_total', 'preserved_total')
PRIVATE_HASHES = ('source_sha256', 'family_sha256', 'level_evidence_sha256')
KEYS = ('id', 'repository', 'source', 'family', 'prompt', 'reference', 'input')
POOL_LIMIT = 32 * 1024 * 1024
SEAL_LIMIT = 256 * 1024


def levels():
    result = {}
    for group, mix in MIX.items():
        labels = [f'L{i}' for i, count in enumerate(mix, 1) for _ in range(count)]
        result.update({f'{group}{i:02d}': level for i, level in enumerate(labels, 1)})
    return result


def order():
    positions = []
    for slot in levels():
        clients = CLIENTS[slot[0]]
        offset = (int(slot[1:]) - 1) % len(clients)
        positions.extend(slot + '/' + c for c in clients[offset:] + clients[:offset])
    return positions


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode()


def _digest(value):
    return sha256(_encode(value)).hexdigest()


def validate(tasks):
    """Check the public assignment. The independent curator audits its private data."""
    expected = levels()
    _require(type(tasks) is dict and tasks.keys() == expected.keys(), 'missing or extra case')
    seen = set()
    for slot, level in expected.items():
        task = tasks[slot]
        _require(type(task) is dict and task.keys() == {'case_sha256', 'level'}
                 and task['level'] == level and _hash(task['case_sha256']), 'invalid case pin')
        seen.add(task['case_sha256'])
    _require(len(seen) == len(tasks), 'reused case pin')


def _check(row):
    fields = {'id', 'repository', 'level', 'production_files', 'prompt', 'scope',
              *ARTIFACTS, *COUNTS, *PRIVATE_HASHES}
    _require(type(row) is dict and row.keys() == fields, 'wrong case fields')
    _require(all(_hash(row[k]) for k in ARTIFACTS + PRIVATE_HASHES), 'invalid evidence digest')
    _require(all(type(row[k]) is int and row[k] > 0 for k in (*COUNTS, 'production_files')),
             'positive counts required')
    _require(all(isinstance(row[k], str) and row[k].strip() and '\0' not in row[k]
                 for k in ('id', 'repository', 'prompt', 'scope')), 'invalid case text')
    repo = row['repository']
    _require(re.fullmatch(r'[a-z0-9][a-z0-9._-]*(/[a-z0-9_][a-z0-9._-]*){2,}', repo)
             and not repo.endswith('.git'), 'use canonical lower-case repository')
    _require(re.fullmatch(r'[a-z0-9][a-z0-9:._/-]*', row['id']), 'use stable lower-case id')
    level = row['level']
    _require(level in ('L1', 'L2', 'L3', 'L4')
             and (level != 'L1' or row['production_files'] == 1)
             and (level != 'L3' or row['production_files'] >= 2), 'invalid level')


def fingerprints(row):
    """Match private exclusions without opening historical case material."""
    _check(row)
    text = unicodedata.normalize('NFKC', row['prompt']).casefold()
    text = ''.join(c for c in text if c.isalnum())
    _require(text, 'empty normalized prompt')
    return dict(id=_digest(['id', row['id']]), repository=_digest(['repository', row['repository']]),
                source=row['source_sha256'], family=row['family_sha256'], prompt=_digest(['prompt', text]),
                reference=row['reference_sha256'], input=row['input_sha256'])


def _eligible(pool, exclusions):
    # A fork can share the defect with a second project and a near-duplicate
    # with a third. Keep connected candidates together, including exclusions.
    parent = {}

    def find(key):
        parent.setdefault(key, key)
        while key != parent[key]:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def connect(keys):
        head = find(('repository', keys['repository']))
        for key in keys:
            parent[find((key, keys[key]))] = head
        return head

    blocked = []
    _require(type(exclusions) is dict and exclusions.keys() == {'history', 'debug', 'control'},
             'missing exclusion inventory')
    for entries in exclusions.values():
        _require(type(entries) is list and entries, 'empty exclusion inventory')
        for keys in entries:
            # Prior closed trials publish only repository commitments. A known
            # project is excluded in full, without opening its private cases.
            _require(type(keys) is dict and 'repository' in keys and keys.keys() <= set(KEYS)
                     and all(_hash(x) for x in keys.values()), 'incomplete exclusion fingerprints')
            blocked.append(connect(keys))
    indexed = [(row, connect(fingerprints(row))) for row in pool]
    _require(len({row['id'] for row in pool}) == len(pool), 'duplicate case id')
    excluded = {find(i) for i in blocked}
    return [(row, find(i)) for row, i in indexed if find(i) not in excluded]


def select(catalog):
    """Return the private mapping and a digest of all inputs, independent of row order."""
    _require(type(catalog) is dict and catalog.keys() == {'seed', 'pool', 'exclusions'}
             and _hash(catalog['seed']) and type(catalog['pool']) is list, 'invalid private catalog')
    seed = catalog['seed']
    pool, exclusions = catalog['pool'], catalog['exclusions']
    candidates = sorted(_eligible(pool, exclusions),
                        key=lambda pair: (_digest([ROUND, seed, pair[0]['id']]), pair[0]['id']))
    choices = {}
    for slot, level in levels().items():
        choices[slot] = [(row, group) for row, group in candidates if row['level'] == level
                         and (slot[0] != 'T' or level not in ('L3', 'L4') or row['production_files'] >= 2)]

    # An earlier slot may have consumed the only group eligible later.
    owners, assignments = {}, {}

    def place(slot, seen):
        for row, group in choices[slot]:
            if group in seen:
                continue
            seen.add(group)
            if group not in owners or place(owners[group], seen):
                owners[group], assignments[slot] = slot, row
                return True
        return False

    gaps = [slot for slot in choices if not place(slot, set())]
    _require(not gaps, 'insufficient independent cases at ' + ','.join(gaps))
    digest = _digest([ROUND, seed, sorted(map(_digest, pool)),
                      {group: sorted(map(_digest, items)) for group, items in exclusions.items()}])
    return assignments, digest


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), 'duplicate JSON key')
    return result


def _read_bytes(path, limit, *, private=True):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        st = os.fstat(fd)
        _require(stat.S_ISREG(st.st_mode), 'regular input required')
        if private:
            _require(st.st_uid == os.geteuid() and st.st_nlink == 1 and not st.st_mode & 0o077,
                     'private input required')
        raw = f.read(limit + 1)
    _require(len(raw) <= limit, 'input exceeds limit')
    return raw


def _read(path, limit, *, private=True):
    return json.loads(_read_bytes(path, limit, private=private).decode(), object_pairs_hook=_unique)


def _pin(slot, record):
    return dict(level=record['case']['level'], case_sha256=_digest([ROUND, slot, record]))


def prepare(catalog, vault):
    """Create a private vault once. Only publish the returned commitments after audit."""
    assignments, digest = select(_read(catalog, POOL_LIMIT))
    vault.mkdir(mode=0o700)
    tasks = {}
    for slot, row in assignments.items():
        record = dict(case=row, pool_sha256=digest, blind=secrets.token_hex(32))
        raw = _encode(record)
        _require(len(raw) <= SEAL_LIMIT, 'case exceeds seal limit')
        fd = os.open(vault / (slot + '.json'), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400)
        with os.fdopen(fd, 'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(fd)
        tasks[slot] = _pin(slot, record)
    validate(tasks)
    return tasks


def _open(vault, tasks, slot):
    validate(tasks)
    _require(slot in tasks, 'unknown slot')
    st = vault.lstat()
    _require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid()
             and not st.st_mode & 0o077, 'private vault required')
    record = _read(vault / (slot + '.json'), SEAL_LIMIT)
    _require(type(record) is dict and record.keys() == {'case', 'pool_sha256', 'blind'}
             and _hash(record['pool_sha256']) and _hash(record['blind']), 'invalid seal')
    _check(record['case'])
    _require(_pin(slot, record) == tasks[slot], 'frozen case mismatch')
    return record


def audit(catalog, vault, tasks):
    """For the independent curator only. Recompute every private selection."""
    assignments, digest = select(_read(catalog, POOL_LIMIT))
    for slot, row in assignments.items():
        record = _open(vault, tasks, slot)
        _require(record['case'] == row and record['pool_sha256'] == digest, 'selection drift')


def calibration(root, vault, slot):
    """Return only a gated grader's content addresses, never a client payload."""
    from .verify import next_calibration
    manifest = next_calibration(root, slot)
    tasks = manifest['tasks']
    row = _open(vault, tasks, slot)['case']
    return dict(slot=slot, case_sha256=tasks[slot]['case_sha256'],
                **{k: row[k] for k in ARTIFACTS + COUNTS})


def release(root, vault, position, trial=1):
    """Read one reviewed client input. The caller still needs a live dispatch reservation."""
    from .verify import next_position
    manifest = next_position(root, position, trial)
    slot = position.split('/')[0]
    tasks = manifest['tasks']
    row = _open(vault, tasks, slot)['case']
    pin = tasks[slot]['case_sha256']
    expected = dict(case_sha256=pin, **{k: row[k] for k in ('input_sha256', 'verifier_sha256', *COUNTS)})
    _require(_encode(manifest['calibrations'][slot]) == _encode(expected), 'wrong calibration')
    return dict(slot=slot, case_sha256=pin, input_sha256=row['input_sha256'],
                deps_sha256=row['deps_sha256'], prompt=row['prompt'], scope=row['scope'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path)
    parser.add_argument('vault', type=Path)
    parser.add_argument('--audit', type=Path, metavar='MANIFEST')
    args = parser.parse_args()
    try:
        if args.audit:
            public = _read(args.audit, POOL_LIMIT, private=False)
            _require(public['order'] == order(), 'wrong position order')
            audit(args.catalog, args.vault, public['tasks'])
            print(f'Verified {len(levels())} private commitments.')
        else:
            print(_encode(dict(tasks=prepare(args.catalog, args.vault), order=order())).decode())
    except (KeyError, TypeError, ValueError, OSError, RecursionError) as exc:
        # File names, parser errors and traceback locals can identify holdouts.
        detail = str(exc) if type(exc) is ValueError else 'private input or storage error'
        parser.error(detail)


if __name__ == '__main__':
    main()
