"""Read one pinned Python case as bytes. Only a guest callback can run a check."""
from base64 import b64decode, b64encode
from hashlib import sha256
import json
from pathlib import Path
import re
from shlex import quote
import sys
import zlib

from .cases import ARTIFACTS, COUNTS, _digest, _encode, _hash, _read_bytes, _require, _unique

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app' / 'runtime'))
from check_execution import MAX_BYTES, MAX_ENTRIES, snapshot_digest


# Private input, public dependencies and the overlaid grader must each fit
# the production lease. Base64 expands binary data by about one third.
PAYLOAD_LIMIT = 3 * MAX_BYTES


def entries(files):
    """Check every component before a trusted owner installs the complete tree."""
    _require(type(files) is dict and 0 < len(files) <= MAX_ENTRIES, 'invalid file count')
    dirs, entries, size = set(), [], 0
    for key, value in files.items():
        _require(type(key) is str and len(key.encode()) <= 4096 and '\\' not in key
                 and all(ord(c) >= 32 for c in key), 'invalid snapshot path')
        parts = key.split('/')
        _require(len(parts) <= 49 and not {'', '.', '..', '.git'}.intersection(x.casefold() for x in parts),
                 'invalid snapshot path')
        for i in range(1, len(parts)):
            dirs.add('/'.join(parts[:i]))
        _require(len(dirs) + len(files) <= MAX_ENTRIES, 'snapshot entry limit')
        _require(type(value) is tuple and len(value) == 2 and type(value[0]) is int
                 and value[0] in (0o644, 0o755) and type(value[1]) is bytes, 'invalid snapshot file')
        entries.append((key, *value))
        size += len(value[1])
        _require(size <= MAX_BYTES, 'snapshot byte limit')
    entries.extend((d, 0o755, None) for d in dirs)
    _require(len(entries) == len({k.casefold() for k, _, _ in entries}), 'ambiguous snapshot')
    return tuple(sorted(entries))


def digest(files):
    """Bind regular files and implicit parents using the production snapshot format."""
    return snapshot_digest(entries(files))


def _files(files):
    digest(files)
    return {name: [mode, b64encode(data).decode('ascii')] for name, (mode, data) in files.items()}


def _decode(items):
    _require(type(items) is dict and len(items) <= MAX_ENTRIES, 'invalid bundle')
    decoded = {}
    for name, item in items.items():
        _require(type(item) is list and len(item) == 2 and type(item[1]) is str, 'invalid item')
        decoded[name] = item[0], b64decode(item[1], validate=True)
    digest(decoded)
    return decoded


def _compress(data):
    raw = _encode(data)
    _require(len(raw) <= PAYLOAD_LIMIT, 'bundle too large')
    return zlib.compress(raw)


def _expand(raw):
    _require(type(raw) is bytes and len(raw) <= PAYLOAD_LIMIT, 'invalid compressed bundle')
    decoder = zlib.decompressobj()
    try:
        data = decoder.decompress(raw, PAYLOAD_LIMIT + 1)
    except zlib.error as error:
        raise ValueError('invalid compression') from error
    _require(len(data) <= PAYLOAD_LIMIT and decoder.eof and not decoder.unused_data,
             'ambiguous or incomplete compressed bundle')
    return json.loads(data.decode(), object_pairs_hook=_unique)


def pack_client(workspace, dependencies):
    """Create the separate, rubric-free client payload during independent preparation."""
    return _compress(dict(workspace=_files(workspace), dependencies=_files(dependencies)))


def unpack_client(raw, input_sha256, deps_sha256):
    """Check both pins from the approved release before installing any client files."""
    data = _expand(raw)
    _require(type(data) is dict and data.keys() == {'workspace', 'dependencies'}, 'not a client bundle')
    workspace, deps = _decode(data['workspace']), _decode(data['dependencies'])
    _require(digest(workspace) == input_sha256 and digest(deps) == deps_sha256, 'client snapshot drift')
    return workspace, deps


def pack(workspace, dependencies, rubric):
    """Encode one control for the trusted guest. Never give this payload to a client."""
    _pins(workspace, rubric)
    _require(digest(dependencies) == rubric['deps_sha256'], 'wrong toolchain')
    data = dict(workspace=_files(workspace), dependencies=_files(dependencies),
                rubric=dict(rubric, tests=_files(rubric['tests']), reference=_files(rubric['reference'])))
    return _compress(data)


def _unpack(data):
    _require(type(data) is dict and data.keys() == {'workspace', 'dependencies', 'rubric'},
             'bad bundle fields')
    workspace, deps = _decode(data['workspace']), _decode(data['dependencies'])
    rubric = data['rubric']
    _require(type(rubric) is dict and {'tests', 'reference', 'deps_sha256'} <= rubric.keys(), 'bad rubric')
    rubric = dict(rubric, tests=_decode(rubric['tests']), reference=_decode(rubric['reference']))
    _require(digest(deps) == rubric['deps_sha256'], 'wrong toolchain')
    return workspace, deps, rubric, _pins(workspace, rubric)


def unpack(raw, item_key):
    """Decode an authenticated, independently pinned transport body without executing it."""
    _require(type(raw) is bytes and len(raw) <= PAYLOAD_LIMIT and sha256(raw).hexdigest() == item_key,
             'control transfer mismatch')
    return _unpack(_expand(raw))


def precheck(private_root, item_key):
    """Only the independent curator can access an unassigned calibration bundle."""
    _require(_hash(item_key), 'invalid bundle id')
    return unpack(_read_bytes(Path(private_root) / 'bundles' / item_key, PAYLOAD_LIMIT), item_key)


def _pins(workspace, rubric):
    _require(set(rubric) == {'tests', 'reference', 'user', 'target', 'preserved', 'deps_sha256'}
             and _hash(rubric['deps_sha256']), 'missing rubric inputs')
    tests, changes, user = rubric['tests'], rubric['reference'], rubric['user']
    initial = digest(workspace)
    _require(type(user) is str and user in workspace and not tests.keys() & changes.keys()
             and user not in tests and user not in changes, 'overlapping inputs')
    _require(all(workspace.get(k) != v for k, v in changes.items()), 'empty reference change')
    digest(workspace | tests | changes)
    baseline = digest({k: v for k, v in workspace.items() if k != user})
    for group in ('target', 'preserved'):
        names = rubric[group]
        _require(type(names) is list and names and len(_encode(names)) <= 32768, 'test list bounds')
        for name in names:
            _require(type(name) is str and name.partition('::')[0] in tests
                     and re.fullmatch(r'[A-Za-z0-9_./-]+\.py(?:::\w+){1,2}(?:\[[^\r\n\0]*\])?', name),
                     'invalid or unprotected node')
    nodes = rubric['target'] + rubric['preserved']
    _require(len(set(nodes)) == len(nodes), 'duplicate test')
    result = dict(input_sha256=initial, baseline_sha256=baseline, deps_sha256=rubric['deps_sha256'],
                  user_sha256=digest({user: workspace[user]}), reference_sha256=digest(changes))
    for group in ('target', 'preserved'):
        result[group + '_sha256'] = _digest(rubric[group])
        result[group + '_total'] = len(rubric[group])
    # The grader and its private overlay are frozen with the test node identities.
    result['verifier_sha256'] = _digest([sha256(Path(__file__).read_bytes()).hexdigest(),
                                         digest(tests), result])
    return result


# This text is inert until submitted through the guest runner. Ignore project
# pytest configuration, check actual collected IDs and reject partial outcomes.
CHECK = """import os, sys, json
sys.path.insert(0, '/deps')
os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
import pytest
sys.path.extend(['/workspace/src', '/workspace', '/workspace/lib'])
nodes = json.loads(sys.argv[1])
class Outcomes:
    def __init__(self):
        self.collected = []
        self.calls = []
        self.incomplete = False
    def pytest_collection_finish(self, session):
        self.collected = [item.nodeid for item in session.items]
    def pytest_runtest_logreport(self, report):
        if report.when == 'call' and not hasattr(report, 'wasxfail') and not report.skipped:
            self.calls.append((report.nodeid, report.passed))
        elif report.when == 'call' or not report.passed:
            self.incomplete = True
receipt = Outcomes()
rc = pytest.main(['-q', '--tb=no', '--disable-warnings', '--no-header', '-p', 'no:cacheprovider',
                  '-c', '/dev/null', '--rootdir=/workspace', '--', *nodes], plugins=[receipt])
if (receipt.incomplete or sorted(receipt.collected) != sorted(nodes)
        or sorted(name for name, passed in receipt.calls) != sorted(nodes)):
    sys.exit(101)
count = sum(passed for name, passed in receipt.calls)
if rc != int(count < len(nodes)):
    sys.exit(102)
print('mu-grade-v1', count, len(nodes))
sys.exit(rc)
"""


def _run(files, names, run):
    code, out, err = run(files, '.', 'python3 -IBS -c ' + quote(CHECK) + ' ' + quote(_encode(names).decode()))
    _require(type(code) is int and code in (0, 1) and type(out) is bytes and type(err) is bytes
             and len(out) + len(err) <= 65536, 'unconfirmed test process')
    records = [s for s in out.splitlines() if s.startswith(b'mu-grade-v1')]
    match = re.fullmatch(rb'mu-grade-v1 ([0-9]{1,6}) ([0-9]{1,6})', records[0]) if len(records) == 1 else None
    _require(match and int(match[2]) == len(names) and out.endswith(records[0] + b'\n'),
             'missing or ambiguous test report')
    passed = int(match[1])
    _require(passed <= len(names) and code == int(passed != len(names)), 'wrong test result')
    return passed


def grade(grant, workspace, rubric, candidate, run):
    """Check a separately reconstructed tree. Never install a reference fix here."""
    pins = _pins(workspace, rubric)
    _require(_encode({k: grant.get(k) for k in ARTIFACTS + COUNTS}) == _encode(pins),
             'unbound judge input')
    protected = {rubric['user'], *rubric['tests']}
    _require(all(candidate.get(k) == workspace.get(k) for k in protected), 'protected files changed')
    _require(all(candidate.get(k) == workspace.get(k)
                 for k in candidate.keys() | workspace.keys()
                 if k.split('/')[-1] == 'conftest.py'), 'test hooks changed')
    frozen = candidate | rubric['tests']
    digest(frozen)
    return {group + '_passed': _run(frozen.copy(), rubric[group], run)
            for group in ('target', 'preserved')}


def calibrate(grant, workspace, rubric, run):
    """Run both controls in fresh leases. Return measured counts even on a negative result."""
    return {name: grade(grant, workspace, rubric, candidate, run)
            for name, candidate in [('nop', workspace), ('oracle', workspace | rubric['reference'])]}
