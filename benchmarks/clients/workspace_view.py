"""One ext4 worktree, separate client/project identities and a frozen collector view."""
import ctypes
import os
from pathlib import Path
import re
import signal
import stat
import subprocess

import guest
import joint_project as project

COLLECTOR = 1011
# Linux UAPI, through the pinned guest libc's mount API.
_AT_FDCWD = -100
_AT_EMPTY_PATH = 0x1000
_OPEN_TREE_CLONE = 1
_MOUNT_ATTR_IDMAP = 0x00100000
_MOUNT_ATTR_RDONLY = 1
_MOVE_MOUNT_F_EMPTY_PATH = 4


def _check_mount(raw, destination, root, frozen):
    rows = [line.split() for line in raw.splitlines()]
    rows = [r for r in rows if r[4] == destination or r[4].startswith(destination+'/')]
    flags = {'nodev', 'nosuid', 'noexec', 'ro' if frozen else 'rw'}
    guest.check(len(rows) == 1 and rows[0][3:5] == [root, destination]
                and flags <= set(rows[0][5].split(',')) and rows[0][-3:-1] == ['ext4', '/dev/vdb'],
                'unexpected workspace mount')


def _namespace(uid):
    # One namespace ID (the on-disk project owner) maps to one client or
    # collector identity. No process doing project work enters this namespace.
    pid = os.fork()
    if not pid:
        try:
            os.unshare(os.CLONE_NEWUSER)
            os.kill(os.getpid(), signal.SIGSTOP)
        finally:
            os._exit(1)
    _, status = os.waitpid(pid, os.WUNTRACED)
    guest.check(os.WIFSTOPPED(status), 'workspace namespace failed')
    try:
        proc = Path('/proc')/str(pid)
        (proc/'setgroups').write_text('deny\n')
        for name in ('uid_map', 'gid_map'):
            (proc/name).write_text(f'{project.IDENTITY} {uid} 1\n')
        return os.open(proc/'ns/user', os.O_RDONLY | os.O_CLOEXEC)
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)


def _call(result, name):
    if result < 0:
        raise OSError(ctypes.get_errno(), name)
    return result


def _directory(path, uid):
    info = os.lstat(path)
    guest.check(stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == uid
                and stat.S_IMODE(info.st_mode) == 0o700, 'workspace owner')
    return info


def _install(source, destination, uid, frozen):
    def mounts():
        return Path('/proc/self/mountinfo').read_text()

    _check_mount(mounts(), '/work', '/', frozen)
    before = _directory(source, project.IDENTITY)
    guest.check(stat.S_ISDIR(os.lstat(destination).st_mode) and
                before.st_dev == os.stat('/work').st_dev, 'workspace location')
    libc = ctypes.CDLL(None, use_errno=True)
    tree = _call(libc.open_tree(_AT_FDCWD, os.fsencode(source), _OPEN_TREE_CLONE | os.O_CLOEXEC), 'open_tree')
    try:
        ns = _namespace(uid)
        try:
            flags = _MOUNT_ATTR_IDMAP | (_MOUNT_ATTR_RDONLY if frozen else 0)
            # struct mount_attr { attr_set, attr_clr, propagation, userns_fd }
            attrs = (ctypes.c_uint64 * 4)(flags, 0, 0, ns)
            _call(libc.mount_setattr(tree, b'', _AT_EMPTY_PATH, attrs, ctypes.c_size_t(ctypes.sizeof(attrs))),
                  'mount_setattr')
        finally:
            os.close(ns)
        _call(libc.move_mount(tree, b'', _AT_FDCWD, os.fsencode(destination), _MOVE_MOUNT_F_EMPTY_PATH),
              'move_mount')
    finally:
        os.close(tree)
    try:
        _check_mount(mounts(), destination, source.removeprefix('/work'), frozen)
        after = _directory(destination, uid)
        guest.check(os.path.samestat(before, after), 'different workspace')
        for item in ('.git', '.git/HEAD'):
            raw, mapped = (os.lstat(Path(p)/item) for p in (source, destination))
            guest.check(os.path.samestat(raw, mapped) and not stat.S_ISLNK(raw.st_mode)
                        and raw.st_uid == raw.st_gid == project.IDENTITY and mapped.st_uid == mapped.st_gid == uid,
                        'workspace nested mapping')
    except BaseException:
        _call(libc.umount(os.fsencode(destination)), 'workspace unmount')
        raise


def attach(tag, *, collector):
    """Install before client startup or after the original filesystem was remounted read-only.

    The trusted caller owns the work disk exclusively and must unmount each
    successful view. Any error stops the guest, including failed cleanup.
    """
    project._guest()
    guest.check(type(tag) is str and re.fullmatch(r'(mu-a|mu-b|pi|codex)-(yes|no|study)', tag)
                and type(collector) is bool, 'workspace assignment')
    name = tag.rsplit('-', 1)[0]
    uid = COLLECTOR if collector else guest.CLIENTS[name]
    _install('/work/'+tag, '/mnt/app' if collector else '/src', uid, collector)


def collect(capacity):
    """Collect under the frozen mapped identity into an independent output directory."""
    project._guest()
    output = Path('/mnt/collection-output/collection')
    guest.check(os.statvfs('/mnt/app').f_flag & os.ST_RDONLY and not project.GROUP.exists(), 'delivery unfrozen')
    script = Path('/collect.sh').read_text()
    cmd = ['/usr/bin/setpriv', '--nnp', '/usr/sbin/chroot', '--userspec=1011:1011',
           '--groups=', '/mnt', '/bin/bash', '-eu', '-c', script, 'collect', '/app', '/collection-output']
    process = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=30, env=project.ENV)
    guest.check(process.returncode == 0, 'delivery collector')
    receipt = output/'receipt.json'
    bundle = output/'candidate.bundle'
    info = receipt.lstat()
    guest.check(info.st_uid == COLLECTOR and stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 1024,
                'delivery receipt')
    body = receipt.read_bytes()
    guest.check(body.endswith(b'\n') and len(body.splitlines()) == 1, 'delivery record')
    if not os.path.lexists(bundle):
        return body, b''
    info = bundle.lstat()
    guest.check(info.st_uid == COLLECTOR and stat.S_ISREG(info.st_mode) and 0 < info.st_size <= capacity,
                'delivery bundle')
    return body, bundle.read_bytes()
