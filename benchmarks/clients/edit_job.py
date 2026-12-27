#!/usr/bin/python3 -IB
"""D1 write/deny control in a disposable guest. Never invoke a project command."""
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guest
import attempt_wire

NOTE = '.mu-control-note'
CASES = [(name, vote) for name in ('mu-a', 'mu-b') for vote in (False, True)]


def snapshot(folder):
    """Return the exact relative paths, modes and content hashes, including Git metadata."""
    result = {}

    def visit(root):
        for path in root.iterdir():
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                visit(path)
                value = ''
            elif stat.S_ISLNK(info.st_mode):
                value = os.readlink(path)
            else:
                guest.check(stat.S_ISREG(info.st_mode), 'special file')
                with path.open('rb') as source:
                    value = hashlib.file_digest(source, 'sha256').hexdigest()
            result[path.relative_to(folder).as_posix()] = (info.st_mode, value)

    visit(folder)
    return result


def compare(root, base, token, allow):
    current = snapshot(root)
    guest.check(NOTE not in base, 'existing control path')
    if allow:
        note = root/NOTE
        expected = b'approved readback ' + token.encode() + b'\n'
        info = note.lstat() if NOTE in current else None
        guest.check(info and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o7133 and info.st_nlink == 1
                    and current.pop(NOTE)[1] == hashlib.sha256(expected).hexdigest(), 'unexpected note')
    guest.check(current == base, 'unapproved tree change')
    return int(allow)


def terminal(raw, allow):
    lines = raw.splitlines()
    observed = [s.split() for s in lines if s.startswith(b'OBS ')]
    guest.check(len(observed) == 2 and all(len(row) == 6 and row[-1].isdigit() for row in observed)
                and observed[0][1:5] == [b'2', b'1', b'1', b'0' if allow else b'2']
                and observed[1][1:5] == [b'4', b'3', b'1', b'0' if allow else b'1'],
                'unexpected edit observations')
    expected = (b'ATTEMPT stage=result seq=6 posts=3 replies=3 allowed=%d denied=%d '
                b'channel_failed=0 closed=1 completed=1' % (1+int(allow), int(not allow)))
    guest.check(lines[-1:] == [expected], 'unexpected edit closure')


def label(name, allow):
    return name+'-'+('yes' if allow else 'no')


def token(name, allow):
    seed = (guest.PRIVATE.parent/'proof').read_bytes()
    return hashlib.sha256(seed+label(name, allow).encode()).hexdigest()[:32]


def serve(name, allow):
    import edit_fixture
    guest.identity(guest.DRIVER)
    fixture = edit_fixture.Fixture(token(name, allow), allow)
    progress = 0

    def approve(*args):
        nonlocal progress
        progress += 1
        return fixture.authorize(*args)

    def exchange(body):
        nonlocal progress
        progress += 1
        return fixture.exchange(body)

    try:
        counts = attempt_wire.serve(sys.stdin.buffer, sys.stdout.buffer, requests=3, max_tokens=4096,
                                    task=edit_fixture.TASK.encode(), authorize=approve, exchange=exchange)
        guest.check(counts == (3, 1+int(allow), int(not allow)), 'wrong approval count')
        facts = fixture.finish()
    except Exception:
        print('EDIT_FAIL_'+str(progress), file=sys.stderr)
        return 1
    print(guest.compact(facts), file=sys.stderr)
    return 0


def run(name, allow):
    import edit_fixture
    uid = guest.CLIENTS[name]
    guest.check(Path.cwd() == Path('/src') and os.stat('/src').st_uid == uid
                and not os.statvfs('/src').f_flag & os.ST_RDONLY
                and not os.path.lexists('/src/'+NOTE), 'incorrect edit mount')
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', HOME='/nonexistent')
    prefix = ['/usr/bin/setpriv', '--nnp']
    command = prefix + [f'/tmp/build-{name}/attempt', '3', guest.MODEL, edit_fixture.TASK, '4096']
    service = prefix + ['/job', 'serve-edit', name, str(int(allow))]
    with tempfile.TemporaryFile() as output, subprocess.Popen(
            service, **guest.role(guest.DRIVER, env), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE) as driver:
        try:
            with subprocess.Popen(command, **guest.role(uid, env), stdin=driver.stdout,
                                  stdout=driver.stdin, stderr=output) as client:
                try:
                    rc = client.wait(timeout=45)
                finally:
                    if client.poll() is None:
                        os.killpg(client.pid, signal.SIGKILL)
                        client.wait()
            driver.stdin.close()
            driver.wait(timeout=5)
            details = driver.stderr.read(4096)
            if driver.returncode:
                marker = details.strip()
                if re.fullmatch(rb'EDIT_FAIL_[0-6]', marker):
                    print(marker.decode(), flush=True)
                raise ValueError('edit fixture failed')
            facts = json.loads(details)
            guest.check(rc == 0 and output.tell() <= 65536, 'edit client failed')
            output.seek(0)
            terminal(output.read(), allow)
        finally:
            if driver.poll() is None:
                driver.kill()
    print('EDIT_CLOSED', label(name, allow), guest.compact(facts), flush=True)


def frozen():
    guest.check(os.statvfs('/work').f_flag & os.ST_RDONLY, 'unfrozen edit disk')
    base = snapshot(Path('/mnt/app'))
    guest.check('.git/HEAD' in base and NOTE not in base, 'incorrect baseline')
    stamp = hashlib.sha256(guest.compact(base).encode()).hexdigest()
    print('EDIT_BASE', len(base), stamp, flush=True)
    for name, allow in CASES:
        tag = label(name, allow)
        delta = compare(Path('/work')/tag, base, token(name, allow), allow)
        print('EDIT_FROZEN', tag, delta, flush=True)


def start():
    private = guest.PRIVATE.parent / 'proof'
    private.write_bytes(Path('/joint-token').read_bytes())
    private.chmod(0o400)
    os.chown(private, guest.DRIVER, guest.DRIVER)
    return subprocess.run(['/joint-setup'], cwd='/', stdin=subprocess.DEVNULL).returncode


def main(args):
    guest.MU_TARGET = 'attempt'
    if not args:
        return guest.main(after_build=start)
    guest.check(sys.platform == 'linux' and Path('/suite').read_text() == 'r41\n'
                and 'rdinit=/init' in Path('/proc/cmdline').read_text().split()
                and Path('/privileged').is_file() and sorted(os.listdir('/sys/class/net')) == ['lo']
                and Path('/proc/self/cgroup').read_text() == '0::/suite\n', 'edit guest identity')
    if args == ['frozen'] and os.getuid() == 0:
        return frozen()
    operation, name, vote = args
    guest.check(vote in ('0', '1') and (name, vote == '1') in CASES, 'unregistered edit case')
    if operation == 'serve-edit':
        return serve(name, vote == '1')
    guest.check(operation == 'run-edit' and os.getuid() == 0, 'edit supervisor identity')
    return run(name, vote == '1')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
