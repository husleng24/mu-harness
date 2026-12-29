"""Reproduce one previously reviewed runner tree. Only publish() contacts the repository."""
from hashlib import sha1, sha256
import os
from pathlib import Path
import re
import stat
import subprocess

from . import calibration, hosted, native_image, trial_console, trial_runner
from .cases import _digest, _require

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = '2c3f790d8b4702ab73e2e4ed8eb4194aae8d7e25'
SOURCE = '305f80697455d4f8561f354187e8c5ea8e280423'
OVERLAY = '7176397880882986c9b1d7ff247e942e8b46c759'
BEFORE = 'be8e5daff5511d293d517bc2c3d29ab5a9e608a7'
FIRST_PIN = 'f0c43197f036db9916760123789f196c97547eed42f859d58983317ddcceaef2'
BRANCH = 'bench/r34-controls-01'
REF = 'refs/heads/'+BRANCH
FLOW = '.github/workflows/deep-swe.yml'
REPOSITORY = 'husleng24/mu-harness'
MODES = ('calibrate', 'mu', 'pi', 'codex')
ADAPTERS = {
    'pi': 'f392eb12ce159fc7083235fd02fbd3a9a4ced5841107b4e0cc6b6ea64deddcfd',
    'codex': '5d1424f598af37200b9f482084fed5d24d444119a7749ff27b3b1912755deb84',
}
PRODUCT = (*trial_runner.matrix.PRODUCT, 'examples', 'tests/fake_adapters.c', 'tests/fake_adapters.h')
TOOLS = ('tests/guest/launch.py', 'tests/guest/worker.py', 'tests/guest/init',
         'tests/guest/amd64/boot.py', 'tests/guest/amd64/matrix.py', 'tests/guest/amd64/repository_setup.py',
         'tests/guest/amd64/alpine.lock', 'tests/guest/amd64/debian.lock', 'tests/guest/amd64/work.lock',
         'benchmarks/clients/packages.json', 'benchmarks/clients/packages-x86_64.json',
         'benchmarks/clients/runner_inputs.py', 'benchmarks/clients/runner_cache.py',
         'benchmarks/clients/channel_fixture.py', 'benchmarks/clients/channel_test.py',
         'benchmarks/clients/study_tls.py', 'benchmarks/clients/preflight.py')


def _git(repo, *args):
    try:
        return subprocess.check_output(['git', '--no-replace-objects', '--no-optional-locks', '-C', repo, *args],
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH='1'),
                                       stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
    except subprocess.SubprocessError:
        raise ValueError('unconfirmed hosted Git operation') from None


def _command(mode, pin, count):
    _require(mode in MODES and type(pin) is str and re.fullmatch('[0-9a-f]{64}', pin)
             and type(count) is int and 1 <= count <= (36 if mode == 'calibrate' else 1), 'invalid job')
    script, args = ('calibration', '--link') if mode == 'calibrate' else ('trial_runner', mode)
    return (f'benchmarks/r67_r71/{script}.py "$RUNNER_TEMP/mu-public/tools/client" {args} '
            f'"$root" "$GITHUB_RUN_ID" {pin} {count} || status=$?').encode()


def _workflow(template, previous, mode, pin, count):
    command = _command('calibrate', FIRST_PIN, 1)
    _require(template.count(command) == template.count(BEFORE.encode()) == 1
             and template.count(f'ref: {SOURCE}'.encode()) == 1 and re.fullmatch('[0-9a-f]{40}', previous),
             'different workflow template')
    return template.replace(BEFORE.encode(), previous.encode()).replace(command, _command(mode, pin, count))


def _history(pub, head, template, tracking):
    # Validate every intermediate change, including changes later reverted.
    raw = _git(pub, 'log', '--first-parent', '--no-decorate', '--no-color', '--format=%H %P',
               '--raw', '--no-renames', '--abbrev=40', TEMPLATE+'..'+head)
    lines = [line for line in raw.splitlines() if line]
    changes = iter(lines)
    expected, pins = head, {FIRST_PIN}
    for commit, diff in zip(changes, changes, strict=True):
        parent = re.fullmatch(rb'([0-9a-f]{40}) ([0-9a-f]{40})', commit)
        change = re.fullmatch(rb':100644 100644 [0-9a-f]{40} ([0-9a-f]{40}) M\t'+re.escape(FLOW.encode()), diff)
        _require(parent and change and parent[1].decode() == expected, 'unexpected runner history')
        expected = parent[2].decode()
        _require(tracking is None or expected == tracking, 'different parent')
        tracking = None
        active = _git(pub, 'cat-file', 'blob', change[1].decode())
        match = re.search(rb'"\$GITHUB_RUN_ID" ([0-9a-f]{64}) ([1-9][0-9]?) ', active)
        _require(match is not None, 'missing job identity')
        pin, count = match[1].decode(), int(match[2])
        _require(pin not in pins and any(active == _workflow(template, expected, mode, pin, count)
                 for mode in MODES if mode == 'calibrate' or count == 1), 'unrecognized prior job')
        pins.add(pin)
    _require(expected == TEMPLATE and tracking is None, 'unrelated runner history')
    return pins


def _current(pub, *, tracking=None):
    _require((hosted.BRANCH, hosted.FLOW, hosted.REPO) == (BRANCH, FLOW, REPOSITORY)
             and _git(pub, 'rev-parse', '--show-toplevel').strip() == os.fsencode(pub)
             and _git(pub, 'remote') == b'origin\n', 'unexpected checkout')
    urls = {f'{scheme}{REPOSITORY}{suffix}\n'.encode() for scheme in ('https://github.com/', 'git@github.com:')
            for suffix in ('', '.git')}
    for flags in ((), ('--push',)):
        _require(_git(pub, 'remote', 'get-url', '--all', *flags, 'origin') in urls, 'unapproved destination')
    head = _git(pub, 'rev-parse', 'HEAD').strip().decode()
    _require(_git(pub, 'status', '--porcelain=v2', '--branch', '--untracked-files=all', '--ignored') ==
             f'# branch.oid {head}\n# branch.head (detached)\n'.encode()
             and _git(pub, 'rev-parse', 'refs/remotes/origin/'+BRANCH).strip() == (tracking or head).encode(),
             'dirty, attached or unpublished checkout')
    _require(_git(pub, 'rev-parse', TEMPLATE+':r67').strip() == OVERLAY.encode(), 'unknown executor tree')
    template = _git(pub, 'show', TEMPLATE+':'+FLOW)
    active = _git(pub, 'show', head+':'+FLOW)
    pins = _history(pub, head, template, tracking)
    path = pub/FLOW
    _require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1
             and path.read_bytes() == active, 'workflow changed')
    return head, template, pins


def _tree(repo, ref, *paths):
    result = {}
    for row in _git(repo, 'ls-tree', '-rz', ref, '--', *paths).split(b'\0'):
        if not row:
            continue
        meta, name = row.split(b'\t', 1)
        mode, kind, oid = meta.split()
        _require(kind == b'blob' and mode in (b'100644', b'100755'), 'unsupported build input')
        result[name.decode()] = (int(mode, 8), oid)
    return result


def _inputs(pub):
    # Reproduce checkout(source) + cp -R r67/. source/. Never walk the
    # developer's untracked files or add a local source directory to Git.
    overlay = _tree(pub, TEMPLATE+':r67')
    adapter = {src.relative_to(ROOT).as_posix() for _, src, _ in native_image.assets('codex')}
    paths = (*PRODUCT, *TOOLS, *trial_console.SOURCES, *adapter, *overlay)
    target = _tree(pub, SOURCE, *paths) | overlay
    _require(target == _tree(ROOT, 'HEAD', *paths), 'committed sources differ from approved runner')
    files = {}
    for name, (mode, oid) in target.items():
        path = ROOT/name
        _require(path.resolve(strict=True) == path and stat.S_ISREG(path.lstat().st_mode)
                 and bool(mode & 0o111) == bool(path.stat().st_mode & 0o111), 'unapproved input mode')
        raw = path.read_bytes()
        _require(sha1(b'blob %d\0' % len(raw)+raw).hexdigest().encode() == oid, 'uncommitted input')
        files[name] = [mode, len(raw), sha256(raw).hexdigest()]
    return files


def _measure(files, mode, adapter):
    def manifest(names):
        return _digest({name: files[name] for name in names})

    grader = manifest(trial_runner.GRADER)
    if mode == 'calibrate':
        source = manifest(calibration.SOURCES)
    else:
        product = {k for k in files if any(k == p or k.startswith(p+'/') for p in PRODUCT)}
        if mode in ADAPTERS:
            product = {p for p in product if p.startswith('app/runtime/')}
            product.add('benchmarks/r67_r71/native_trial.py')
        source = manifest(product | set(trial_console.SOURCES))
    if mode in ADAPTERS:
        _require(adapter is None or adapter == ADAPTERS[mode], 'native adapter differs')
        executor = _digest([source, ADAPTERS[mode]])
    else:
        _require(adapter is None, 'unexpected native adapter')
        executor = _digest([source, _digest([TEMPLATE, SOURCE, OVERLAY, files])])
    return dict(template=TEMPLATE, mode=mode, manifest_sha256=source, executor_sha256=executor,
                grader_sha256=grader)


def preflight(pub, mode, *, adapter_sha256=None):
    """Read-only. Verify both checkouts before freezing or using a registered trial version."""
    _require(mode in MODES, 'unknown client')
    pub = Path(pub).resolve(strict=True)
    head, _, _ = _current(pub)
    return dict(_measure(_inputs(pub), mode, adapter_sha256), head=head)


def _submit(pub, before, commit, current=None):
    # A moved or missing head is a stop. Never force, retry or publish other refs.
    _require(_git(pub, 'ls-remote', '--exit-code', '--refs', 'origin', REF) ==
             f'{before}\t{REF}\n'.encode(), 'remote branch moved')
    if current is not None:
        current()
    _git(pub, 'push', '--porcelain', '--no-follow-tags', '--recurse-submodules=no', 'origin', commit+':'+REF)


def publish(pub, mode, pin, count, *, current=None):
    """One externally authorized publication. Stop and reconcile on any uncertain result."""
    _command(mode, pin, count)
    pub = Path(pub).resolve(strict=True)
    head, template, pins = _current(pub)
    _measure(_inputs(pub), mode, None)
    _require(pin not in pins, 'reused job identity')
    if current is not None:
        current()
    (pub/FLOW).write_bytes(_workflow(template, head, mode, pin, count))
    _git(pub, 'commit', '--only', '-m', 'Run one authenticated R67-R71 verification job', '--', FLOW)
    commit, _, _ = _current(pub, tracking=head)
    _require(commit != head and (pub/FLOW).read_bytes() == _workflow(template, head, mode, pin, count),
             'unreviewed publication')
    _submit(pub, head, commit, current)
    return commit
