"""Review a frozen task delta. Only publish an independently reconstructed patch."""
from contextlib import contextmanager
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time

from check_execution import Snapshot, freeze, snapshot_digest
import client
import supervisor


LIMIT = 262144  # client.publish reads back at most this many bytes.
GIT_TIMEOUT = 30  # seconds per local diff or reconstruction


def _guest():
    if os.geteuid() == 0 or os.getuid() == 0:
        supervisor.require_guest()
        return True
    return False


@contextmanager
def _copies(**trees):
    """Use only quiescent snapshots taken by the trusted controller after worker cleanup."""
    guest = _guest()
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        base = Path(tmp).resolve(strict=True)
        for name, tree in trees.items():
            if not isinstance(tree, Snapshot) or tree.digest != snapshot_digest(tree.entries):
                raise ValueError('invalid frozen input')
            dest = base / name
            dest.mkdir(mode=0o700)
            for path, _, _ in tree.entries:
                if Path(path).is_absolute() or any(p in ('', '.', '..', '.git') for p in path.split('/')):
                    raise ValueError('nonlocal snapshot entry')
            tree.install(dest)
            if guest:
                # Git must never run as the guest supervisor. Do not chown any live task.
                for path, _, _ in tree.entries:
                    os.chown(dest / path, supervisor.CLIENT, supervisor.CLIENT)
                os.chown(dest, supervisor.CLIENT, supervisor.CLIENT)
            if freeze(dest).digest != tree.digest:
                raise ValueError('installed input drift')
        if guest:
            base.chmod(0o711)
        yield base


def _git(cwd):
    env = dict(supervisor.ENV, GIT_CEILING_DIRECTORIES=str(cwd.parent),
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_ATTR_NOSYSTEM='1')
    options = dict(cwd=cwd, env=env, stderr=subprocess.DEVNULL, close_fds=True)
    argv = ['/usr/bin/git', '--no-pager']
    if _guest():
        argv[:0] = ['/usr/bin/setpriv', '--nnp']
        options.update(user=supervisor.CLIENT, group=supervisor.CLIENT, extra_groups=[])
    return argv, options


def _difference(initial, frozen):
    with _copies(a=initial, b=frozen) as base:
        argv, options = _git(base)
        argv += ['diff', '--no-index', '--no-prefix', '--no-renames',
                 '--no-ext-diff', '--no-textconv', '--', 'a', 'b']
        deadline = time.monotonic() + GIT_TIMEOUT
        with subprocess.Popen(argv, **options, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
            data = bytearray()
            try:
                while len(data) <= LIMIT:
                    left = deadline - time.monotonic()
                    if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                        raise TimeoutError('patch deadline')
                    chunk = os.read(proc.stdout.fileno(), min(8192, LIMIT+1-len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > LIMIT:
                    raise ValueError('patch capacity')
                if proc.wait(timeout=max(0, deadline-time.monotonic())) != 1 or not data:
                    raise ValueError('empty or unavailable patch')
            finally:
                if proc.poll() is None:
                    proc.kill()
    return bytes(data)


def rebuild(initial, patch_bytes, expected_digest):
    """Apply to a fresh private copy and return its detached Snapshot after cleanup."""
    if (type(patch_bytes) is not bytes or not 0 < len(patch_bytes) <= LIMIT
            or not patch_bytes.startswith(b'diff --git ') or b'\0' in patch_bytes
            or b'\nGIT binary patch\n' in patch_bytes or expected_digest == initial.digest):
        raise ValueError('unsupported or empty patch')
    with _copies(review=initial) as base:
        review = base / 'review'
        argv, options = _git(review)
        # Never use --unsafe-paths. Reject patches not representable in the snapshot.
        result = subprocess.run(argv + ['apply', '--no-index', '-p1', '--whitespace=nowarn', '-'],
                                **options, input=patch_bytes, stdout=subprocess.DEVNULL,
                                timeout=GIT_TIMEOUT)
        if result.returncode != 0:
            raise ValueError('patch reconstruction failed')
        rebuilt = freeze(review)
        if rebuilt.digest != expected_digest:
            raise ValueError('reconstructed version differs')
    # Git accepts trailing mail text. Only the exact complete delta can be an
    # export receipt, even when ignored bytes would produce the same tree.
    if _difference(initial, rebuilt) != patch_bytes:
        raise ValueError('noncanonical patch')
    return rebuilt


def _destination(target, work):
    parent = client.canonical(target.parent)
    if (not target.name or target.name in ('.', '..') or not client.outside(parent, work)
            or client.contains(parent, target.name, target=True)):
        raise ValueError('conflicting patch destination')
    return client.identity(parent)


def export(initial, work, target, approve):
    """Publish once, after approval of these exact bytes. Never modify the task copy.

    The launcher exclusively owns work and the destination throughout. Initial is
    the Snapshot taken from this same work root before starting the first Run.
    False declines delivery. An abnormal return is not evidence of nonpublication.
    """
    _guest()
    frozen = freeze(work)
    if frozen.identity != initial.identity or frozen.digest == initial.digest:
        raise ValueError('replaced work root or no change')
    expected = _destination(target, work)
    patch = _difference(initial, frozen)
    rebuild(initial, patch, frozen.digest)
    if freeze(work) != frozen:
        raise ValueError('changed during review')
    decision = approve(initial.digest, frozen.digest, patch)
    if decision is False:
        return None
    if decision is not True or freeze(work) != frozen or _destination(target, work) != expected:
        raise ValueError('unconfirmed approval or changed delivery inputs')
    client.publish(target, expected, patch)
    return frozen, patch
