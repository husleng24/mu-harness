"""Reconstruct the original Linux CTest names without running a test or a model."""
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT/'benchmarks'))

from verify_goal import names, require, sha
from r67_r71 import calibration, desktop, local_platform, prepare_hosted, trial_runner

SCRIPT = 'f428d4400172d603307171b935929a7550f81ae2d99e8bcc72c880c1cb1002c2'
COUNTS = {'release': 125, 'sanitizers': 86, 'no_store': 41, 'env': 3}
JOB = b'''#!/usr/bin/python3 -IB
import json, os, subprocess
from pathlib import Path

os.setgroups([])
os.setgid(1000)
os.setuid(1000)
os.environ['HOME'] = '/tmp/home'
for suite, flags in json.loads(Path('/configs').read_bytes()).items():
    dest = '/tmp/'+suite
    subprocess.run(['cmake', '-S', '/src', '-B', dest, '-G', 'Unix Makefiles', *flags], check=True)
    data = subprocess.check_output(['ctest', '--test-dir', dest, '--show-only=json-v1'])
    for t in json.loads(data)['tests']:
        print('INVENTORY', suite, t['name'])
'''


def inputs():
    # Use the same configure lines as the archived runner, with no shell evaluation.
    script = Path(__file__).with_name('linux_baseline.sh').read_bytes()
    require(sha(script) == SCRIPT, 'different baseline command')
    flags = {}
    for line in script.decode().replace('\\\n', ' ').splitlines():
        if line.startswith('build '):
            _, key, *args = shlex.split(line)
            flags[{'debug': 'sanitizers', 'no-store': 'no_store'}.get(key, key)] = args
    require(flags.keys() == COUNTS.keys(), 'missing baseline configuration')
    data = prepare_hosted._git(ROOT, 'archive', '--format=tar', prepare_hosted.SOURCE, '--',
                               ':!docs', ':!.github', ':!.pi')
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        for item in archive:
            if item.isdir():
                continue
            require(item.isfile(), 'invalid baseline source')
            files[item.name] = (0o100755 if item.mode & 0o111 else 0o100644, archive.extractfile(item).read())
    return files, flags


def reconstruct(deployment):
    files, flags = inputs()
    matrix = trial_runner.matrix
    manifest = trial_runner.inventory(files)
    with calibration._system(deployment.client, files, manifest, deployment.local) as parts:
        args, folder, stream, _, seen = parts
        args[args.index('file:receipt')] = 'null'
        image = matrix.launch.Initramfs(stream)
        image.seen = seen
        image.add('suite', 0o100644, b'r66-inventory\n')
        image.add('privileged', 0o100600)
        image.add('configs', 0o100644, matrix.canonical(flags))
        image.add('job', 0o100755, JOB)
        image.finish()
        stream.flush()
        raw, code = calibration._boot(args, folder, stream.fileno(), local=deployment.local)
    report = matrix.summary(raw, code)
    require(matrix.complete(report), 'unconfirmed inventory guest '+str(report['observed']))
    suites = {name: [] for name in COUNTS}
    for line in raw.splitlines():
        if line.startswith(b'INVENTORY '):
            _, suite, name = line.decode('ascii').split()
            suites[suite].append(name)
    require({k: len(v) for k, v in suites.items()} == COUNTS, 'different Linux baseline counts')
    return dict(source=prepare_hosted.SOURCE, script_sha256=SCRIPT, platform=deployment.binding(),
                manifest_sha256=sha(matrix.canonical(manifest)), job_sha256=sha(JOB),
                suites={key: names(rows) for key, rows in suites.items()})


if __name__ == '__main__':
    runner = desktop.screening_runner.Runner(desktop.ROOT_EVIDENCE, ROOT/'build-r67/public')
    with desktop.record._locked(runner.base):
        runner._consent()
        require(not os.path.lexists(runner.pending), 'unresolved screening')
        deployment = local_platform.measure(runner.root)
        require(runner._demo() == deployment.platform_sha256, 'different screening platform')
        result = reconstruct(deployment)
        require(local_platform.measure(runner.root) == deployment, 'changed inventory platform')
        print(json.dumps(result, indent=2, sort_keys=True))
