"""Boot one disconnected Linux guest per authenticated calibration bundle."""
import argparse
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
AMD64 = ROOT/'tests/guest/amd64'
sys.path[:0] = [str(ROOT/'benchmarks'), str(AMD64)]
from r67_r71 import calibration_guest as guest, cases, cases_demo
import matrix

SOURCES = ('app/runtime/check_execution.py', 'app/runtime/check_collect.py', 'app/runtime/check_channel.py',
           'app/runtime/supervisor.py', 'app/runtime/client.py', 'benchmarks/r67_r71/cases.py',
           'benchmarks/r67_r71/cases_assets.py', 'benchmarks/r67_r71/calibration_guest.py')
SYNTHETIC_DEPS = '2968868f9b9b449534f6b2b0299a6de27b90d5d2e46d4f1873601c3104d53f05'
JOB = b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/r67_r71/calibration_guest.py\n'


def _require(ok):
    if not ok:
        raise ValueError('incomplete calibration')


def _receipt(raw, status, key):
    """Only a canonical guest record and verified poweroff can become a receipt."""
    _require(matrix.complete(matrix.summary(raw, status)))
    records = [line[len(guest.PREFIX):] for line in raw.splitlines() if line.startswith(guest.PREFIX)]
    _require(len(records) == 1 and len(records[0]) <= 2048)
    row = json.loads(records[0])
    _require(type(row) is dict and matrix.canonical(row) == records[0] and row.get('bundle_sha256') == key)
    pins = row.get('pins')
    _require(type(pins) is dict and set(pins) == set(cases.ARTIFACTS + cases.COUNTS)
             and all(cases._hash(pins[k]) for k in cases.ARTIFACTS)
             and all(type(pins[k]) is int and 0 < pins[k] <= 999999 for k in cases.COUNTS))
    if 'error' in row:
        _require(set(row) == {'bundle_sha256', 'pins', 'error'} and row['error'] in guest.ERRORS)
    else:
        _require(set(row) == {'bundle_sha256', 'pins', 'controls'})
        controls = row['controls']
        _require(type(controls) is dict and set(controls) == {'nop', 'oracle'})
        for counts in controls.values():
            _require(type(counts) is dict and set(counts) == {'target_passed', 'preserved_passed'})
            for group in ('target', 'preserved'):
                passed = counts[group+'_passed']
                _require(type(passed) is int and 0 <= passed <= pins[group+'_total'])
    return matrix.canonical(dict(row, cleanup=True))


def _boot(args, folder, fd, *, local=None):
    deadline = time.monotonic()+900
    with subprocess.Popen(args, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, pass_fds=(fd,) if local is None else (),
                          env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'} if local is None else local.environment()) as child:
        try:
            output = bytearray()
            while True:
                left = deadline-time.monotonic()
                if left <= 0 or not select.select([child.stdout], [], [], left)[0]:
                    raise TimeoutError('guest deadline')
                part = os.read(child.stdout.fileno(), 8192)
                if not part:
                    break
                output.extend(part)
                _require(len(output) <= 1024*1024)
            return bytes(output), child.wait(timeout=max(0, deadline-time.monotonic()))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def _diagnose(raw, status):
    """Fixed synthetic diagnostics only. Never expose a serial line or exception text."""
    lines = raw.splitlines()
    states = (('boot', lambda: bool(lines)),
              ('setup', lambda: b'LOADER restricted compile and run verified' in lines),
              ('controls', lambda: any(line.startswith(guest.PREFIX) for line in lines)),
              ('cleanup', lambda: matrix.complete(matrix.summary(raw, status))))
    print('R67 synthetic guest', *(name for name, reached in states if reached()), flush=True)


@contextmanager
def _system(client, source, manifest, local):
    """Assemble the same verified kernel and system for every role and accelerator."""
    kernel = next(pin for pin, name in map(str.split, (AMD64/'alpine.lock').read_text().splitlines())
                  if name == 'vmlinuz-virt')
    with ExitStack() as stack:
        options = {}
        if local is None:
            _require(os.getuid() != 0 and os.access('/dev/kvm', os.R_OK | os.W_OK))
            args = matrix.boot.command(8192, 2, None, kvm=True)
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            (folder/'kernel').write_bytes(matrix.launch.checked(client/'inputs/vmlinuz-virt', kernel))
            stream = stack.enter_context(os.fdopen(os.memfd_create('r67'), 'w+b'))
            os.fchmod(stream.fileno(), 0o600)
            args[args.index('initrd.cpio')] = f'/proc/self/fd/{stream.fileno()}'
        else:
            from r67_r71.local_guest import Local
            _require(type(local) is Local)
            data = matrix.launch.checked(client/'inputs/vmlinuz-virt', kernel)
            args, folder, stream, options['installer'] = stack.enter_context(local.image(matrix.boot, data, client))
        offset, seen = matrix.base_image(stream, source, manifest, client, install=True, **options)
        _require(not {'job', 'suite', 'privileged', 'control', 'trial', 'attempt'} & seen)
        yield args, folder, stream, offset, seen


@contextmanager
def worker(client, *, diagnose=False, local=None):
    """Verify the kernel and construct the read-only system prefix once per runner."""
    source = {name: (0o100644, (ROOT/name).read_bytes()) for name in SOURCES}
    manifest = {name: [mode, len(data), matrix.launch.digest(data)] for name, (mode, data) in source.items()}
    with _system(client, source, manifest, local) as (args, folder, stream, offset, seen):
        args[args.index('file:receipt')] = 'null'
        options = {} if local is None else {'local': local}

        def run(kind, bundle, session):
            _require(kind == 'calibrate' and type(bundle) is bytes and 0 < len(bundle) <= guest.assets.PAYLOAD_LIMIT)
            tail = matrix.launch.Initramfs(stream)
            tail.seen = seen.copy()
            try:
                tail.add('job', 0o100755, JOB)
                tail.add('suite', 0o100644, b'r67-calibration\n')
                tail.add('privileged', 0o100600)
                tail.add('control', 0o100600, bundle)
                tail.finish()
                stream.flush()
                raw, status = _boot(args, folder, stream.fileno(), **options)
            finally:
                stream.seek(offset)
                stream.truncate()
            if diagnose:
                _diagnose(raw, status)
            return _receipt(raw, status, sha256(bundle).hexdigest())

        yield run


def synthetic(run, raw):
    pins = cases_demo.checked(raw)
    _require(pins['deps_sha256'] == SYNTHETIC_DEPS)
    row = json.loads(run('calibrate', raw, None))
    if row.get('error') in guest.ERRORS:
        print('R67 synthetic invalid', row['error'], flush=True)
    _require(row['pins'] == pins and row.get('controls') == {
        'nop': {'target_passed': 0, 'preserved_passed': 1},
        'oracle': {'target_passed': 1, 'preserved_passed': 1}})
    print('R67 synthetic calibration PASS nop=0/1,1/1 oracle=1/1,1/1 cleanup=1', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('client', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--synthetic', type=Path)
    group.add_argument('--link', nargs=4, metavar=('FOLDER', 'RUN', 'PIN', 'COUNT'))
    options = parser.parse_args()
    with worker(options.client, diagnose=options.synthetic is not None) as run:
        if options.synthetic:
            print('R67 synthetic image ready', flush=True)
            _require(0 < options.synthetic.stat().st_size <= guest.assets.PAYLOAD_LIMIT)
            synthetic(run, options.synthetic.read_bytes())
        else:
            from r67_r71 import link
            folder, job, pin, count = options.link
            proof = link.runner(Path(folder), job, pin, run, count=int(count))
            print('R67 link', matrix.canonical(proof).decode(), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('R67 calibration stopped') from None
