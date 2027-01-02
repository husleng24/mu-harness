"""Trusted lease owner for one isolated Linux guest. Never run on a development host."""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import socket
import stat
import struct
import subprocess
import sys
import time

SOCKET = '/run/mu.sock'
RELAY = '/src/app/runtime/relay.py'
ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': '/nonexistent'}
CLIENT, WORKER = 1000, 1001
ROOT = Path('/lease')
SLOT = ROOT / 'slot'
GROUP = Path('/sys/fs/cgroup/mu')
DRIVER, CANDIDATE = GROUP / 'driver', GROUP / 'candidate'
# Bound the complete relay lifetime, including interaction and multiple commands.
WALL_SECONDS = 900
PROFILES = {'small': (32, 2048, 1, 256), 'build': (160, 8192, 4, 768)}


def require_guest():
    if (sys.platform != 'linux' or os.getuid() or os.geteuid()
            or not all(Path(p).is_file() for p in ('/privileged', '/suite', '/init', '/job', '/usr/bin/bwrap'))
            or 'rdinit=/init' not in Path('/proc/cmdline').read_text().split()
            or Path('/proc/self/cgroup').read_text() != '0::/suite\n'
            or [p.name for p in Path('/sys/class/net').iterdir()] != ['lo']):
        raise SystemExit('Requires the privileged, disconnected, disposable Linux guest')
    for name in ('/privileged', '/suite', '/init', '/job', '/usr/bin/bwrap'):
        info = os.lstat(name)
        if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022:
            raise SystemExit('Invalid guest image')


def helper(*args):
    subprocess.run(args, timeout=5, check=True, env=ENV, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def enter_driver():
    # The supervisor is single-threaded. Move just this child before dropping
    # privilege. No relay byte or worker code runs before the transition.
    (DRIVER/'cgroup.procs').write_text('0')
    os.setgroups([])
    os.setgid(WORKER)
    os.setuid(WORKER)


def populated(group):
    events = dict(line.split() for line in (group/'cgroup.events').read_text().splitlines())
    return events.get('populated') != '0'


class Lease:
    def __init__(self):
        self.have_root = self.have_group = False
        self.worker = None

    def prepare(self, profile):
        disk, inodes, cores, memory = PROFILES[profile]
        ROOT.mkdir(mode=0o755)
        self.have_root = True
        SLOT.mkdir()
        GROUP.mkdir()
        self.have_group = True
        (GROUP/'cgroup.subtree_control').write_text('+pids +cpu +memory')
        DRIVER.mkdir()
        CANDIDATE.mkdir()
        for name, value in [('cpu.max', f'{cores*100000} 100000'), ('memory.max', str(memory*1024*1024)),
                            ('memory.swap.max', '0'), ('pids.max', '64')]:
            (CANDIDATE/name).write_text(value)
        # The candidate filesystem must be distinct from both transfer directories.
        options = f'size={disk}m,nr_inodes={inodes},nodev,nosuid,mode=0700'
        helper('/usr/bin/mount', '-t', 'tmpfs', '-o', options, 'tmpfs', SLOT)
        for control in [GROUP/'cgroup.procs', CANDIDATE/'cgroup.procs', CANDIDATE/'cgroup.kill']:
            os.chown(control, WORKER, WORKER)
        for directory in [ROOT/'source', ROOT/'delivery', ROOT/'journal', *(SLOT/n for n in ('workspace','scratch','frozen','check'))]:
            directory.mkdir(mode=0o700)
            os.chown(directory, WORKER, WORKER)
        os.chown(SLOT, WORKER, WORKER)

    def run(self, profile, reader, writer):
        hangup = select.poll()
        hangup.register(reader, select.POLLRDHUP)
        deadline = time.monotonic() + WALL_SECONDS
        self.worker = subprocess.Popen(['/usr/bin/setpriv', '--nnp', '/usr/bin/python3', '-IB', RELAY, profile],
                                       cwd=ROOT, env=ENV, preexec_fn=enter_driver, stdin=reader, stdout=writer,
                                       stderr=subprocess.DEVNULL)
        while self.worker.poll() is None:
            if hangup.poll(100):
                return 'disconnect'
            if time.monotonic() >= deadline:
                return 'deadline'
        return 'exited'

    def cleanup(self):
        # Never sweep an existing path from a previous run. Even after a
        # partially failed mount, inspect the real mount point before removal.
        result = dict(started=int(self.worker is not None), empty=False, removed=False, unmounted=False,
                      pids_peak=None, memory_peak=None, cpu_usec=None)
        errors = []
        try:
            if self.have_group:
                (GROUP/'cgroup.kill').write_text('1')
                deadline = time.monotonic() + 5
                while populated(GROUP):
                    if time.monotonic() >= deadline:
                        raise TimeoutError('group drain')
                    time.sleep(0.02)
            result['empty'] = self.have_group or not GROUP.exists()
        except (OSError, ValueError):
            errors.append('drain')
        if self.worker is not None:
            try:
                self.worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                errors.append('reap')
        result['exit'] = self.worker.returncode if self.worker and self.worker.returncode is not None else 125
        if self.have_group and CANDIDATE.exists():
            try:
                for name in ('pids', 'memory'):
                    result[name+'_peak'] = int((CANDIDATE/(name+'.peak')).read_text())
                cpu = dict(line.split() for line in (CANDIDATE/'cpu.stat').read_text().splitlines())
                result['cpu_usec'] = int(cpu['usage_usec'])
            except (OSError, KeyError, ValueError):
                errors.append('counters')
        if result['empty']:
            try:
                if self.have_group:
                    for group in (CANDIDATE, DRIVER, GROUP):
                        if group.exists():
                            group.rmdir()
            except OSError:
                errors.append('cgroup')
            try:
                if self.have_root and SLOT.is_mount():
                    helper('/usr/bin/umount', SLOT)
                result['unmounted'] = not SLOT.is_mount()
                if self.have_root and result['unmounted']:
                    shutil.rmtree(ROOT)
            except (OSError, subprocess.SubprocessError, RecursionError):
                errors.append('workspace')
        result['removed'] = not os.path.lexists(ROOT) and not os.path.lexists(GROUP)
        result['ok'] = result['empty'] and result['removed'] and result['unmounted'] and not errors
        result['errors'] = errors
        return result


def send(fd, data):
    output = select.poll()
    output.register(fd, select.POLLOUT)
    deadline = time.monotonic()+5
    while data:
        if time.monotonic() >= deadline:
            raise TimeoutError('receipt')
        if not output.poll(250):
            continue
        count = os.write(fd, data)
        if not count:
            raise BrokenPipeError()
        data = data[count:]


def selection(fd):
    request = b''
    readable = select.poll()
    readable.register(fd, select.POLLIN)
    deadline = time.monotonic()+10
    while len(request) < 6:
        if time.monotonic() >= deadline:
            raise TimeoutError('selection')
        if not readable.poll(250):
            continue
        part = os.read(fd, 6-len(request))
        if not part:
            raise EOFError()
        request += part
    if request not in (b'small\n', b'build\n'):
        raise ValueError('selection')
    return request[:-1].decode('ascii')


def serve(reader, writer):
    lease = Lease()
    phase = 'selection'
    try:
        send(writer, b'MU1\n')
        profile = selection(reader)
        phase = 'prepare'
        lease.prepare(profile)
        phase = 'worker'
        phase = lease.run(profile, reader, writer)
    except (OSError, EOFError, ValueError, subprocess.SubprocessError):
        # The production channel must carry no exception text or private paths.
        phase += '_failed'
    finally:
        receipt = lease.cleanup()
    receipt['reason'] = phase
    try:
        send(writer, b'CLEAN '+json.dumps(receipt, separators=(',', ':')).encode('ascii')+b'\n')
    except OSError:
        pass  # The disconnected peer cannot infer success without its receipt.
    return receipt['ok']


def listen(max_tasks):
    require_guest()
    Path('/run').mkdir(mode=0o755, exist_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(SOCKET)
        try:
            os.chmod(SOCKET, 0o600)
            os.chown(SOCKET, CLIENT, CLIENT)
            server.listen(1)
            count = 0
            while max_tasks is None or count < max_tasks:
                peer, _ = server.accept()
                with peer:
                    _, uid, _ = struct.unpack('3i', peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if uid != CLIENT:
                        continue
                    count += 1
                    if not serve(peer.fileno(), peer.fileno()):
                        return 1
        finally:
            os.unlink(SOCKET)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--stdio', action='store_true')
    modes.add_argument('--listen', action='store_true')
    parser.add_argument('--max-tasks', type=int)
    args = parser.parse_args()
    if args.max_tasks is not None and (not args.listen or args.max_tasks < 1):
        parser.error('--max-tasks requires --listen and a positive count')
    if args.stdio:
        require_guest()
        if not Path('/stdio').is_file():
            raise SystemExit('No dedicated console')
        return int(not serve(0, 1))
    return listen(args.max_tasks)


if __name__ == '__main__':
    raise SystemExit(main())
