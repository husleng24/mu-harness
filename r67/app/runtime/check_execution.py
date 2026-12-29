"""One approved foreground check per disposable lease, inside the offline Linux guest."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import select
import stat
import struct
import subprocess
import time

import check_channel
import client
import supervisor as owner

# Leave space for the build and its intermediates in the 160 MiB/8192 inode lease.
MAX_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 4096
HEADER = struct.Struct('!BII')


@dataclass(frozen=True)
class Snapshot:
    identity: tuple
    digest: str
    stamps: tuple
    entries: tuple

    def install(self, dest):
        """Populate an empty, private directory, preserving executable files and empty dirs."""
        if any(dest.iterdir()):
            raise ValueError('nonempty installation')
        for name, mode, data in self.entries:
            target = dest / name
            if data is None:
                target.mkdir()
            else:
                with target.open('xb') as stream:
                    stream.write(data)
            target.chmod(mode)


def snapshot_digest(entries):
    """Hash a validated tree including intermediate directories but excluding the root."""
    digest = hashlib.sha256()
    for name, mode, data in sorted(entries, key=lambda entry: entry[0].split('/')):
        digest.update(name.encode() + b'\0' + bytes([mode & 1, data is None]))
        if data is not None:
            digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def freeze(root):
    """Capture one quiescent task copy. Its parent and all writers belong to the launcher."""
    identity = client.identity(client.canonical(root))
    entries, stamps, names = [], [], set()
    remaining = MAX_BYTES

    def walk(base, depth):
        nonlocal remaining
        before = base.lstat()
        if depth > 48 or not stat.S_ISDIR(before.st_mode) or before.st_dev != identity[0]:
            raise ValueError('unavailable input directory')
        stamps.append((before.st_ino, before.st_ctime_ns))
        with os.scandir(base) as children:
            batch = []
            for child in children:
                name = (base / child.name).relative_to(root).as_posix()
                if (len(names) >= MAX_ENTRIES or child.name == '.git' or len(name.encode()) > 4096
                        or any(ord(c) < 32 for c in name) or name.casefold() in names):
                    raise ValueError('unsupported snapshot path or count')
                names.add(name.casefold())
                batch.append(name)
        for name in sorted(batch):
            path = root / name
            info = path.lstat()
            if info.st_dev != identity[0]:
                raise ValueError('unexpected mount')
            if stat.S_ISDIR(info.st_mode):
                data, mode = None, 0o755
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= remaining:
                stamp, data = client.regular(root, name, info.st_size)
                if stamp[:2] != (info.st_dev, info.st_ino):
                    raise ValueError('changed file')
                stamps.append(stamp)
                remaining -= len(data)
                mode = 0o755 if info.st_mode & 0o111 else 0o644
            else:
                raise ValueError('unsupported snapshot type or size')
            entries.append((name, mode, data))
            if data is None:
                walk(path, depth+1)
        after = base.lstat()
        if (before.st_dev, before.st_ino, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_ctime_ns):
            raise ValueError('directory changed during capture')

    walk(root, 0)
    if identity != client.identity(root):
        raise ValueError('workspace changed')
    return Snapshot(identity, snapshot_digest(entries), tuple(stamps), tuple(entries))


def decode(raw):
    if not HEADER.size <= len(raw) <= HEADER.size + 65536:
        raise ValueError('missing or oversized process result')
    code, n, m = HEADER.unpack_from(raw)
    if HEADER.size + n + m != len(raw):
        raise ValueError('partial process result')
    return code, raw[HEADER.size:HEADER.size+n], raw[HEADER.size+n:]


def _enter():
    # Only the single-threaded guest supervisor forks. Move the child before exec.
    (owner.CANDIDATE / 'cgroup.procs').write_text('0')
    os.setgroups([])
    os.setgid(owner.WORKER)
    os.setuid(owner.WORKER)


def _arguments(cwd, command):
    # The trusted collector starts inside the mount namespace. Its descriptor
    # never reaches bash. A launcher failure cannot look like exit code 1.
    scratch = str(owner.SLOT/'scratch')
    args = ['/usr/bin/setpriv', '--nnp', '/usr/bin/bwrap', '--unshare-all',
            '--unshare-user', '--unshare-cgroup', '--disable-userns', '--assert-userns-disabled',
            '--new-session', '--die-with-parent', '--cap-drop', 'ALL', '--clearenv',
            '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'TMPDIR', '/scratch',
            '--setenv', 'LC_ALL', 'C.UTF-8', '--ro-bind', '/usr', '/runtime',
            '--symlink', 'runtime', '/usr', '--ro-bind', '/lib', '/lib', '--ro-bind', '/bin', '/bin',
            '--dev-bind', '/dev/null', '/dev/null', '--ro-bind', str(owner.SLOT/'workspace'), '/workspace',
            '--bind', scratch, '/scratch', '--bind', scratch, '/tmp']
    if Path('/deps').is_dir():
        args += ['--ro-bind', '/deps', '/deps', '--setenv', 'PYTHONPATH', '/deps']
    collector = Path(__file__).with_name('check_collect.py').read_text()
    return args + ['--chdir', str(Path('/workspace') / cwd), '--remount-ro', '/', '--',
                   '/usr/bin/python3', '-IBS', '-c', collector, command]


def _receive(worker, deadline, channel):
    raw = bytearray()
    readers = [worker.stdout, worker.stderr]
    while readers:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError('check deadline')
        watch = readers + ([channel] if channel is not None else [])
        ready = select.select(watch, [], [], left)[0]
        if channel in ready:
            raise ConnectionError('interrupted or duplicate request')
        for stream in ready:
            part = os.read(stream.fileno(), 8192)
            if not part:
                readers.remove(stream)
            elif stream is worker.stderr or len(raw)+len(part) > HEADER.size+65536:
                raise ValueError('unexpected isolation output')
            else:
                raw.extend(part)
    if worker.wait(timeout=max(0, deadline-time.monotonic())) != 0:
        raise ValueError('check did not exit normally')
    return decode(bytes(raw))


@contextmanager
def isolated(snap, cwd, command, deadline, channel):
    """No alternate executor. Teardown is mandatory also on cancellation and launch failure."""
    owner.require_guest()
    lease = owner.Lease()
    try:
        lease.prepare('build')
        snap.install(owner.SLOT/'workspace')
        if freeze(owner.SLOT/'workspace').digest != snap.digest or time.monotonic() >= deadline:
            raise ValueError('invalid installed input or deadline')
        if channel is not None and select.select([channel], [], [], 0)[0]:
            raise ConnectionError('check cancelled before launch')
        lease.worker = subprocess.Popen(_arguments(cwd, command), cwd='/', env=owner.ENV,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, preexec_fn=_enter, close_fds=True)
        with lease.worker.stdout, lease.worker.stderr:
            result = _receive(lease.worker, deadline, channel)
        yield result
    finally:
        receipt = lease.cleanup()
        if not receipt['ok']:
            raise OSError('unconfirmed check cleanup')


class Checks:
    """One Run, one private peer. A failed exchange permanently ends this owner."""
    def __init__(self, root, peer, timeout_ms):
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 3600000:
            raise ValueError('invalid command time limit')
        self.root, self.peer, self.timeout = root, peer, timeout_ms
        self.pending, self.failed = None, False
        self.seen = set()

    def grant(self, args, snapshot):
        if self.failed or self.pending is not None or set(args) != {'command', 'cwd'}:
            raise ValueError('unexpected check approval')
        cwd, script = args['cwd'], args['command']
        if (not isinstance(cwd, str) or not isinstance(script, str) or not script or '\0' in script
                or cwd != '.' and (cwd.startswith('/') or '..' in cwd.split('/') or
                    not any(cwd == name and data is None for name, _, data in snapshot.entries))):
            raise ValueError('invalid working directory or script')
        if freeze(self.root) != snapshot:
            raise ValueError('changed before approval')
        self.pending = (snapshot, cwd, script, time.monotonic()+self.timeout/1000)

    def handle(self, packet):
        grant, self.pending, self.failed = self.pending, None, True
        if not grant or not 16 < len(packet) <= 131072 or packet[:16] in self.seen:
            raise ValueError('missing approval or duplicate packet')
        self.seen.add(packet[:16])
        snap, cwd, command, deadline = grant

        def current():
            value = freeze(self.root)
            if time.monotonic() >= deadline:
                raise TimeoutError('expired check')
            return value

        check_channel.confirm(self.peer, packet, identity=snap.identity, timeout_ms=self.timeout,
                              cwd=cwd, command=command, version=snap, current=current,
                              isolated=lambda: isolated(snap, cwd, command, deadline, self.peer))
        self.failed = False
