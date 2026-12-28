#!/usr/bin/python3 -IB
"""Synchronous Codex hook and foreground shell handoff within a single dedicated guest."""
from contextlib import contextmanager
import os
from pathlib import Path
import select
import socket
import stat
import sys
import time

if __name__ == '__main__':
    # Both immutable helper entry points load modules from the guest root.
    sys.path.insert(0, '/')
import cli_stream
import codex_feedback
import guest
import native_project
import native_shell

UID = guest.CLIENTS['codex']
HOOK = 'exec /codex-hook'
SOCKET = '/run/codex-study.sock'
FLAGS = {('-c',), ('-lc',), ('-l', '-c'), ('--noprofile', '--norc', '-c')}


def is_hook(argv):
    """A fixed hook command can only forward a hook event. No shell interprets it here."""
    if argv == ('/codex-hook',):
        return True
    guest.check(len(argv) >= 3 and argv[0] in ('/bin/bash', '/usr/bin/bash') and argv[1:-1] in FLAGS
                and 0 < len(argv[-1].encode()) <= 65536 and '\0' not in argv[-1], 'unexpected tool entry')
    return argv[-1] == HOOK


@contextmanager
def listener():
    native_project._guest()
    native_shell._guest()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(SOCKET)
        try:
            os.chown(SOCKET, 0, UID)
            os.chmod(SOCKET, 0o660)
            server.listen(8)
            yield server
        finally:
            os.unlink(SOCKET)


def _verify(peer, parent):
    pid, uid, gid = native_shell._credentials(peer)
    guest.check(pid > 1 and uid == gid == UID and parent > 1, 'wrong hook peer')
    proc = Path('/proc')/str(pid)
    status = dict(s.split(b':\t', 1) for s in (proc/'status').read_bytes().splitlines() if b':\t' in s)
    for name, ok in (
            ('parent', int(status[b'PPid']) == parent), ('nnp', status[b'NoNewPrivs'] == b'1'),
            ('caps', int(status[b'CapEff'], 16) == 0), ('groups', not status[b'Groups'].strip()),
            ('group', (proc/'cgroup').read_bytes() == b'0::/suite\n'),
            ('cwd', os.path.samefile(proc/'cwd', '/src')), ('exe', os.path.samefile(proc/'exe', '/usr/bin/python3'))):
        if not ok:
            print('CONTROL '+name, flush=True)
    guest.check(int(status[b'PPid']) == parent and status[b'NoNewPrivs'] == b'1'
                and int(status[b'CapEff'], 16) == 0 and not status[b'Groups'].strip()
                and (proc/'cgroup').read_bytes() == b'0::/suite\n' and os.path.samefile(proc/'cwd', '/src')
                and os.path.samefile(proc/'exe', '/usr/bin/python3'), 'unexpected hook process')
    args = (proc/'cmdline').read_bytes().decode().split('\0')
    guest.check(args[:2] == ['/usr/bin/python3', '-IB'] and args[-1] == '', 'unexpected hook interpreter')
    return tuple(args[2:-1])


def _live(peer):
    poll = select.poll()
    poll.register(peer, 0)
    return not poll.poll(0)


def handle(peer, deadline, session, parent):
    """Check ownership, frame boundary, and client liveness before consuming an approval."""
    stream = cli_stream.Stream(peer, deadline)
    raw = stream.receive(guest.BODY_BYTES+1)
    peer.settimeout(stream.remaining())
    guest.check(peer.recv(1) == b'', 'extra CLI request')
    print('CONTROL hook' if raw.startswith(b'H') else 'CONTROL shell', flush=True)
    argv = _verify(peer, parent)
    for tag, same in (
            ('read', argv[-1] == 'git rev-parse HEAD'), ('stage', argv[-1] == 'git add README.md'),
            ('snapshot', 'snapshot' in argv[-1] or 'declare -' in argv[-1] or 'compgen ' in argv[-1]),
            ('login', argv[1:-1] == ('-lc',)), ('before', not session.turn), ('first', session.turn == 1),
            ('pending', bool(session.pending)), ('empty', not session.actions), ('notready', not session.ready),
            ('hookcmd', argv[-1] == HOOK), ('init', argv[-1] in (':', 'true', 'echo', 'pwd')),
            ('multiline', '\n' in argv[-1]), ('large', len(argv[-1]) > 200)):
        if same:
            print('CONTROL '+tag, flush=True)
    if len(argv) >= 3 and argv[0] not in ('/bin/bash', '/usr/bin/bash'):
        print('CONTROL argv', flush=True)
    guest.check(_live(peer), 'CLI caller gone')
    if is_hook(argv):
        guest.check(raw.startswith(b'H') and len(raw) > 1, 'missing hook')
        reply = b'allow' if session.hook(raw[1:]) else b'deny'
    else:
        guest.check(raw == b'S', 'bad command request')
        status, output = session.shell(argv[-1])
        reply = bytes([status])+output
    stream.send(reply)


def pump(exit_fd, http, server, session, parent):
    """Serialize the two sources. A client cannot exit with unclaimed work."""
    channel = http.stream.peer
    while True:
        ready, _, _ = select.select([exit_fd, channel, server], [], [], http.stream.remaining())
        if not ready:
            raise TimeoutError('Codex session expired')
        guest.check(len(ready) == 1, 'overlapping CLI requests')
        if exit_fd in ready:
            guest.check(session.ready and not session.pending and session.patch is None, 'unfinished action')
            print('CONTROL exited', flush=True)
            return
        if server in ready:
            server.settimeout(http.stream.remaining())
            peer, _ = server.accept()
            with peer:
                handle(peer, http.stream.deadline, session, parent)
        else:
            http.handle(session)


def main(argv):
    guest.identity(UID)
    guest.check(sys.platform == 'linux' and sys.flags.isolated and Path('/privileged').is_file()
                and Path('/suite').read_bytes() == b'r41\n' and Path('/cli-study').read_bytes() == b'codex\n'
                and b'rdinit=/init' in Path('/proc/cmdline').read_bytes().split()
                and Path('/proc/self/cgroup').read_bytes() == b'0::/suite\n' and Path.cwd() == Path('/src')
                and os.path.samefile('/bin/bash', '/proof-shell'), 'dedicated CLI guest required')
    info = os.lstat(SOCKET)
    guest.check(stat.S_ISSOCK(info.st_mode) and info.st_uid == 0 and info.st_gid == UID
                and stat.S_IMODE(info.st_mode) == 0o660, 'unverified guest listener')
    hook = is_hook(argv)
    data = b'S'
    if hook:
        data = b'H'+sys.stdin.buffer.read(guest.BODY_BYTES+1)
        guest.check(1 < len(data) <= guest.BODY_BYTES+1, 'invalid hook size')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        stream = cli_stream.Stream(peer, time.monotonic_ns()+600_000_000_000)
        peer.settimeout(stream.remaining())
        peer.connect(SOCKET)
        pid, user, group = native_shell._credentials(peer)
        guest.check(pid > 1 and user == group == 0, 'missing guest supervisor')
        stream.send(data)
        peer.shutdown(socket.SHUT_WR)
        reply = stream.receive(131073)
        peer.settimeout(stream.remaining())
        guest.check(not peer.recv(1), 'unexpected extra response')
    if hook:
        guest.check(reply in (b'allow', b'deny'), 'unconfirmed hook')
        if reply == b'deny':
            print(codex_feedback.DENIAL, file=sys.stderr)
            return 2
        return 0
    guest.check(sys.stdout.buffer.write(reply[1:]) == len(reply)-1, 'incomplete command feedback')
    sys.stdout.buffer.flush()
    return reply[0]


if __name__ == '__main__':
    try:
        sys.exit(main(tuple(sys.argv)))
    except Exception:
        print('unavailable guest operation', file=sys.stderr)
        sys.exit(2)
