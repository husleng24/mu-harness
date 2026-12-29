"""One control pair inside the trusted, disposable guest. Never start a model."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r67_r71 import cases_assets as assets
import check_execution as execution
import supervisor

PREFIX = b'R67_CONTROL '
ERRORS = ('import', 'build', 'tests')


def snapshot(files):
    entries = assets.entries(files)
    return execution.Snapshot((), execution.snapshot_digest(entries), (), entries)


def _category(output):
    if any(s in output for s in (b'ModuleNotFoundError', b'ImportError', b'No module named')):
        return 'import'
    if any(s in output for s in (b'CompilationError', b'CompileError', b'Failed building wheel')):
        return 'build'
    return 'tests'


def controls(raw, deps_root):
    """Consume an authenticated bundle. Only a returned process may be a test failure."""
    supervisor.require_guest()
    key = sha256(raw).hexdigest()
    workspace, deps, rubric, pins = assets.unpack(raw, key)
    deps_root.mkdir(mode=0o755)
    snapshot(deps).install(deps_root)
    if execution.freeze(deps_root).digest != pins['deps_sha256']:
        raise ValueError('wrong guest dependencies')
    result = dict(bundle_sha256=key, pins=pins)
    failure = None

    def run(files, cwd, command):
        nonlocal failure
        failure = None
        with execution.isolated(snapshot(files), cwd, command, time.monotonic()+120, None) as outcome:
            code, out, err = outcome
        # A bad control may be discarded after verified lease teardown.
        # An isolation or teardown error must stop the entire job.
        failure = _category(out + err)
        return code, out, err

    try:
        result['controls'] = assets.calibrate(pins, workspace, rubric, run)
    except ValueError:
        if failure is None:
            raise
        result['error'] = failure
    return result


def main():
    supervisor.require_guest()
    path = Path('/control')
    if not 0 < path.stat().st_size <= assets.PAYLOAD_LIMIT:
        raise ValueError('wrong guest bundle size')
    raw = path.read_bytes()
    path.unlink()
    receipt = controls(raw, Path('/deps'))
    sys.stdout.buffer.write(PREFIX + json.dumps(receipt, sort_keys=True, separators=(',', ':')).encode() + b'\n')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('incomplete guest calibration') from None
