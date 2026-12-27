"""One fixed D1 observation for the trusted supervisor in the disposable guest."""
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


def _expected(raw, token):
    start = json.loads(raw)
    fields = {'head': 40, 'tree': 40, 'disk_sha256': 64}
    _require(type(start) is dict and start.keys() == fields.keys()
             and all(type(start[k]) is str and len(start[k]) == size and re.fullmatch('[0-9a-f]+', start[k])
                     for k, size in fields.items()), 'invalid project identity')
    return (start['head']+'\n'+start['tree']+'\n'+token+'\n').encode()


def _namespaces():
    return {name: os.stat('/proc/self/ns/'+name).st_ino for name in ('pid', 'mnt', 'net')}


def _isolated(original, current, pid):
    _require(pid == 1 and all(original[name] != current[name] for name in ('pid', 'mnt', 'net')),
             'incomplete namespace isolation')


def _enter(libc, original):
    _isolated(original, _namespaces(), os.getpid())
    _require(Path('/proc/self/cgroup').read_text() == '0::/'+GROUP.name+'\n', 'project group')
    _require(libc.prctl(38, 1, 0, 0, 0) == 0, 'PR_SET_NO_NEW_PRIVS')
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

    proof = os.lstat('/proof')
    _require(stat.S_ISREG(proof.st_mode) and proof.st_uid == IDENTITY and stat.S_IMODE(proof.st_mode) == 0o400
             and os.statvfs('/app').f_flag & os.ST_RDONLY and os.statvfs('/app/.git').f_flag & os.ST_RDONLY
             and not os.access('/app', os.W_OK), 'project mount')
    _require(set(os.listdir('/dev')) == {'null', 'zero', 'random', 'urandom'}, 'unexpected devices')
    hidden = ('/proc/self', '/sys/fs/cgroup', '/run/project-observation', '/driver-private', '/joint-token',
              '/clients', '/src/proof', '/project.json', '/joint-command', '/privileged', '/job', '/control')
    _require(not any(os.path.lexists(name) for name in hidden), 'unexpected control path')
    os.closerange(3, os.sysconf('SC_OPEN_MAX'))
    env = dict(ENV, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_OPTIONAL_LOCKS='0',
               GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='', GIT_TERMINAL_PROMPT='0',
               GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.hooksPath', GIT_CONFIG_VALUE_0='/dev/null',
               GIT_CONFIG_KEY_1='core.fsmonitor', GIT_CONFIG_VALUE_1='false')
    script = 'git rev-parse --verify HEAD && git rev-parse --verify "HEAD^{tree}" && '+COMMAND
    os.execve('/bin/bash', ['bash', '--noprofile', '--norc', '-c', script], env)


def _helper():
    _guest()
    (GROUP/'cgroup.procs').write_text('0')
    original = _namespaces()
    libc = ctypes.CDLL(None)
    os.unshare(os.CLONE_NEWNS | os.CLONE_NEWNET | os.CLONE_NEWPID)
    # Break propagation before the first process in the new PID namespace.
    _require(libc.mount(None, b'/', None, (1 << 14) | (1 << 18), None) == 0, 'private mounts')
    pid = os.fork()
    if pid == 0:
        _enter(libc, original)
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
    GROUP.mkdir(mode=0o700)
    try:
        for name, value in LIMITS.items():
            path = GROUP/name
            path.write_text(value)
            _require(path.read_text().strip() == value, 'unconfirmed project limit')
        proc = subprocess.Popen([sys.executable, '-IB', str(Path(__file__).resolve()), 'observe'],
                                cwd='/', env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        try:
            _require(proc.wait(timeout=5) == 0, 'project process failed')
            # Only the two object IDs and the requested observation may appear.
            # A large output fills the bounded pipe and hits the same deadline.
            os.set_blocking(proc.stdout.fileno(), False)
            actual = proc.stdout.read(len(expected)+1)
            _require(actual == expected, 'unexpected project observation')
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1)
    finally:
        _drain()
    return actual[-33:]


if __name__ == '__main__':
    if sys.argv[1:] != ['observe']:
        raise SystemExit(2)
    raise SystemExit(_helper())
