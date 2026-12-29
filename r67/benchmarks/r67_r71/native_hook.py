#!/usr/bin/python3 -IB
"""Inert Codex shell and official pre/post hook endpoint in the private client namespace."""
import os
from pathlib import Path
import socket
import stat
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, '/r71/clients')


def main(argv):
    import cli_stream
    import codex_bridge as bridge
    import codex_feedback
    import codex_observation
    import guest
    import native_shell

    guest.identity(bridge.UID)
    guest.check(sys.platform == 'linux' and sys.flags.isolated and Path('/privileged').is_file()
                and Path('/suite').read_bytes() == b'r71\n'
                and b'rdinit=/init' in Path('/proc/cmdline').read_bytes().split()
                and Path('/proc/self/cgroup').read_bytes() == b'0::/suite\n' and Path.cwd() == Path('/src')
                and os.path.samefile('/bin/bash', '/proof-shell'), 'dedicated R71 client required')
    if not bridge.is_hook(argv):
        # A regular read, never a second interpreter. The authenticated
        # supervisor issues exactly one foreground check on a matching open.
        result = codex_observation.read(argv[-1])
        guest.check(sys.stdout.buffer.write(result[1:]) == len(result)-1, 'incomplete observation')
        sys.stdout.buffer.flush()
        return result[0]
    info = os.lstat(bridge.SOCKET)
    guest.check(stat.S_ISSOCK(info.st_mode) and info.st_uid == 0 and info.st_gid == bridge.UID
                and stat.S_IMODE(info.st_mode) == 0o660, 'unverified listener')
    data = sys.stdin.buffer.read(guest.BODY_BYTES+1)
    guest.check(0 < len(data) <= guest.BODY_BYTES, 'invalid hook')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        stream = cli_stream.Stream(peer, time.monotonic_ns()+600_000_000_000)
        peer.settimeout(stream.remaining())
        peer.connect(bridge.SOCKET)
        pid, uid, gid = native_shell._credentials(peer)
        guest.check(pid > 1 and uid == gid == 0, 'unverified supervisor')
        stream.send(b'H'+data)
        peer.shutdown(socket.SHUT_WR)
        answer = stream.receive(5)
        peer.settimeout(stream.remaining())
        guest.check(not peer.recv(1) and answer in (b'allow', b'deny'), 'unconfirmed decision')
    if answer == b'deny':
        print(codex_feedback.DENIAL, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(tuple(sys.argv)))
    except Exception as error:
        # Synthetic controls may classify an unavailable helper by the
        # failing line in this file. Never emit a path or exception text.
        point = ''
        try:
            job = Path('/job').read_bytes()
        except OSError:
            job = None
        if job == b'#!/bin/sh\nexec /usr/bin/python3 -IBS /r71/r67_r71/native_control.py\n':
            cursor = error.__traceback__
            while cursor:
                if cursor.tb_frame.f_code is main.__code__:
                    point = f' {cursor.tb_lineno} {getattr(error, "errno", 0) or 0}'
                    break
                cursor = cursor.tb_next
        print('unavailable R71 operation'+point, file=sys.stderr)
        sys.exit(2)
