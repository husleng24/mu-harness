#!/usr/bin/python3 -IB
"""Disposable guest only. Read one observation, never interpret command text."""
import os
import re
import stat
import sys


PREFIXES = {
    ('-c',), ('-lc',), ('-l', '-c'),
    ('--noprofile', '--norc', '-c'),
    ('--noprofile', '--norc', '-o', 'pipefail', '-c', '--'),
}


def _open_command(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def denied(reason):
    print('proof_'+reason, file=sys.stderr)
    return False


def admitted(args):
    if not args or tuple(args[:-1]) not in PREFIXES:
        return denied('flags')
    uid = os.getuid()
    if uid not in (1000, 1005, 1003, 1004) or os.geteuid() != uid:
        return denied('uid')
    if os.getcwd() != '/src':
        return denied('cwd')
    with open('/proc/self/status', 'rb') as status:
        if not any(line.split() == [b'NoNewPrivs:', b'1'] for line in status):
            return denied('nnp')
    expected = os.fsencode(args[-1])
    if not expected or b'\n' in expected or b'\r' in expected:
        return denied('multiline')
    with open('/joint-command', 'rb', opener=_open_command) as command:
        info = os.fstat(command.fileno())
        # Reject client ownership here. The outer supervisor checks guest root
        # ownership both before launch and before releasing the observation.
        if info.st_uid == uid:
            return denied('owner')
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o444:
            return denied('file')
        return command.read(len(expected)+1) == expected or denied('command')


def observation():
    with open('/run/project-observation', 'rb', opener=_open_command) as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o440
                or info.st_uid == os.getuid() or info.st_gid != os.getuid() or info.st_size != 33):
            raise ValueError('invalid project file')
        data = source.read(34)
        if not re.fullmatch(rb'[0-9a-f]{32}\n', data):
            raise ValueError('invalid observation')
        return data


def main(args):
    stage = 'admit'
    try:
        if not admitted(args):
            return 1
        stage = 'read'
        token = observation()
        stage = 'write'
        if sys.stdout.buffer.write(token) != len(token):
            return 1
        sys.stdout.buffer.flush()
        return 0
    except (OSError, ValueError) as exc:
        denied(stage + ('_denied' if isinstance(exc, PermissionError) else '_error'))
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
