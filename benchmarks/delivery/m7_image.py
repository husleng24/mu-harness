#!/usr/bin/python3 -IBS
"""Prepare an isolated CLI test deployment from the existing offline Mac x86_64 fixture."""
import gzip
from hashlib import sha256
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time


def build_worker():
    """Only /job in an empty, disconnected build guest may export a worker."""
    sys.path[:0] = ['/src/app/runtime', '/src/benchmarks']
    import supervisor
    from r67_r71 import trial_console
    supervisor.require_guest()
    for args in (['cmake', '-S', '/src', '-B', '/tmp/build', '-DCMAKE_BUILD_TYPE=Release',
                  '-DMU_BUILD_DEEPSEEK=ON', '-DMU_BUILD_STORE=ON', '-DMU_BUILD_TESTS=OFF'],
                 ['cmake', '--build', '/tmp/build', '--parallel', '4', '--target', 'mu-repository-worker']):
        subprocess.run(['setpriv', '--nnp', *args], user=1000, group=1000, extra_groups=[], cwd='/tmp',
                       env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': '/tmp/home'},
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=600, check=True)
    worker = Path('/tmp/build/mu-repository-worker').read_bytes()
    with trial_console.open_peer(time.monotonic()+180) as peer:
        peer.stream.send(1, b'r', worker)
        if peer.stream.receive(1, b'R') != (b'R', sha256(worker).digest()):
            raise ValueError('Worker acknowledgement mismatch')


def receive(reader, writer, deadline):
    from r67_r71 import trial_console
    wire = trial_console._Stream(reader.fileno(), writer.fileno(), deadline)
    os.set_blocking(wire.reader, False)
    os.set_blocking(wire.writer, False)
    _, worker = wire.receive(1, b'r')
    wire.send(1, b'R', sha256(worker).digest())
    return worker


# The loader probe runs before handing the UART to the product supervisor.
START = b'''#!/usr/bin/python3 -IB
import contextlib, os, runpy, sys
with open('/dev/null', 'w') as sink, contextlib.redirect_stdout(sink):
    runpy.run_path('/repository_setup.py')['install']()
os.execv(sys.executable, [sys.executable, '-IB', '/src/app/runtime/supervisor.py', '--stdio'])
'''


def install(destination):
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root/'benchmarks'))
    from r67_r71 import calibration, local_platform, local_inputs, trial_runner as runner
    matrix = runner.matrix
    local, client = local_platform.tools(root/'docs/acceptance/r67-r71')
    if destination.is_relative_to(root):
        raise ValueError('Choose a new deployment outside the checkout')
    sources = runner.sources(False)
    with calibration._system(client, sources, runner.inventory(sources), local) as (args, folder, stream, _, seen):
        image = matrix.launch.Initramfs(stream)
        image.seen = seen
        image.add('job', 0o100755, Path(__file__).read_bytes())
        image.add('suite', 0o100644, b'isolated-build\n')
        image.add('privileged', 0o100600)
        image.finish()
        stream.flush()
        worker, _ = runner._console(args, folder, stream.fileno(), local, receive, timeout=900)
        kernel = (folder/'kernel').read_bytes()
    if not worker.startswith(b'\x7fELF'):
        raise ValueError('Expected a Linux worker')
    destination.mkdir(mode=0o700)
    template = destination/'image'
    template.mkdir()
    (template/'kernel').write_bytes(kernel)
    (template/'architecture').write_text('x86_64\n')
    support = {path: sources[path] for path in ('app/runtime/relay.py', 'app/runtime/supervisor.py')}
    with (template/'initrd.cpio').open('xb') as file:
        with gzip.GzipFile(fileobj=file, mode='wb', compresslevel=1, mtime=0) as stream:
            _, seen = matrix.base_image(stream, support, runner.inventory(support), client)
            image = matrix.launch.Initramfs(stream)
            image.seen = seen
            image.add('job', 0o100755, START)
            image.add('tmp/build/mu-repository-worker', 0o100755, worker)
            image.add('patchelf', 0o100700, local_inputs.patchelf(client))
            image.add('repository_setup.py', 0o100600, (runner.AMD64/'repository_setup.py').read_bytes())
            image.add('suite', 0o100644, b'isolated-offline\n')
            image.add('privileged', 0o100600)
            image.add('stdio', 0o100600)
            image.finish()
    for name in ('client.py', 'isolated.py', 'isolated_git.py'):
        (destination/name).write_bytes(sources['app/runtime/'+name][1])
    launcher = destination/'qemu-system-x86_64'
    launcher.write_text('#!/bin/sh\nexport DYLD_LIBRARY_PATH='+shlex.quote(str(local.libraries))+
                        '\nexec '+shlex.join([str(local.qemu), '-L', str(local.firmware)])+' "$@"\n')
    launcher.chmod(0o700)
    print('worker', sha256(worker).hexdigest(), flush=True)


if __name__ == '__main__':
    if Path(__file__) == Path('/job'):
        build_worker()
    else:
        install(Path(sys.argv[1]).resolve())
