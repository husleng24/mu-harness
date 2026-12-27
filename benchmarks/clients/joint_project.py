"""Fixed D1 observation and separately approved delivery in the disposable guest."""
import ctypes
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

READ = 'cat /run/project-observation'
COMMAND = 'git status --porcelain && cat /proof'
GROUP = Path('/sys/fs/cgroup/joint-project')
IDENTITY = 1010
LIMITS = {'cpu.max': '100000 100000', 'pids.max': '16', 'memory.max': str(256*1024**2),
          'memory.swap.max': '0'}
ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': '/nonexistent'}


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _guest():
    _require(sys.platform == 'linux' and os.getresuid() == (0, 0, 0) and os.getresgid() == (0, 0, 0)
             and Path('/privileged').is_file() and Path('/suite').is_file()
             and 'rdinit=/init' in Path('/proc/cmdline').read_text().split()
             and Path('/proc/self/cgroup').read_text() == '0::/suite\n'
             and os.listdir('/sys/class/net') == ['lo'], 'dedicated guest required')


def _baseline():
    path = Path('/project.json')
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
             and 0 < info.st_size <= 1024, 'invalid baseline file')
    return path.read_bytes()


def _identity(raw):
    start = json.loads(raw)
    fields = {'head': 40, 'tree': 40, 'disk_sha256': 64}
    _require(type(start) is dict and start.keys() == fields.keys()
             and all(type(start[k]) is str and len(start[k]) == size and re.fullmatch('[0-9a-f]+', start[k])
                     for k, size in fields.items()), 'invalid project identity')
    return start


def _expected(raw, token):
    start = _identity(raw)
    return (start['head']+'\n'+start['tree']+'\n'+token+'\n').encode()


def _namespaces():
    return {name: os.stat('/proc/self/ns/'+name).st_ino for name in ('pid', 'mnt', 'net')}


def _isolated(original, current, pid):
    _require(pid == 1 and all(original[name] != current[name] for name in ('pid', 'mnt', 'net')),
             'incomplete namespace isolation')


def _writable_mount(info):
    entries = [line.split() for line in info.splitlines()]
    project = [row for row in entries if row[4] == '/mnt/app' or row[4].startswith('/mnt/app/')]
    _require(len(project) == 1 and project[0][4] == '/mnt/app' and project[0][-3] == 'ext4'
             and {'rw', 'nosuid', 'nodev', 'noexec'} <= set(project[0][5].split(',')),
             'invalid delivery mount')


def _delivery_files(uid):
    root, git, note = (os.lstat(path) for path in ('/app', '/app/.git', '/app/.mu-control-note'))
    _require(os.statvfs('/').f_flag & os.ST_RDONLY and not os.path.lexists('/proof')
             and stat.S_ISDIR(root.st_mode) and uid in (1000, 1005) and root.st_uid == root.st_gid == IDENTITY
             and stat.S_IMODE(root.st_mode) == 0o700 and stat.S_ISDIR(git.st_mode) and git.st_uid == IDENTITY
             and not os.access('/app', os.W_OK) and os.access('/app/.git', os.W_OK)
             and stat.S_ISREG(note.st_mode) and note.st_uid == note.st_gid == IDENTITY
             and stat.S_IMODE(note.st_mode) == 0o600
             and note.st_nlink == 1 and os.access('/app/.mu-control-note', os.R_OK), 'invalid delivery files')


def _delivery_args():
    # Resolve only the installed fixture before chroot. The trusted baseline is
    # passed as data. Check it before staging anything, including on a replay.
    import delivery_fixture
    start = _identity(_baseline())
    script = '''set -eu
head=$(git rev-parse --verify HEAD)
tree=$(git rev-parse --verify "HEAD^{tree}")
test "$head" = "$1"
test "$tree" = "$2"
state=$(git status --porcelain=v1 --untracked-files=all)
test "$state" = '?? .mu-control-note'
blob=$(git hash-object --no-filters -- .mu-control-note)
printf '%s\\n%s\\n' "$head" "$tree"
''' + delivery_fixture.COMMAND + ''' || exit 1
committed=$(git rev-parse --verify HEAD:.mu-control-note)
test "$committed" = "$blob"
git rev-list --parents -n 1 HEAD
git diff --no-ext-diff --no-renames --name-status -z "$head" HEAD --
git status --porcelain=v1 --untracked-files=all
'''
    return [script, 'delivery', start['head'], start['tree']]


def _check_child(libc, original):
    _isolated(original, _namespaces(), os.getpid())
    _require(Path('/proc/self/cgroup').read_text() == '0::/'+GROUP.name+'\n', 'project group')
    _require(libc.prctl(38, 1, 0, 0, 0) == 0, 'PR_SET_NO_NEW_PRIVS')


def _drop():
    # Inspect the post-drop process through a trusted temporary descriptor.
    # The project root never contains the supervisor's procfs.
    with open('/proc/self/status') as status:
        os.chroot('/mnt')
        os.chdir('/app')
        os.setgroups([])
        os.setresgid(IDENTITY, IDENTITY, IDENTITY)
        os.setresuid(IDENTITY, IDENTITY, IDENTITY)
        fields = dict(line.split(':\t', 1) for line in status.read().splitlines() if ':\t' in line)
        _require(os.getresuid() == os.getresgid() == (IDENTITY,)*3 and not os.getgroups()
                 and fields['NoNewPrivs'] == '1' and all(int(fields[k], 16) == 0
                 for k in ('CapInh', 'CapPrm', 'CapEff', 'CapAmb')), 'project credentials')
    _require(set(os.listdir('/dev')) == {'null', 'zero', 'random', 'urandom'}, 'unexpected devices')
    hidden = ('/proc/self', '/sys/fs/cgroup', '/run/project-observation', '/driver-private', '/joint-token',
              '/clients', '/src/proof', '/project.json', '/joint-command', '/privileged', '/job', '/control')
    _require(not any(os.path.lexists(name) for name in hidden), 'unexpected control path')


def _environment():
    return dict(ENV, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_OPTIONAL_LOCKS='0',
                GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='', GIT_TERMINAL_PROMPT='0',
                GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.hooksPath', GIT_CONFIG_VALUE_0='/dev/null',
                GIT_CONFIG_KEY_1='core.fsmonitor', GIT_CONFIG_VALUE_1='false')


def _worktree(base):
    root, git = os.lstat(base), os.lstat(base+'/.git')
    _require(all(stat.S_ISDIR(item.st_mode) and item.st_uid == item.st_gid == IDENTITY
                 and not item.st_mode & 0o022 for item in (root, git))
             and stat.S_IMODE(root.st_mode) == 0o700 and root.st_dev == git.st_dev, 'invalid project tree')
    return root.st_dev, root.st_ino, git.st_ino


def _mounts(info):
    _writable_mount(info)
    paths = [row.split() for row in info.splitlines() if row.split()[4].startswith('/mnt/')]
    expected = {'/mnt/app', '/mnt/tmp', '/mnt/dev', *(f'/mnt/dev/{node}' for node in
                                                     ('null', 'zero', 'random', 'urandom'))}
    _require(len(paths) == len(expected) and {row[4] for row in paths} == expected,
             'unexpected project mount')
    entry = next(row for row in paths if row[4] == '/mnt/app')
    _require(entry[-2] == '/dev/vdb' and entry[3] != '/', 'unexpected project device')


def _enter_workspace(libc, original, delivery):
    _check_child(libc, original)
    _mounts(Path('/proc/self/mountinfo').read_text())
    before = _worktree('/mnt/app')
    # In this private mount namespace only, keep the index and worktree on
    # separate mounts. Exactly one is writable for the lifetime of this action.
    git = b'/mnt/app/.git'
    bind, remount, readonly, nosuid, nodev, noexec = 4096, 32, 1, 2, 4, 8
    target = b'/mnt/app' if delivery else git
    _require(libc.mount(git, git, None, bind, None) == 0 and
             libc.mount(None, target, None, bind | remount | readonly | nosuid | nodev | noexec, None) == 0,
             'project mount separation')
    _drop()
    _require(os.statvfs('/').f_flag & os.ST_RDONLY and _worktree('/app') == before, 'project root changed')
    for path, writable in (('/app', not delivery), ('/app/.git', delivery)):
        _require(bool(os.statvfs(path).f_flag & os.ST_RDONLY) != writable
                 and os.access(path, os.W_OK) == writable, 'unexpected write access')


def _enter(libc, original, uid=None):
    if uid is not None:
        args = _delivery_args()
        _enter_workspace(libc, original, True)
        _delivery_files(uid)
    else:
        _check_child(libc, original)
        args = ['git rev-parse --verify HEAD && git rev-parse --verify "HEAD^{tree}" && '+COMMAND]
        _drop()
        proof = os.lstat('/proof')
        _require(stat.S_ISREG(proof.st_mode) and proof.st_uid == IDENTITY and stat.S_IMODE(proof.st_mode) == 0o400
                 and os.statvfs('/app').f_flag & os.ST_RDONLY and os.statvfs('/app/.git').f_flag & os.ST_RDONLY
                 and not os.access('/app', os.W_OK), 'project mount')
    os.closerange(3, os.sysconf('SC_OPEN_MAX'))
    os.execve('/bin/bash', ['bash', '--noprofile', '--norc', '-c', *args], _environment())


def _isolate():
    _guest()
    (GROUP/'cgroup.procs').write_text('0')
    original = _namespaces()
    libc = ctypes.CDLL(None)
    os.unshare(os.CLONE_NEWNS | os.CLONE_NEWNET | os.CLONE_NEWPID)
    # Break propagation before the first process in the new PID namespace.
    _require(libc.mount(None, b'/', None, (1 << 14) | (1 << 18), None) == 0, 'private mounts')
    return libc, original


def _helper(uid=None):
    libc, original = _isolate()
    pid = os.fork()
    if pid == 0:
        _enter(libc, original, uid)
        os._exit(125)
    _, status = os.waitpid(pid, 0)
    return 0 if os.waitstatus_to_exitcode(status) == 0 else 1


def _drain():
    (GROUP/'cgroup.kill').write_text('1')
    deadline = time.monotonic()+2
    while True:
        events = dict(line.split() for line in (GROUP/'cgroup.events').read_text().splitlines())
        if events.get('populated') == '0':
            break
        if time.monotonic() >= deadline:
            raise TimeoutError('project group drain')
        time.sleep(0.01)
    GROUP.rmdir()


def proof(command, uid, token):
    """Return only the checked observation for the intended client after group drain.

    The supervisor owns the client assignment and the pinned read-only input disk.
    Any failure, including incomplete reclamation, forbids release of the token.
    """
    _require(type(command) is str and command == COMMAND and type(uid) is int and uid in (1000, 1005, 1003, 1004)
             and type(token) is str and re.fullmatch('[0-9a-f]{32}', token), 'invalid observation request')
    _guest()
    expected = _expected(_baseline(), token)
    actual = _run(len(expected))
    _require(actual == expected, 'unexpected project observation')
    return actual[-33:]


def commit(command, uid, token):
    """Execute only the separately approved note commit. Return exactly the new Git ID and LF.

    The caller first authenticates the client, checks the exclusive note and
    content, and retains exclusive control of the workspace throughout. Failure
    never certifies that the worktree or HEAD remained unchanged.
    """
    import delivery_fixture
    _require(type(command) is str and command == delivery_fixture.COMMAND and type(uid) is int and uid in (1000, 1005)
             and type(token) is str and re.fullmatch('[0-9a-f]{32}', token), 'invalid delivery request')
    _guest()
    start = _identity(_baseline())
    prefix = (start['head']+'\n'+start['tree']+'\n').encode()
    suffix = b' '+start['head'].encode()+b'\nA\0.mu-control-note\0'
    # The command's returned ID must match a single-parent revision listing.
    # NUL-separated status and path reject any additional change without quoting.
    actual = _run(len(prefix)+41+40+len(suffix), uid)
    tip = actual[len(prefix):len(prefix)+40]
    _require(re.fullmatch(b'[0-9a-f]{40}', tip) and tip not in (b'0'*40, start['head'].encode())
             and actual == prefix+tip+b'\n'+tip+suffix, 'unexpected project commit')
    return actual[len(prefix):len(prefix)+41]


def _limits(values):
    for name, value in values.items():
        path = GROUP/name
        path.write_text(value)
        _require(path.read_text().strip() == value, 'unconfirmed project limit')


def _run(length, uid=None):
    args = ['observe'] if uid is None else ['commit', str(uid)]
    GROUP.mkdir(mode=0o700)
    try:
        _limits(LIMITS)
        proc = subprocess.Popen([sys.executable, '-IB', str(Path(__file__).resolve()), *args],
                                cwd='/', env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL if uid is None else subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
        try:
            _require(proc.wait(timeout=5) == 0, 'project process failed')
            # A large output fills the bounded pipe and hits the same deadline.
            os.set_blocking(proc.stdout.fileno(), False)
            actual = proc.stdout.read(length+1)
            _require(actual is not None and len(actual) == length, 'unexpected project output length')
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1)
    finally:
        _drain()
    return actual


if __name__ == '__main__':
    if sys.argv[1:] == ['observe']:
        raise SystemExit(_helper())
    if sys.argv[1:] in (['commit', '1000'], ['commit', '1005']):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        raise SystemExit(_helper(int(sys.argv[2])))
    raise SystemExit(2)
