"""One Pi factory operation on the literal target in an exclusively owned guest worktree."""
import base64
import errno
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if __package__:
    from . import guest, native_project
else:
    import guest
    import native_project

# One complete native document per operation. Never show a prefix as a file.
MAX_FILE = guest.BODY_BYTES
_DIRECTORY = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
_MISSING = {errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.EISDIR, errno.ELOOP,
            errno.ENAMETOOLONG, errno.EEXIST, errno.ENXIO}
_INVALID = dict(error='Expected a single regular project file')


def _lookup_error(error):
    if error.errno not in _MISSING:
        raise error
    return dict(error=os.strerror(error.errno))


def _target(directory, leaf, op, data, device):
    try:
        info = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
    except OSError as error:
        if error.errno != errno.ENOENT or op != 'writeFile':
            return _lookup_error(error)
        info = None
    if info and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_dev != device):
        return _INVALID
    flags = os.O_WRONLY if op == 'writeFile' else os.O_RDONLY
    if info is None:
        flags |= os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(leaf, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644, dir_fd=directory)
    except OSError as error:
        return _lookup_error(error)
    try:
        current = os.fstat(fd)
        if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1 or current.st_dev != device
                or (info and not os.path.samestat(current, info))):
            raise ValueError('file changed during operation')
        if op == 'writeFile':
            # Once a write starts, even an ordinary I/O error is terminal.
            os.ftruncate(fd, 0)
            if data and os.write(fd, data) != len(data):
                raise ValueError('short file write')
            os.fsync(fd)
        elif op == 'readFile':
            if current.st_size > MAX_FILE:
                return dict(error='File exceeds Pi study capacity')
            raw = os.read(fd, current.st_size+1)
            if len(raw) != current.st_size:
                raise ValueError('short file read')
            return dict(data=base64.b64encode(raw).decode())
        return dict(ok=True)
    finally:
        os.close(fd)


def _operate(root, op, path, content):
    if (op not in ('access', 'mkdir', 'readFile', 'writeFile') or type(path) is not str
            or not 0 < len(path.encode()) <= 1023 or not path.isprintable() or path != path.strip()
            or '\\' in path or path.startswith(('~', '@')) or path.lower().startswith('file:')
            or any(not part or part.startswith('.') for part in path.split('/'))
            or (type(content) is not str if op == 'writeFile' else content is not None)):
        raise ValueError('invalid file operation')
    data = content.encode() if content is not None else None
    if data and len(data) > MAX_FILE:
        return dict(error='File exceeds Pi study capacity')
    *parents, leaf = path.split('/')
    device = os.fstat(root).st_dev
    directory = os.dup(root)
    changed = False
    try:
        for part in parents:
            try:
                child = os.open(part, _DIRECTORY, dir_fd=directory)
            except OSError as error:
                if error.errno != errno.ENOENT or op != 'mkdir':
                    if changed:
                        raise
                    return _lookup_error(error)
                os.mkdir(part, 0o755, dir_fd=directory)
                changed = True
                child = os.open(part, _DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
            if os.fstat(directory).st_dev != device:
                raise ValueError('different file system')
        if op == 'mkdir':
            return dict(ok=True)
        return _target(directory, leaf, op, data, device)
    finally:
        os.close(directory)


def file(op, path, content):
    """The guest supervisor has already checked the action grant and the shared mount."""
    native_project._guest()
    guest.check(not native_project.project.GROUP.exists(), 'project busy')
    raw = guest.compact([op, path, content]).encode()
    guest.check(len(raw) <= guest.STREAM_BYTES, 'file operation capacity')
    result = subprocess.run(['/usr/bin/setpriv', '--nnp', sys.executable, '-IB', str(Path(__file__).resolve())],
                            **guest.role(guest.CLIENTS['pi'], native_project.project.ENV), input=raw,
                            cwd='/', capture_output=True, timeout=30, check=True)
    guest.check(not result.stderr and 0 < len(result.stdout) <= guest.STREAM_BYTES, 'file result')
    return json.loads(result.stdout)


if __name__ == '__main__':
    guest.identity(guest.CLIENTS['pi'])
    root = os.open('/src', _DIRECTORY)
    try:
        info = os.fstat(root)
        guest.check(info.st_uid == info.st_gid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
                    'unexpected file root')
        request = sys.stdin.buffer.read(guest.STREAM_BYTES+1)
        guest.check(len(request) <= guest.STREAM_BYTES, 'file operation capacity')
        print(guest.compact(_operate(root, *json.loads(request))))
    finally:
        os.close(root)
