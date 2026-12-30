"""Select committed μ inputs without switching the checkout or the trusted guest."""
from hashlib import sha1
from io import BytesIO
import os
import subprocess

from verify_goal import fingerprint, require
from . import prepare_hosted, trial_runner


def _product(name):
    if name.startswith('tests/'):
        return name in prepare_hosted.PRODUCT
    return any(name == path or name.startswith(path + '/') for path in prepare_hosted.PRODUCT)


def _blobs(tree):
    # Raw blobs preserve binary data and avoid checkout filters and export-subst.
    requests = b''.join(oid + b'\n' for _, oid in tree.values())
    try:
        data = subprocess.check_output(
            ['git', '--no-replace-objects', '--no-optional-locks', '-C', trial_runner.ROOT,
             'cat-file', '--batch'], input=requests, stderr=subprocess.DEVNULL, timeout=90,
            env=dict(PATH=os.defpath, GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL=''))
    except subprocess.SubprocessError:
        raise ValueError('unavailable local product objects') from None
    stream = BytesIO(data)
    files = {}
    for name, (mode, oid) in tree.items():
        actual, kind, length = stream.readline().split()
        require(actual == oid and kind == b'blob' and length.isdigit() and int(length) <= len(data),
                'wrong product object')
        content = stream.read(int(length))
        require(stream.read(1) == b'\n' and sha1(b'blob ' + length + b'\0' + content).hexdigest().encode() == oid,
                'damaged product blob')
        files[name] = mode, content
    require(not stream.read(1), 'unexpected product objects')
    return files


def sources(commit, *, trusted):
    """Return trial_runner image inputs for a full local commit.

    Pass the measured trial_runner.sources(False) as trusted. Only product
    paths may vary. Shared grading and execution files must also match when
    they live inside a product directory. No checkout or working-tree overlay.
    """
    fingerprint(commit, 40)
    root = trial_runner.ROOT
    require(prepare_hosted._git(root, 'cat-file', '-t', commit) == b'commit\n', 'expected local commit')
    support = set(trial_runner.trial_console.SOURCES)
    support.update(name for name in trial_runner.GRADER if _product(name))
    require(support <= trusted.keys() and all(_product(name) for name in trusted.keys() - support),
            'unexpected trusted trial inputs')
    tree = prepare_hosted._tree(root, commit, *prepare_hosted.PRODUCT, *support)
    for name in list(tree):
        parts = name.split('/')
        require((name in support or _product(name)) and not set(parts) & {'', '.', '..', '.git'},
                'invalid trial input path')
        if parts[-1] == '.DS_Store' or '__pycache__' in parts:
            del tree[name]
    files = _blobs(tree)
    for name in support:
        path = root/name
        mode, data = trusted[name]
        require(files.get(name) == (mode, data) and path.is_file() and path.resolve(strict=True) == path
                and bool(path.stat().st_mode & 0o111) == bool(mode & 0o111) and path.read_bytes() == data,
                'changed trusted trial input')
        files[name] = trusted[name]
    require(files.keys() - support, 'missing committed product')
    return files
