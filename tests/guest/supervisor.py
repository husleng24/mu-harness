#!/usr/bin/python3 -IB
"""Run as a dedicated launch.py --guest-root job only. The relay below is a test fixture."""
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import time

ROOT = Path('/sys/fs/cgroup/mu')
LEASE = Path('/lease')
SOCKET = '/run/mu.sock'


def relay(profile):
    assert os.getuid() == os.getgid() == 1001 and os.getgroups() == []
    assert Path.cwd() == LEASE and Path('/proc/self/cgroup').read_text() == '0::/mu/driver\n'
    assert 'NoNewPrivs:\t1\n' in Path('/proc/self/status').read_text()
    slot = LEASE / 'slot'
    assert os.path.ismount(slot) and (LEASE / 'source').stat().st_dev != slot.stat().st_dev
    for folder in [LEASE/'source', LEASE/'delivery', *(slot/k for k in ('workspace','scratch','frozen','check'))]:
        assert not list(folder.iterdir()) and folder.stat().st_uid == 1001
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        (folder/'private').write_bytes(b'fixture')
    build = profile == 'build'
    disk = os.statvfs(slot)
    assert disk.f_blocks*disk.f_frsize == (160 if build else 32)*1024*1024
    assert disk.f_files == (8192 if build else 2048)
    group = ROOT / 'candidate'
    for k, value in [('memory.max', '805306368' if build else '268435456'), ('memory.swap.max', '0'),
                     ('cpu.max', '400000 100000' if build else '100000 100000'), ('pids.max', '64')]:
        assert (group/k).read_text().strip() == value
    # Leave descendants in both groups to exercise teardown independently of relay exit.
    for target in (None, group):
        if os.fork() == 0:
            if target:
                (target/'cgroup.procs').write_text('0')
                # A move does not transfer memory already charged to the
                # original group. Allocate and fork after crossing the boundary.
                allocated = bytearray(1024*1024)
                os.fork()
            time.sleep(60)
            os._exit(9)
    deadline = time.monotonic()+2
    while int((group/'pids.current').read_text()) < 2:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    print('READY', flush=True)
    cmd = os.read(0, 1)
    if cmd == b'!':
        return 7
    if cmd != b'.':
        time.sleep(60)
    return 0


def client():
    def join():
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(8)
        s.connect(SOCKET)
        return s

    for profile, action in [('wrong', None), ('small', b'.'), ('build', b'!'), ('small', b''),
                            ('small', b'?'), ('build', b'.')]:
        with join() as s, s.makefile('rb') as channel:
            assert channel.readline() == b'MU1\n'
            s.sendall(profile.encode()+b'\n')
            if action is not None:
                assert channel.readline() == b'READY\n'
                if not action:
                    continue
                s.sendall(action)
            line = channel.readline()
            assert line.startswith(b'CLEAN '), line
            data = json.loads(line[6:])
            assert data['ok'] and data['empty'] and data['removed'] and data['unmounted'], data
            assert data['started'] == int(action is not None)
            if action in (b'.', b'!'):
                assert data['exit'] == (7 if action == b'!' else 0)
                assert data['pids_peak'] >= 2 and data['memory_peak'] >= 1024*1024, data
            else:
                assert data['exit'] != 0
            assert not ROOT.exists() and not LEASE.exists()
            print('supervisor', profile, data, flush=True)


def run():
    sys.path.insert(0, '/src/app/runtime')
    import supervisor as daemon
    daemon.require_guest()
    # Fail halfway through preparation, then confirm a subsequent fresh lease is possible.
    from unittest.mock import patch
    instance = daemon.Lease()
    try:
        with patch('os.chown', side_effect=PermissionError('fixture')):
            instance.prepare('small')
    except PermissionError:
        pass
    else:
        raise AssertionError('fault not observed')
    assert instance.cleanup()['ok'] and not ROOT.exists() and not LEASE.exists()
    daemon.RELAY = '/job'
    daemon.WALL_SECONDS = 2
    server = os.fork()
    if not server:
        os._exit(daemon.listen(6))
    deadline = time.monotonic()+3
    while not os.path.exists(SOCKET):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert os.stat(SOCKET).st_uid == 1000 and stat.S_IMODE(os.stat(SOCKET).st_mode) == 0o600
    with socket.socket(socket.AF_UNIX) as unauthorized:
        unauthorized.settimeout(3)
        unauthorized.connect(SOCKET)
        assert not unauthorized.recv(1)
    subprocess.run([sys.executable, '-IB', '/job', 'client'], user=1000, group=1000,
                   extra_groups=[], timeout=40, check=True)
    assert os.waitpid(server, 0)[1] == 0 and not os.path.exists(SOCKET)
    # A failed unmount must be reported and must pin the old directory.
    stuck = daemon.Lease()
    stuck.prepare('small')
    with patch.object(daemon, 'helper', side_effect=OSError('fixture')):
        unknown = stuck.cleanup()
    assert not unknown['ok'] and not unknown['unmounted'] and not unknown['removed']
    assert (LEASE/'slot').is_mount()
    rejected = daemon.Lease()
    try:
        rejected.prepare('build')
    except FileExistsError:
        pass
    else:
        raise AssertionError('stale lease reused')
    assert not rejected.cleanup()['ok'] and (LEASE/'slot').is_mount()
    subprocess.run(['/usr/bin/umount', LEASE/'slot'], check=True)
    import shutil
    shutil.rmtree(LEASE)
    print('PASS supervisor dedicated guest', flush=True)


if sys.platform != 'linux' or not Path('/suite').is_file() or not Path('/privileged').is_file():
    raise SystemExit('Dedicated test guest only')
if sys.argv[1:] == ['client'] and os.getuid() == 1000:
    client()
elif sys.argv[1:] in (['small'], ['build']) and os.getuid() == 1001:
    raise SystemExit(relay(sys.argv[1]))
elif not sys.argv[1:] and os.getuid() == 0:
    run()
else:
    raise SystemExit(2)
