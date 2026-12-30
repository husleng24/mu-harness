"""Trusted, single-use production μ launch. Keep all private review data off the guest console."""
from base64 import b64decode, b64encode
from contextlib import closing, contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'app/runtime'), str(ROOT/'benchmarks')]
import check_delivery
from check_execution import freeze
import check_launch
import supervisor
from r67_r71 import cases, cases_assets, guest_controls, model_wire, trial_console
from r67_r71.calibration_guest import snapshot
from r68 import trace


def require(ok):
    if not ok:
        raise ValueError('unconfirmed trial')


def _digest(data):
    return sha256(data).hexdigest()


def _b64(data):
    return b64encode(data).decode('ascii')


def unpack(raw):
    """Only a rubric-free client payload may enter this guest."""
    require(type(raw) is bytes and 0 < len(raw) <= cases_assets.PAYLOAD_LIMIT)
    job = json.loads(raw.decode(), object_pairs_hook=cases._unique)
    require(type(job) is dict and set(job) == {
        'case_sha256', 'input_sha256', 'deps_sha256', 'task', 'payload', 'requests', 'max_tokens'})
    require(cases._encode(job) == raw and cases._hash(job['case_sha256'])
            and type(job['task']) is str and 0 < len(job['task'].encode()) <= 16384 and '\0' not in job['task']
            and type(job['requests']) is int and 1 <= job['requests'] <= 70
            and type(job['max_tokens']) is int and 1 <= job['max_tokens'] <= 65536)
    body = b64decode(job.pop('payload'), validate=True)
    work, deps = cases_assets.unpack_client(body, job['input_sha256'], job['deps_sha256'])
    return job, work, deps


@contextmanager
def _task(job, files, dependencies):
    supervisor.require_guest()
    dep_root = Path('/deps')
    dep_root.mkdir(mode=0o755)
    try:
        snapshot(dependencies).install(dep_root)
        require(freeze(dep_root).digest == job['deps_sha256'])
        with tempfile.TemporaryDirectory(dir='/tmp') as folder:
            base = Path(folder).resolve(strict=True)
            # mu_workspace_root opens each ancestor O_RDONLY | O_DIRECTORY.
            # Allow only this client's group to read the parent names.
            os.chown(base, 0, supervisor.CLIENT)
            base.chmod(0o750)
            work, store = base/'work', base/'store'
            for folder in (work, store):
                folder.mkdir(mode=0o700)
                os.chown(folder, supervisor.CLIENT, supervisor.CLIENT)
            tree = snapshot(files)
            tree.install(work)
            for name, _, _ in tree.entries:
                os.chown(work/name, supervisor.CLIENT, supervisor.CLIENT)
            initial = freeze(work)
            require(initial.digest == job['input_sha256'])
            yield work, store, initial
    finally:
        shutil.rmtree(dep_root)


def _admission(job, initial):
    def file(path):
        with path.open('rb') as stream:
            return file_digest(stream, 'sha256').hexdigest()

    # This per-boot binding distinguishes equal input on separate attempts.
    # The runner independently measures the image, binaries and source set.
    manifest = file(Path('/manifest.json'))
    workspace = cases._digest([os.urandom(32).hex(), initial.identity, initial.stamps, initial.digest])
    config = dict(entry='mu run', model='deepseek-flash', effort='high', requests=job['requests'],
                  max_tokens=job['max_tokens'], timeout_ms=120000, store=True, check_fd=True, collector=True)
    return dict(case_sha256=job['case_sha256'], input_sha256=initial.digest, deps_sha256=job['deps_sha256'],
                prompt_sha256=_digest(job['task'].encode()), config=config,
                binary_sha256=file(guest_controls.BUILD/'mu-study'), product_sha256=file(guest_controls.BUILD/'mu'),
                manifest_sha256=manifest, workspace_sha256=workspace,
                channel_sha256=cases._digest([workspace, manifest, config, file(Path(check_launch.__file__))]))


def _files(snap):
    return {name: (mode, data) for name, mode, data in snap.entries if data is not None}


def _delta(before, after):
    require(before.identity == after.identity)
    old, new = _files(before), _files(after)
    return {path: [new[path][0], _b64(new[path][1])] if path in new else None
            for path in sorted(old.keys() | new.keys()) if old.get(path) != new.get(path)}


class _Changes:
    """Read only confirmed revision boundaries. No approval, retries, commands or reformatting."""

    def __init__(self, work, initial):
        self.work, self.current, self.events = work, initial, []
        self.rows, self.size = [], 0

    def observe(self, event):
        self.events.append(event)
        if event['kind'] != 'result' or event['after_sha256'] == self.current.digest:
            return
        after = freeze(self.work)
        require(event['after_sha256'] == after.digest)
        row = dict(request=event['request'], before_sha256=self.current.digest,
                   after_sha256=after.digest, files=_delta(self.current, after))
        self.size += len(cases._encode(row))
        require(row['files'] and self.size <= trial_console.RECEIPT)
        self.rows.append(row)
        self.current = after


def _observations(db, captured):
    """The independent reviewer can check read relevance and test results after the Run."""
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)) as conn:
        rows = conn.execute("""
            SELECT o.request,p.name,p.body,o.body FROM records o JOIN records p
              ON p.run=o.run AND p.stream=o.stream AND p.request=o.model AND p.action=o.action
            WHERE o.run=1 AND o.stream=0 AND p.kind='proposal' AND p.published=1
              AND o.kind='observation' AND o.published=1 ORDER BY o.idx""")
        expected = (c for t in captured['turns'] for c in t['calls'] if c['observation'] is not None)
        result, size = [], 0
        for (request, tool, arguments, output), call in zip(rows, expected, strict=True):
            require(request == call['request'] and _digest(output.encode()) == call['output_sha256']
                    and trace.v.object_digest(dict(name=tool, arguments=arguments)) == call['proposal_sha256'])
            row = dict(request=request, tool=tool, arguments=arguments, output=output)
            size += len(cases._encode(row))
            require(size <= trial_console.RECEIPT)
            result.append(row)
    return result


def _delivery(work, initial, final, start, session):
    require(freeze(work) == final)
    result = dict(final_sha256=final.digest, patch_sha256=None, approved_ns=None, delivered_ns=None,
                  patch=None, reconstructed_sha256=None)
    if initial.digest == final.digest:
        return result

    def approve(before, after, diff):
        require(before == initial.digest and after == final.digest and result['patch_sha256'] is None)
        result['patch_sha256'] = _digest(diff)
        decision = session.export(diff)
        require(type(decision) is bool)
        if decision:
            result['approved_ns'] = time.monotonic_ns()-start
        return decision

    dest = work.parent/'delivery.patch'
    try:
        decision = check_delivery.export(initial, work, dest, approve)
    except ValueError:
        # An unrepresentable change is an undelivered trial. An interrupted
        # decision or uncertain publication must still stop the whole job.
        if result['patch_sha256'] is not None or os.path.lexists(dest) or freeze(work) != final:
            raise
        result['unrepresentable'] = True
        return result
    if decision is None:
        require(result['approved_ns'] is None and not os.path.lexists(dest))
        return result
    result['delivered_ns'] = time.monotonic_ns()-start
    frozen, patch = decision
    require(frozen == final and dest.read_bytes() == patch and _digest(patch) == result['patch_sha256']
            and result['approved_ns'] is not None)
    rebuilt = check_delivery.rebuild(initial, patch, final.digest)
    require(rebuilt.entries == final.entries)
    result.update(patch=_b64(patch), reconstructed_sha256=rebuilt.digest)
    return result


def run(job, work, store, initial, session, deadline):
    supervisor.require_guest()
    admission = _admission(job, initial)
    require(session.admit(cases._encode(admission)) is True)
    config = admission['config']
    recorder = _Changes(work, initial)

    def transport(fd):
        env = dict(MU_DEEPSEEK_API_KEY='mu-r67-synthetic', MU_R67_MODEL_FD=str(fd))
        return env, lambda sock: model_wire.step(sock, session.exchange, recorder.events, deadline=deadline)

    rc, _, _ = check_launch.launch(guest_controls.BUILD/'mu-study', work, store, job['task'], session.authorize,
                                   model=config['model'], requests=config['requests'], max_tokens=config['max_tokens'],
                                   deadline=deadline, timeout_ms=config['timeout_ms'], model_channel=transport,
                                   observe=recorder.observe)
    db = store/'memory.sqlite3'
    captured = trace.capture(db, 1, task_sha256=job['case_sha256'], initial_sha256=initial.digest,
                             events=recorder.events, review={})
    report = trace.analyze(captured)
    require(captured['prompt_sha256'] == admission['prompt_sha256']
            and report['final_sha256'] == recorder.current.digest
            and len(recorder.rows) <= report['actions'])
    observations = _observations(db, captured)
    delivery = _delivery(work, initial, recorder.current, recorder.events[0]['ns'], session)
    receipt = cases._encode(dict(launch=admission, exit=rc, trace=captured, observations=observations,
                                 changes=recorder.rows, delivery=delivery))
    require(len(receipt) <= trial_console.RECEIPT)
    return receipt


def _installed():
    """Require the two read-only files from the trusted initrd before opening a task."""
    root = guest_controls.BUILD
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require({p.name for p in root.iterdir()} == {'mu', 'mu-study'})
    for name in ('mu', 'mu-study'):
        info = (root/name).lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == 0
                and stat.S_IMODE(info.st_mode) == 0o555)


def main():
    supervisor.require_guest()
    require(sys.flags.isolated and Path('/suite').read_bytes() == b'r67-trial\n')
    path = Path('/trial')
    job, files, deps = unpack(cases._read_bytes(path, cases_assets.PAYLOAD_LIMIT))
    path.unlink()
    if sys.argv[1:] == ['--installed']:
        _installed()
    else:
        require(not sys.argv[1:])
        guest_controls.build()
    deadline = time.monotonic()+3*3600
    with trial_console.open_peer(deadline) as session:
        with _task(job, files, deps) as (work, store, initial):
            receipt = run(job, work, store, initial, session, deadline)
        require(not supervisor.ROOT.exists() and not supervisor.GROUP.exists() and not Path('/deps').exists())
        session.finish(receipt)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        import traceback
        traceback.print_tb(exc.__traceback__, limit=-5)
        raise SystemExit('R67 trial stopped') from None
