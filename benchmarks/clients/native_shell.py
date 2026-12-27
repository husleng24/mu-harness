#!/usr/bin/python3 -IB
"""Bind one approved foreground mu action to the isolated project in the study guest."""
import json
import os
from pathlib import Path
import select
import socket
import stat
import struct
import sys
import time


SOCKET = '/run/mu-shell.sock'
_FLAGS = ['--noprofile', '--norc', '-o', 'pipefail', '-c', '--']
_TIMEOUT_MS = 120000  # Frozen task defaults include process startup.
_HEADER = struct.Struct('!BI')
_OUTPUT = 131072  # native_project.run reports one bounded merged stream.


def _check(ok):
    if not ok:
        raise ValueError('invalid native shell exchange')


def _guest():
    if __package__:
        from . import joint_project
    else:
        import joint_project
    joint_project._guest()
    info = os.lstat('/run')
    _check(Path('/suite').read_bytes() == b'r41\n' and stat.S_ISDIR(info.st_mode)
           and info.st_uid == 0 and not info.st_mode & 0o022)


def _script(args):
    def unique(pairs):
        values = dict(pairs)
        _check(len(pairs) == len(values))
        return values

    _check(type(args) is bytes and 0 < len(args) <= 65536)
    proposal = json.loads(args.decode('utf-8'), object_pairs_hook=unique)
    _check(type(proposal) is dict and proposal.keys() == {'command', 'cwd'} and proposal['cwd'] == '.')
    text = proposal['command']
    _check(type(text) is str and text and b'\0' not in text.encode('utf-8'))
    return text


def supported(args):
    """Filter proposals before voting. Only root cwd and ordinary stdin are available."""
    try:
        _script(args)
        return True
    except (ValueError, RecursionError):
        return False


def _credentials(channel):
    return struct.unpack('3i', channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))


def _verify(peer, uid, parent, script):
    pid, user, group = _credentials(peer)
    _check(pid > 1 and user == group == uid)
    proc = Path('/proc') / str(pid)
    fields = dict(line.split(b':\t', 1) for line in (proc/'status').read_bytes().splitlines() if b':\t' in line)
    argv = ['/usr/bin/python3', '-IB', '/bin/bash', *_FLAGS, script]
    _check(fields[b'NoNewPrivs'] == b'1' and int(fields[b'CapEff'], 16) == 0 and not fields[b'Groups'].strip()
           and int(fields[b'PPid']) == parent and (proc/'cgroup').read_bytes() == b'0::/suite\n'
           and os.path.samefile(proc/'cwd', '/src') and os.path.samefile(proc/'exe', argv[0])
           and (proc/'cmdline').read_bytes() == b''.join(s.encode('utf-8')+b'\0' for s in argv))


class Approval:
    """One desktop bash vote, bound to one live native client in one guest.

    Enter before releasing the vote to the client. For an allow, then call
    dispatch with the isolated project runner, using delivery=True only for a
    separately reviewed Git action. A denial installs no listener. The caller
    owns request correlation, cancellation, client lifetime and final cleanup.
    deadline_ns is an absolute guest monotonic deadline. Any failure stops
    this attempt and must not be retried, including after possible effects.
    """

    def __init__(self, uid, client_pid, args, vote, deadline_ns):
        _check(type(uid) is int and uid in (1000, 1005) and type(client_pid) is int and client_pid > 1
               and type(vote) is bool and type(deadline_ns) is int)
        self._uid, self._client = uid, client_pid
        self._script = _script(args) if vote else None
        self._deadline = min(deadline_ns, time.monotonic_ns()+_TIMEOUT_MS*1_000_000)
        self._new, self._listener = True, None

    def _remaining(self):
        ms = (self._deadline-time.monotonic_ns())//1_000_000
        if ms <= 0:
            raise TimeoutError('native shell deadline')
        return ms

    def __enter__(self):
        _check(self._new)
        self._new = False
        self._remaining()
        _guest()
        if self._script is None:
            _check(not os.path.lexists(SOCKET))
            return self
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(SOCKET)
            self._listener = server
            os.chown(SOCKET, 0, self._uid)
            os.chmod(SOCKET, 0o660)
            server.listen(1)
        except BaseException:
            if self._listener is None:
                server.close()
            else:
                self._close()
            raise
        return self

    def _close(self):
        server, self._listener = self._listener, None
        try:
            server.close()
        finally:
            os.unlink(SOCKET)

    def __exit__(self, kind, value, traceback):
        if self._listener is not None:
            self._close()
            _check(kind is not None)

    def dispatch(self, run):
        """Consume a grant, verify the exact call, return (exit status, byte count)."""
        server = self._listener
        _check(server is not None)
        try:
            server.settimeout(self._remaining()/1000)
            peer, _ = server.accept()
        except BaseException:
            self._close()
            raise
        with peer:
            # Remove the rendezvous before handling even the first request.
            self._close()
            peer.settimeout(self._remaining()/1000)
            _check(peer.recv(2) == b'1')
            peer.settimeout(self._remaining()/1000)
            _check(not peer.recv(1))
            _verify(peer, self._uid, self._client, self._script)
            # SHUT_WR delimits the one-byte request. A full hangup before
            # dispatch cancels it even if that byte was already queued.
            closed = select.poll()
            closed.register(peer, 0)
            _check(not closed.poll(0))
            status, output = run(self._script, self._remaining())
            _check(type(status) is int and 0 <= status <= 255 and type(output) is bytes and len(output) <= _OUTPUT)
            peer.settimeout(self._remaining()/1000)
            peer.sendall(_HEADER.pack(status, len(output)) + output)
            self._remaining()
            return status, len(output)


def _proxy_identity():
    uid = os.getuid()
    _check(sys.platform == 'linux' and sys.flags.isolated and uid in (1000, 1005)
           and uid == os.geteuid() == os.getgid() == os.getegid() and not os.getgroups()
           and os.getcwd() == '/src' and os.path.samefile('/bin/bash', '/proof-shell')
           and Path('/suite').read_bytes() == b'r41\n' and Path('/privileged').is_file()
           and b'rdinit=/init' in Path('/proc/cmdline').read_bytes().split())


def main(args):
    """Client side of /proof-shell. Never interpret or forward script text."""
    try:
        _check(args[:-1] == _FLAGS and args[-1] and len(os.fsencode(args[-1])) <= 65536)
        _proxy_identity()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
            channel.settimeout(_TIMEOUT_MS/1000)
            channel.connect(SOCKET)
            pid, uid, gid = _credentials(channel)
            _check(pid > 1 and uid == gid == 0)
            channel.sendall(b'1')
            channel.shutdown(socket.SHUT_WR)
            with channel.makefile('rb') as stream:
                header = stream.read(_HEADER.size)
                _check(len(header) == _HEADER.size)
                status, size = _HEADER.unpack(header)
                _check(size <= _OUTPUT)
                body = stream.read(size+1)
                _check(len(body) == size)
        _check(sys.stdout.buffer.write(body) == len(body))
        sys.stdout.buffer.flush()
        return status
    except (ValueError, OSError):
        return 125


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
