"""Mount and callback lifetime for one native client in a dedicated single-threaded R71 guest."""
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import socket
import stat
import sys

# Linux mount API. A private bind changes only this client, never the
# command runner's Bash, the original task copy or its parent mount.
NEWNS = 0x20000
BIND, REMOUNT = 4096, 32
PRIVATE_REC = 0x40000 | 16384
RDONLY, NOSUID, NODEV, NOEXEC = 1, 2, 4, 8


def check(condition):
    if not condition:
        raise ValueError('unexpected R71 guest view')


def require_guest():
    import supervisor
    supervisor.require_guest()
    check(sys.flags.isolated and Path('/suite').read_bytes() == b'r71\n'
          and len(list(Path('/proc/self/task').iterdir())) == 1)
    run = Path('/run').lstat()
    check(stat.S_ISDIR(run.st_mode) and run.st_uid == 0 and not run.st_mode & 0o022)


def _call(name, *args):
    if getattr(ctypes.CDLL(None, use_errno=True), name)(*args) != 0:
        raise OSError(ctypes.get_errno(), 'unavailable native mount')


def _namespace():
    return os.open('/proc/self/ns/mnt', os.O_RDONLY | os.O_CLOEXEC)


class View:
    """Only the supervisor enters this private namespace. Native children inherit it.

    Writes by the client are possible only during a serialized Codex patch.
    Pi writes through a separate literal operation on a pre-opened directory.
    The task directory must live beneath a root-only parent outside /src.
    """
    def __init__(self, work, client):
        self.work, self.client = work, client
        self.original = None

    @contextmanager
    def installed(self):
        require_guest()
        check(self.original is None and self.client in ('pi', 'codex')
              and not self.work.is_relative_to('/src') and self.work.resolve(strict=True) == self.work)
        parent = self.work.parent.lstat()
        check(parent.st_uid == 0 and stat.S_IMODE(parent.st_mode) == 0o700)
        paths = sys.path.copy()
        original = self.original = _namespace()
        try:
            _call('unshare', NEWNS)
            _call('mount', None, b'/', None, PRIVATE_REC, None)
            for name in (b'passwd', b'group'):
                _call('mount', b'/r71/'+name, b'/etc/'+name, None, BIND, None)
            # Never import from the client project when resolving a lazy
            # dependency of the trusted supervisor.
            sys.path[:] = [p for p in paths if p.startswith('/') and not Path(p).is_relative_to('/src')]
            _call('mount', os.fsencode(self.work), b'/src', None, BIND, None)
            self.seal(True)
            if self.client == 'codex':
                _call('mount', b'/proof-shell', b'/usr/bin/bash', None, BIND, None)
                _call('mount', None, b'/usr/bin/bash', None, BIND | REMOUNT | RDONLY | NOSUID | NODEV, None)
                check(os.path.samefile('/bin/bash', '/proof-shell'))
            yield
            check(os.statvfs('/src').f_flag & os.ST_RDONLY)
        finally:
            self.original = None
            try:
                _call('setns', original, NEWNS)
                sys.path[:] = paths
            finally:
                os.close(original)

    def seal(self, read_only):
        check(self.original is not None and (read_only or self.client == 'codex')
              and os.path.samefile('/src', self.work))
        flags = BIND | REMOUNT | NOSUID | NODEV | NOEXEC | (RDONLY if read_only else 0)
        _call('mount', None, b'/src', None, flags, None)
        check(bool(os.statvfs('/src').f_flag & os.ST_RDONLY) == read_only
              and not os.statvfs(self.work).f_flag & os.ST_RDONLY)

    @contextmanager
    def check_namespace(self):
        check(self.original is not None and os.statvfs('/src').f_flag & os.ST_RDONLY)
        private = _namespace()
        try:
            _call('setns', self.original, NEWNS)
            check(not os.path.samefile('/src', self.work) and
                  (self.client != 'codex' or not os.path.samefile('/bin/bash', '/proof-shell')))
            yield
        finally:
            try:
                _call('setns', private, NEWNS)
            finally:
                os.close(private)


@contextmanager
def hooks():
    """Monitor only the result inode armed after one approved foreground command."""
    import codex_bridge as bridge
    import codex_observation as observation

    require_guest()
    check(os.path.samefile('/bin/bash', '/proof-shell'))
    libc = ctypes.CDLL(None, use_errno=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(bridge.SOCKET)
        try:
            os.chown(bridge.SOCKET, 0, bridge.UID)
            os.chmod(bridge.SOCKET, 0o660)
            server.listen(8)
            fd = observation._system(libc.fanotify_init(1 | 2 | 4, os.O_RDONLY | os.O_CLOEXEC))
            with os.fdopen(fd, 'rb', buffering=0):
                def mark(path):
                    observation._system(libc.fanotify_mark(
                        fd, 1, ctypes.c_uint64(observation._OPEN_PERM), -100, os.fsencode(path)))
                results = observation.Results(fd, mark)
                observation.ROOT.mkdir()
                try:
                    observation.ROOT.chmod(0o755)
                    yield server, results
                    check(not results.files)
                finally:
                    for path, stream in results.files.items():
                        stream.close()
                        path.unlink()
                    observation.ROOT.rmdir()
        finally:
            os.unlink(bridge.SOCKET)
