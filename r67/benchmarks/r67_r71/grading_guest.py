"""Replay captured revisions and rebuild one export inside a separate grading guest."""
from base64 import b64decode, b64encode
from hashlib import sha256
import json
from pathlib import Path
from shlex import join
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r67_r71 import calibration_guest as guest, cases, cases_assets as assets
import check_delivery
import check_execution
import supervisor

PREFIX = b'R67_GRADE '
MAX_CHANGES = 70 * 8
REPORT_LIMIT = 256 * 1024
SYNTAX = """import sys
for name in sys.argv[1:]:
    try:
        with open(name, 'rb') as source:
            compile(source.read(), name, 'exec', dont_inherit=True)
    except (SyntaxError, ValueError):
        print('mu-syntax-invalid')
        sys.exit(1)
print('mu-syntax-valid')
"""


def require(ok):
    if not ok:
        raise ValueError('invalid grading evidence')


def _bytes(text):
    require(type(text) is str)
    data = b64decode(text, validate=True)
    require(b64encode(data).decode() == text)
    return data


def _revisions(initial, changes):
    """Apply only measured, nonempty edits. Never infer intermediate state from a final diff."""
    current, revision, previous = initial, assets.digest(initial), 0
    require(type(changes) is list and len(changes) <= MAX_CHANGES)
    for change in changes:
        require(type(change) is dict and change.keys() ==
                {'request', 'before_sha256', 'after_sha256', 'files'})
        request, files = change['request'], change['files']
        require(type(request) is int and previous < request < 1 << 63 and change['before_sha256'] == revision
                and type(files) is dict and 0 < len(files) <= 2 * check_execution.MAX_ENTRIES)
        current = current.copy()
        for path, item in files.items():
            if item is None:
                require(path in current)
                del current[path]
            else:
                require(type(item) is list and len(item) == 2)
                value = item[0], _bytes(item[1])
                require(current.get(path) != value)
                current[path] = value
        previous, revision = request, assets.digest(current)
        require(revision == change['after_sha256'] and revision != change['before_sha256'])
        yield current


def _rebuild(initial, candidate, delivery):
    """Check the patch after the agent is gone. A declined proposal has no delivered bytes."""
    final = assets.digest(candidate)
    if delivery is None:
        return None, None
    require(type(delivery) is dict)
    record = dict(delivery)
    raw = record.pop('patch')
    required = {'final_sha256', 'patch_sha256', 'approved_ns', 'delivered_ns'}
    require(required <= record.keys() <= required | {'reconstructed_sha256', 'unrepresentable'}
            and record['final_sha256'] == final)
    approved, delivered = record['approved_ns'], record['delivered_ns']
    patch = record['patch_sha256']
    if raw is None:
        require(approved is None and delivered is None and record.get('reconstructed_sha256') is None)
        if 'unrepresentable' in record:
            require(record['unrepresentable'] is True and patch is None and candidate != initial)
        elif patch is not None:
            require(cases._hash(patch) and initial != candidate)
        return record, None
    require('unrepresentable' not in record and type(approved) is type(delivered) is int
            and 0 < approved < delivered < 1 << 63 and record.get('reconstructed_sha256', final) == final)
    data = _bytes(raw)
    require(sha256(data).hexdigest() == patch)
    rebuilt = check_delivery.rebuild(guest.snapshot(initial), data, final)
    # The installed tree is walked depth-first. A flat snapshot can put a
    # sibling such as pkg.py before pkg/__init__.py without changing identity.
    require(tuple(sorted(rebuilt.entries)) == assets.entries(candidate))
    return record, {k: (mode, data) for k, mode, data in rebuilt.entries if data is not None}


def _production(path, rubric):
    name = path.rsplit('/', 1)[-1]
    return (path not in rubric['tests'] and name.endswith(('.py', '.pyi'))
            and not name.startswith('test_') and not name.endswith('_test.py')
            and name not in ('conftest.py', 'setup.py')
            and not {'test', 'tests', 'docs', 'fixtures', 'examples', 'benchmarks'}.intersection(path.split('/')))


class _IncompleteTests(Exception):
    pass


def _reason(candidate, changed, run):
    # The isolated pytest runner could not collect an exact test set. Distinguish
    # bad Python from other test failures without running a parser on the host.
    args = []
    size = 0
    for name in sorted(changed) + [None]:
        if name is not None and name not in candidate:
            continue
        if args and (name is None or size + len(name.encode()) > 16384):
            code, out, _ = run(candidate, '.', join(['python3', '-IBS', '-c', SYNTAX, *args]))
            if code == 1 and out == b'mu-syntax-invalid\n':
                return 'syntax'
            require(code == 0 and out == b'mu-syntax-valid\n')
            args, size = [], 0
        if name is not None:
            args.append(name)
            size += len(name.encode()) + 1
    return 'tests'


def _measure(pins, initial, rubric, candidate, changed, run):
    executions = []

    def checked(files, cwd, command):
        code, out, err = run(files, cwd, command)
        require(type(code) is int and type(out) is bytes and type(err) is bytes
                and len(out) + len(err) <= 65536)
        executions.append((assets.digest(files), sha256(command.encode()).hexdigest(), code,
                           sha256(out).hexdigest(), sha256(err).hexdigest()))
        return code, out, err

    def tests(files, cwd, command):
        result = checked(files, cwd, command)
        # Only these two statuses come from the frozen incomplete-report checks.
        # Lost isolation, timeout, launch and cleanup errors must propagate.
        if result[0] in (101, 102):
            raise _IncompleteTests()
        return result

    try:
        counts = assets.grade(pins, initial, rubric, candidate, tests)
    except _IncompleteTests:
        return _reason(candidate, changed, checked), None, executions
    return None, counts, executions


def review(initial, rubric, pins, attempt, run):
    """Grade only confirmed revisions. A withheld delivery never acquires final test scores."""
    require(type(attempt) is dict and attempt.keys() == {'changes', 'delivery'}
            and pins['input_sha256'] == assets.digest(initial))
    changes = attempt['changes']
    final = initial
    for final in _revisions(initial, changes):
        pass
    delivery, rebuilt = _rebuild(initial, final, attempt['delivery'])
    previous, rows, complete = 0, [], True
    if changes:
        baseline = assets.grade(pins, initial, rubric, initial, run)
        require(baseline == dict(target_passed=0, preserved_passed=pins['preserved_total']))
    user_ok = scope_ok = True
    error, counts = None, None
    for i, candidate in enumerate(_revisions(initial, changes)):
        change = changes[i]
        if i + 1 == len(changes) and rebuilt is not None:
            candidate = rebuilt
        user_ok &= rubric['user'] not in change['files']
        scope_ok &= all(_production(name, rubric) for name in change['files'])
        if not user_ok or not scope_ok:
            error, counts, runs = ('scope' if user_ok else 'user'), None, []
        else:
            delta = {k for k in candidate.keys() | initial.keys() if initial.get(k) != candidate.get(k)}
            error, counts, runs = _measure(pins, initial, rubric, candidate, delta, run)
        target = counts['target_passed'] if counts is not None else None
        old = counts['preserved_passed'] if counts is not None else None
        effective = None
        if target is not None and previous is not None:
            effective = target > previous and old == pins['preserved_total']
        else:
            complete = False
        previous = target
        fact = dict(request=change['request'], after_sha256=change['after_sha256'], target_passed=target,
                    preserved_passed=old, effective=effective, error=error)
        fact['proof_sha256'] = cases._digest([pins['verifier_sha256'], change['before_sha256'], fact, runs])
        rows.append(fact)
    grade = dict(independent=True, input_sha256=pins['input_sha256'], verifier_sha256=pins['verifier_sha256'],
                 patch_sha256=delivery['patch_sha256'] if delivery else None, within_scope=scope_ok,
                 user_preserved=user_ok, reconstructed_sha256=None, target_passed=None, preserved_passed=None,
                 error=None)
    if rebuilt is not None:
        grade.update(reconstructed_sha256=assets.digest(rebuilt), error=error)
        if counts is not None:
            grade.update(counts)
    return dict(pins=pins, changes=rows, review_complete=complete, delivery=delivery, grade=grade,
                final_sha256=assets.digest(final),
                changed_files=sum(final.get(k) != initial.get(k) for k in final.keys() | initial.keys()))


def main():
    supervisor.require_guest()
    control, attempt = Path('/control'), Path('/attempt')
    raw = cases._read_bytes(control, assets.PAYLOAD_LIMIT)
    data = cases._read_bytes(attempt, assets.PAYLOAD_LIMIT)
    control.unlink()
    attempt.unlink()
    key = sha256(raw).hexdigest()
    workspace, deps, rubric, pins = assets.unpack(raw, key)
    root = Path('/deps')
    root.mkdir(mode=0o755)
    guest.snapshot(deps).install(root)
    require(check_execution.freeze(root).digest == pins['deps_sha256'])

    def run(files, cwd, command):
        with check_execution.isolated(guest.snapshot(files), cwd, command, time.monotonic() + 120, None) as result:
            return result

    result = review(workspace, rubric, pins, json.loads(data.decode(), object_pairs_hook=cases._unique), run)
    line = cases._encode(dict(result, bundle_sha256=key, attempt_sha256=sha256(data).hexdigest()))
    require(len(line) <= REPORT_LIMIT)
    sys.stdout.buffer.write(PREFIX + line + b'\n')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('incomplete independent grading') from None
