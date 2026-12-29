"""Trusted guest collector. Only run as the private command of check_execution."""
import os
import select
import struct
import subprocess
import sys


def collect(command):
    # The child's streams are private pipes, not the supervisor's result stream.
    # No procfs, /dev/fd or shared writer is mounted in the check namespace.
    child = subprocess.Popen(['/bin/bash', '--noprofile', '--norc', '-o', 'pipefail', '-c', '--', command],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             close_fds=True)
    out, err = bytearray(), bytearray()
    streams = {child.stdout: out, child.stderr: err}
    try:
        while streams:
            for stream in select.select(list(streams), [], [])[0]:
                part = os.read(stream.fileno(), 8192)
                if not part:
                    del streams[stream]
                elif len(out)+len(err)+len(part) > 65536:
                    raise ValueError('output capacity')
                else:
                    streams[stream].extend(part)
        code = child.wait()
        if not 0 <= code <= 255:
            raise ValueError('abnormal termination')
        sys.stdout.buffer.write(struct.pack('!BII', code, len(out), len(err)) + out + err)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
        child.stderr.close()


if __name__ == '__main__':
    if (sys.platform != 'linux' or not sys.flags.isolated or os.getuid() != 1001
            or os.path.exists('/proc') or os.path.exists('/dev/fd')
            or not os.path.isdir('/workspace') or not os.path.isdir('/scratch')
            or not os.statvfs('/workspace').f_flag & os.ST_RDONLY):
        raise SystemExit('collector requires the check namespace')
    collect(sys.argv[1])
