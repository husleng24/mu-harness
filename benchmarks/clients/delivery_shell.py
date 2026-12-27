#!/usr/bin/python3 -IB
"""Endpoint for one approved mu command. No shell evaluation on the client side."""
import os
import re
import socket
import sys

sys.path.insert(0, '/')
import joint_shell


def main(args):
    if (os.getuid() not in (1000, 1005)
            or args[:-1] != ['--noprofile', '--norc', '-o', 'pipefail', '-c', '--']
            or not joint_shell.admitted(args)):
        return 1
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(12)
        channel.connect('/run/commit.sock')
        channel.sendall(b'C')
        channel.shutdown(socket.SHUT_WR)
        with channel.makefile('rb') as reader:
            result = reader.read(42)
        if not re.fullmatch(rb'[0-9a-f]{40}\n', result):
            return 1
        sys.stdout.buffer.write(result)
        sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
