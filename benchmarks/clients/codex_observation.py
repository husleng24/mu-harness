"""One read-only command result per matching Codex shell in the disposable Linux guest."""
from contextlib import contextmanager
import ctypes
import hashlib
import os
from pathlib import Path
import stat
import struct

import guest
import native_project
import native_shell

ROOT = Path('/run/codex-reads')
UID = guest.CLIENTS['codex']
MAX = 131072
# Linux fanotify userspace ABI, fixed records without file-handle extensions.
_EVENT = struct.Struct('=IBBHQii')
_RESPONSE = struct.Struct('=iI')
_OPEN_PERM = 0x10000


def _path(command):
    return ROOT/hashlib.sha256(command.encode()).hexdigest()


def read(command):
    """Inside the read-only view. This open waits for the supervisor's decision."""
    fd = os.open(_path(command), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        # Root may not be mapped here. The initial namespace verifies ownership.
        guest.check(stat.S_ISREG(info.st_mode) and info.st_uid != os.getuid() and info.st_gid == UID
                    and stat.S_IMODE(info.st_mode) == 0o440 and 1 <= info.st_size <= MAX+1,
                    'unavailable Codex observation')
        result = stream.read(MAX+2)
        guest.check(len(result) == info.st_size, 'incomplete Codex observation')
        return result


def _system(value):
    if value < 0:
        raise OSError(ctypes.get_errno(), 'cannot watch Codex result')
    return value


@contextmanager
def monitor():
    """Watch only individual empty result files created after a tool approval."""
    native_project._guest()
    native_shell._guest()
    libc = ctypes.CDLL(None, use_errno=True)
    # FAN_CLOEXEC | FAN_NONBLOCK | FAN_CLASS_CONTENT. The client inherits no descriptor.
    fd = _system(libc.fanotify_init(1 | 2 | 4, os.O_RDONLY | os.O_CLOEXEC))
    with os.fdopen(fd, 'rb', buffering=0):
        ROOT.mkdir(mode=0o755)
        try:
            ROOT.chmod(0o755)
            def mark(path):
                _system(libc.fanotify_mark(fd, 1, ctypes.c_uint64(_OPEN_PERM), -100, os.fsencode(path)))
            results = Results(fd, mark)
            try:
                yield results
                guest.check(not results.files, 'unclaimed Codex observation')
            finally:
                for path, entry in results.files.items():
                    entry.close()
                    path.unlink()
        finally:
            ROOT.rmdir()


class Results:
    """The sole producer holds the file open before installing the permission mark."""
    def __init__(self, fd, mark):
        self.fd, self.mark = fd, mark
        self.files = {}

    def expect(self, command):
        path = _path(command)
        guest.check(len(self.files) < 8 and path not in self.files, 'ambiguous Codex read')
        # No reader may observe the name until its permission mark is active.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0)
        entry = os.fdopen(fd, 'wb', buffering=0)
        self.files[path] = entry
        os.fchown(entry.fileno(), 0, UID)
        self.mark(path)
        os.fchmod(entry.fileno(), 0o440)

    def handle(self, identify, run):
        size, version, _, header, mask, fd, pid = _EVENT.unpack(os.read(self.fd, _EVENT.size))
        guest.check(fd >= 0, 'lost Codex open event')
        with os.fdopen(fd, 'rb', buffering=0):
            decision = 2  # FAN_DENY until execution and the complete result are confirmed.
            try:
                guest.check(size == header == _EVENT.size and version == 3 and mask == _OPEN_PERM
                            and pid > 1, 'unexpected Codex open event')
                self.publish(identify(pid), fd, run)
                decision = 1  # FAN_ALLOW
            finally:
                guest.check(os.write(self.fd, _RESPONSE.pack(fd, decision)) == _RESPONSE.size,
                            'unconfirmed Codex read decision')

    def publish(self, command, reader, run):
        path = _path(command)
        guest.check(path in self.files, 'missing Codex approval')
        entry = self.files[path]
        info = os.fstat(entry.fileno())
        guest.check(os.path.samestat(info, os.fstat(reader)) and os.path.samestat(info, path.lstat())
                    and info.st_uid == 0 and info.st_gid == UID and info.st_nlink == 1 and info.st_size == 0
                    and info.st_mode == stat.S_IFREG | 0o440, 'different Codex result file')
        # The blocked open already holds the inode. Retire its name before dispatch
        # so no other reader can claim it or retry an uncertain operation.
        path.unlink()
        with self.files.pop(path) as output:
            status, body = run(command)
            guest.check(type(status) is int and 0 <= status <= 255 and type(body) is bytes and len(body) <= MAX,
                        'invalid Codex result')
            guest.check(output.write(bytes([status])+body) == len(body)+1, 'short Codex result')
