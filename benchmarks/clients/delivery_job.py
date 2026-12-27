#!/usr/bin/python3 -IB
"""Synthetic D1 delivery control. Only the isolated worker may execute the fixed commit."""
import base64
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import attempt_wire
import delivery_fixture as fixture
import edit_job as edit
import guest
import joint_project as project
import native_shell
from workspace_view import COLLECTOR, attach

ENV = dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', HOME='/nonexistent')
# The image builder fixes this independently of the guest's mode marker.
LINKED = False
MARKER = Path('/linked-delivery')


def check_mode():
    try:
        info = MARKER.lstat()
    except FileNotFoundError:
        guest.check(not LINKED, 'missing delivery mode')
        return
    guest.check(LINKED and stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0
                and stat.S_IMODE(info.st_mode) == 0o444 and info.st_size == 2
                and MARKER.read_bytes() == b'1\n', 'invalid delivery mode')


@contextmanager
def control_for(name, allow, port):
    token = edit.token(name, allow)
    guest.check((port is not None) == LINKED, 'delivery port')
    if not LINKED:
        yield fixture.Fixture(token, allow)
        return
    import linked_delivery
    with os.fdopen(port, 'rb') as reader, os.fdopen(os.dup(port), 'wb') as writer:
        yield linked_delivery.LinkedFixture(name, allow, token, reader, writer)


def terminal(raw, allow):
    lines = raw.splitlines()
    rows = [s.split() for s in lines if s.startswith(b'OBS ')]
    expected = [[b'2', b'1', b'1', b'0'], [b'4', b'3', b'1', b'0'], [b'6', b'5', b'1', b'0' if allow else b'2']]
    guest.check([r[1:5] for r in rows] == expected and all(len(r) == 6 and r[5].isdigit() for r in rows),
                'delivery observations')
    last = (b'ATTEMPT stage=result seq=8 posts=4 replies=4 allowed=%d denied=%d '
            b'channel_failed=0 closed=1 completed=1' % (2+int(allow), int(not allow)))
    guest.check(lines[-1:] == [last] and sum(line.startswith(b'ATTEMPT ') for line in lines) == 1, 'delivery exit')


def serve(name, allow, fd, port=None):
    guest.identity(guest.DRIVER)
    progress = 0

    def authorize(*args):
        nonlocal progress
        progress += 1
        vote = control.authorize(*args)
        if args[0] == 7:
            guest.check(type(vote) is bool and vote == allow and args[4] == b'bash', 'delivery vote')
            # The supervisor sees the exact decision before the client can act.
            channel.settimeout(10)
            channel.sendall((b'Y' if vote else b'N') + args[5])
            channel.shutdown(socket.SHUT_WR)
            guest.check(channel.recv(2) == b'1' and not channel.recv(1), 'delivery grant')
        return vote

    def exchange(body):
        nonlocal progress
        progress += 1
        return control.exchange(body)

    try:
        with socket.socket(fileno=fd) as channel, control_for(name, allow, port) as control:
            counts = attempt_wire.serve(sys.stdin.buffer, sys.stdout.buffer, requests=4, max_tokens=4096,
                                        task=fixture.TASK.encode(), authorize=authorize, exchange=exchange)
        guest.check(counts == (4, 2+int(allow), int(not allow)), 'delivery count')
        facts = control.finish()
    except Exception:
        print('DELIVERY_FAIL_'+str(progress), file=sys.stderr)
        return 1
    print(guest.compact(facts), file=sys.stderr)
    return 0


def change(root, expected, token, uid, committed):
    """Before Git, or after denial, compare every entry including the original object store."""
    current = edit.snapshot(root)
    note = root / fixture.PATH
    info = note.lstat()
    digest = hashlib.sha256(f'approved readback {token}\n'.encode()).hexdigest()
    guest.check(fixture.PATH not in expected and info.st_uid == uid and info.st_nlink == 1
                and stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                and current.pop(fixture.PATH)[1] == digest, 'delivery note')
    if committed:
        def contents(tree):
            return {p: tree[p] for p in tree if not p.startswith('.git/')}
        guest.check(contents(current) == contents(expected) and current != expected, 'delivery files')
    else:
        guest.check(current == expected, 'delivery drift')
    return digest


def respond(votes, client, uid, allow, token, baseline):
    from native_project import run as execute
    with votes.makefile('rb') as reader:
        decision = reader.read(65538)
    guest.check(decision[:1] == (b'Y' if allow else b'N') and native_shell.supported(decision[1:])
                and json.loads(decision[1:])['command'] == fixture.COMMAND, 'delivery permission')
    command = Path('/joint-command')
    info = command.lstat()
    guest.check(info.st_uid == 0 and stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o444
                and command.read_bytes() == fixture.COMMAND.encode(), 'delivery command')
    root = Path('/src')
    change(root, baseline, token, uid, False)
    note = (Path('/mnt/app')/fixture.PATH).lstat()
    guest.check(os.path.samestat((root/fixture.PATH).lstat(), note)
                and note.st_uid == note.st_gid == project.IDENTITY and stat.S_IMODE(note.st_mode) == 0o600,
                'delivery mapped file')
    # Independently confirm project readback with Git read-only.
    status, observed = execute('cat .mu-control-note', 5000)
    guest.check(status == 0 and observed == f'approved readback {token}\n'.encode(), 'project readback')
    tip = None

    def approved(script, remaining):
        nonlocal tip
        guest.check(remaining >= 5000, 'delivery time')
        print('DELIVERY_APPROVED', flush=True)
        tip = project.commit(script, uid, token)
        guest.check(not project.GROUP.exists() and re.fullmatch(rb'[0-9a-f]{40}\n', tip), 'delivery drain')
        return 0, tip

    with native_shell.Approval(uid, client.pid, decision[1:], allow, time.monotonic_ns()+10_000_000_000) as approval:
        votes.sendall(b'1')
        votes.shutdown(socket.SHUT_WR)
        if allow:
            guest.check(approval.dispatch(approved) == (0, 41), 'delivery response')
    return tip[:-1].decode() if tip else None


def run(name, allow):
    uid = guest.CLIENTS[name]
    root = Path('/src')
    guest.check(Path.cwd() == root and os.path.samefile(root, '/mnt/app') and root.stat().st_uid == root.stat().st_gid == uid
                and os.statvfs(root/'.git').f_flag & os.ST_RDONLY
                and not os.statvfs(root).f_flag & os.ST_RDONLY and not os.path.lexists(root/fixture.PATH),
                'delivery mount')
    baseline = edit.snapshot(root)
    token = edit.token(name, allow)
    prefix = ['/usr/bin/setpriv', '--nnp']
    command = prefix + [f'/tmp/build-{name}/attempt', '4', guest.MODEL, fixture.TASK, '4096']
    votes, send = socket.socketpair()
    with votes, send, tempfile.TemporaryFile() as output, (guest.console() if LINKED else nullcontext(())) as ports:
        votes.settimeout(30)
        fd = send.fileno()
        guest.check(len(ports) == int(LINKED), 'delivery console')
        service = prefix + ['/job', 'serve-delivery', name, str(int(allow)), str(fd), *map(str, ports)]
        with subprocess.Popen(service, **guest.role(guest.DRIVER, ENV), pass_fds=(fd, *ports),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              cwd='/') as driver:
            send.close()
            try:
                with subprocess.Popen(command, **guest.role(uid, ENV), stdin=driver.stdout,
                                      stdout=driver.stdin, stderr=output) as client:
                    try:
                        tip = respond(votes, client, uid, allow, token, baseline)
                        rc = client.wait(timeout=15)
                    finally:
                        if client.poll() is None:
                            os.killpg(client.pid, signal.SIGKILL)
                            client.wait()
                driver.stdin.close()
                driver.wait(timeout=5)
                details = driver.stderr.read(4096)
                if driver.returncode:
                    if re.fullmatch(rb'DELIVERY_FAIL_[0-8]\n', details):
                        print(details.decode().strip(), flush=True)
                    raise ValueError('delivery fixture failed')
                facts = json.loads(details)
                guest.check(rc == 0 and output.tell() <= 65536 and facts['tip'] == tip, 'delivery client')
                output.seek(0)
                terminal(output.read(), allow)
            finally:
                if driver.poll() is None:
                    driver.kill()
    print('DELIVERY_CLOSED', edit.label(name, allow), guest.compact(facts), flush=True)


def collect(name, allow):
    """Read the frozen worktree under a third identity. Never manufacture a commit."""
    output = Path('/mnt/collection-output/collection')
    guest.check(os.statvfs('/mnt/app').f_flag & os.ST_RDONLY and not project.GROUP.exists(), 'delivery unfrozen')
    script = Path('/collect.sh').read_text()
    cmd = ['/usr/bin/setpriv', '--nnp', '/usr/sbin/chroot', '--userspec=1011:1011',
           '--groups=', '/mnt', '/bin/bash', '-eu', '-c', script, 'collect', '/app', '/collection-output']
    process = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=30, env=ENV)
    guest.check(process.returncode == 0, 'delivery collector')
    receipt = output/'receipt.json'
    bundle = output/'candidate.bundle'
    info = receipt.lstat()
    guest.check(info.st_uid == COLLECTOR and stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 1024,
                'delivery receipt')
    body = receipt.read_bytes()
    guest.check(body.endswith(b'\n') and len(body.splitlines()) == 1, 'delivery record')
    data = b'-'
    if allow:
        info = bundle.lstat()
        guest.check(info.st_uid == COLLECTOR and stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 32768,
                    'delivery bundle')
        data = base64.b64encode(bundle.read_bytes())
    else:
        guest.check(not os.path.lexists(bundle), 'delivery denied bundle')
    print('DELIVERY_COLLECTED', edit.label(name, allow), body[:-1].decode(), data.decode(), flush=True)


def main(args):
    check_mode()
    guest.MU_TARGET = 'attempt'
    if not args:
        return guest.main(after_build=edit.start)
    guest.check(sys.platform == 'linux' and Path('/suite').read_text() == 'r41\n'
                and 'rdinit=/init' in Path('/proc/cmdline').read_text().split()
                and Path('/privileged').is_file() and sorted(os.listdir('/sys/class/net')) == ['lo']
                and Path('/proc/self/cgroup').read_text() == '0::/suite\n', 'delivery guest')
    op, name, vote, *extra = args
    allow = vote == '1'
    guest.check(vote in ('0', '1') and (name, allow) in edit.CASES, 'delivery case')
    if op == 'serve-delivery':
        guest.check(len(extra) == 1+int(LINKED), 'delivery descriptors')
        return serve(name, allow, *map(int, extra))
    project._guest()
    guest.check(not extra, 'delivery arguments')
    if op in ('view-client', 'view-collector'):
        tag = edit.label(name, allow)
        attach(tag, collector=op == 'view-collector')
        print('DELIVERY_VIEW', tag, op, flush=True)
        return 0
    if op == 'trial':
        return run(name, allow)
    guest.check(os.statvfs('/work').f_flag & os.ST_RDONLY, 'delivery writable')
    if op == 'collect':
        return collect(name, allow)
    guest.check(op == 'frozen', 'delivery phase')
    tag = edit.label(name, allow)
    baseline = edit.snapshot(Path('/mnt/app'))
    guest.check('.git/HEAD' in baseline, 'delivery baseline')
    stamp = hashlib.sha256(guest.compact(baseline).encode()).hexdigest()
    digest = change(Path('/work')/tag, baseline, edit.token(name, allow), project.IDENTITY, allow)
    print('DELIVERY_FROZEN', tag, len(baseline), stamp, digest, flush=True)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
