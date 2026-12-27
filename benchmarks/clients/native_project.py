"""One approved D command in the uncredentialed study VM. No client or model connection."""
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if __package__:
    from . import joint_project as project
else:
    import joint_project as project

# Match the D workspace probe, including both vCPUs. Charge the child supervisor too.
LIMITS = {'cpu.max': '200000 100000', 'pids.max': '64', 'memory.max': str(512 * 1024**2),
          'memory.swap.max': '0'}
MAX_SCRIPT = 65536
MAX_TIMEOUT_MS = 120000
MAX_OUTPUT = 128 * 1024  # One foreground log. Never turn an overflow into a successful command.
_require = project._require


def _guest():
    project._guest()
    _require(Path('/suite').read_text() == 'r41\n' and Path('/sys/block/vda/ro').read_text().strip() == '1',
             'expected read-only study input')
    project._identity(project._baseline())


def _remaining(deadline):
    delay = deadline - time.monotonic_ns()
    if delay <= 0:
        raise TimeoutError('project deadline')
    return delay / 1_000_000_000


def _enter(libc, original, delivery, deadline):
    project._enter_workspace(libc, original, delivery)
    _remaining(deadline)


def _helper(mode, deadline):
    # A fresh single-threaded Python supervisor runs inside the project cgroup.
    # subprocess keeps launch errors distinct from every possible shell exit.
    _guest()
    _require(mode in ('work', 'delivery'), 'invalid project mode')
    raw = sys.stdin.buffer.read(MAX_SCRIPT + 1)
    _require(0 < len(raw) <= MAX_SCRIPT and b'\0' not in raw, 'invalid project script')
    _remaining(deadline)
    libc, original = project._isolate()
    env = dict(project._environment(), PATH='/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin', HOME='/tmp',
               GIT_CONFIG_COUNT='4', GIT_CONFIG_KEY_2='user.name', GIT_CONFIG_VALUE_2='study',
               GIT_CONFIG_KEY_3='user.email', GIT_CONFIG_VALUE_3='study@local')
    # Only the trusted supervisor owns stdout. Both shell streams share stderr.
    code = subprocess.call(['/bin/bash', '--noprofile', '--norc', '-o', 'pipefail', '-c', '--', raw],
                           stdin=subprocess.DEVNULL, stdout=2, stderr=2, close_fds=True, env=env,
                           preexec_fn=lambda: _enter(libc, original, mode == 'delivery', deadline))
    _require(0 <= code <= 255 and os.write(1, bytes([code])) == 1, 'unconfirmed project exit')


def _result(proc, deadline):
    output = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stderr, selectors.EVENT_READ)
        while True:
            if not selector.select(_remaining(deadline)):
                raise TimeoutError('project output deadline')
            chunk = os.read(proc.stderr.fileno(), min(65536, MAX_OUTPUT+1-len(output)))
            if not chunk:
                break
            output.extend(chunk)
            if len(output) > MAX_OUTPUT:
                raise OverflowError('project output limit')
    _require(proc.wait(timeout=_remaining(deadline)) == 0, 'project helper failed')
    os.set_blocking(proc.stdout.fileno(), False)
    result = proc.stdout.read(2)
    _require(result and len(result) == 1, 'missing project status')
    return result[0], bytes(output)


def run(script: str, timeout_ms: int, *, delivery=False) -> tuple[int, bytes]:
    """Execute one exact, separately approved script under /app in the disposable guest.

    The trusted supervisor owns authorization, cancellation and exclusive access.
    Authenticate the client and match script, working directory, permissions and
    remaining time before this call. Prepare an unaliased Git directory from the
    pinned disk and prevent client writes to it. Only a separate Git grant for
    the reviewed changes may set delivery=True. This switches write access from
    the worktree to .git. It does not certify the resulting commit.

    Return the actual exit code and merged bytes only after group reclamation.
    Deadline (1..120000 ms), capacity, launch, signal or cleanup errors stop
    the attempt. Never retry or infer that the worktree was left unchanged.
    """
    _require(type(timeout_ms) is int and 1 <= timeout_ms <= MAX_TIMEOUT_MS and type(delivery) is bool
             and type(script) is str and 0 < len(script) <= MAX_SCRIPT and '\0' not in script,
             'invalid project action')
    deadline = time.monotonic_ns() + timeout_ms * 1_000_000
    raw = script.encode('utf-8')
    _require(len(raw) <= MAX_SCRIPT, 'project argument capacity')
    _guest()
    mode = 'delivery' if delivery else 'work'
    project.GROUP.mkdir(mode=0o700)
    try:
        project._limits(LIMITS)
        # No project data in the supervisor's argv or environment.
        with os.fdopen(os.memfd_create('study-command'), 'w+b') as source:
            _require(source.write(raw) == len(raw), 'project argument transfer')
            source.seek(0)
            _remaining(deadline)
            proc = subprocess.Popen([sys.executable, '-IB', str(Path(__file__).resolve()), mode, str(deadline)],
                                    cwd='/', env=project.ENV, stdin=source, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, close_fds=True, start_new_session=True)
            try:
                result = _result(proc, deadline)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=1)
                proc.stdout.close()
                proc.stderr.close()
    finally:
        project._drain()
    _remaining(deadline)
    return result


if __name__ == '__main__':
    try:
        _helper(sys.argv[1], int(sys.argv[2]))
    except Exception:
        sys.exit(1)
