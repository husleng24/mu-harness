"""Control the mapped client view independently of the project and Git mounts."""
import ctypes
import os
from pathlib import Path
import stat

if __package__:
    from . import guest, native_project
    from .cli_paths import targets
else:
    import guest
    import native_project
    from cli_paths import targets

ROOT = Path('/src')


def check_files(root, paths):
    """Caller holds exclusive use and the client view is already read-only.

    No component can be exchanged while checking. Missing suffixes are
    permitted for the client's native add operation. Never create them here.
    """
    device = root.stat().st_dev
    for path in paths:
        current = root
        parts = path.split('/')
        for i, part in enumerate(parts):
            current /= part
            try:
                info = current.lstat()
            except FileNotFoundError:
                break
            expected = (stat.S_ISDIR(info.st_mode) if i+1 < len(parts)
                        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            guest.check(expected and info.st_dev == device, 'unsupported patch target')


def _view(writable):
    native_project._guest()
    owner = guest.CLIENTS['codex']
    info = ROOT.lstat()
    guest.check(not native_project.project.GROUP.exists() and stat.S_ISDIR(info.st_mode)
                and info.st_uid == info.st_gid == owner and os.path.samefile(ROOT, '/mnt/app')
                and os.statvfs(ROOT/'.git').f_flag & os.ST_RDONLY, 'unexpected patch view')
    mounts = [line.split() for line in Path('/proc/self/mountinfo').read_text().splitlines()]
    views = [row for row in mounts if row[4] == '/src' or row[4].startswith('/src/')]
    guest.check(len(views) == 2 and {row[4] for row in views} == {'/src', '/src/.git'} and
                all(row[-3:-1] == ['ext4', '/dev/vdb'] and {'nodev', 'nosuid', 'noexec'} <= set(row[5].split(','))
                    for row in views), 'unexpected nested mounts')
    # Linux MS_BIND | MS_REMOUNT changes only this mount, retaining its id mapping.
    flags = 4096 | 32 | 2 | 4 | 8 | int(not writable)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.mount(None, b'/src', None, flags, None) != 0:
        raise OSError(ctypes.get_errno(), 'cannot change patch view')
    guest.check(bool(os.statvfs(ROOT).f_flag & os.ST_RDONLY) != writable
                and os.statvfs(ROOT/'.git').f_flag & os.ST_RDONLY and not os.statvfs('/mnt/app').f_flag & os.ST_RDONLY
                and os.path.samestat(info, ROOT.lstat()), 'unverified patch mount')


class Project:
    """Only the authenticated guest supervisor may use this object.

    Stop the client and tear down the guest on any uncertain write or
    callback. A patch grant covers one reviewed native tool invocation.
    No other command can run between granting access and resealing.
    """
    def __init__(self, revision):
        _view(False)
        self.revision = revision
        self.paths = None

    def run(self, command, timeout, *, delivery):
        guest.check(self.paths is None, 'project busy')
        return native_project.run(command, timeout, delivery=delivery)

    def begin_patch(self, command):
        guest.check(self.paths is None, 'project busy')
        self.paths = targets(command)
        guest.check(self.paths, 'invalid patch targets')
        check_files(ROOT, self.paths)
        _view(True)

    def finish_patch(self):
        guest.check(self.paths, 'no pending patch')
        _view(False)
        check_files(ROOT, self.paths)
        self.paths = None
