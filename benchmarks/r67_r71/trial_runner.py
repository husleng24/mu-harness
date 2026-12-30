"""Boot a client and a separate grader on a disposable runner. Neither guest has a NIC."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
AMD64 = ROOT/'tests/guest/amd64'
sys.path[:0] = [str(ROOT/'benchmarks'), str(AMD64)]
from r67_r71 import calibration, cases, link, trial_console
import checked
import matrix

GRADE = b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/r67_r71/grading_guest.py\n'
NATIVE = b'#!/bin/sh\nexec /usr/bin/python3 -IBS /src/benchmarks/r67_r71/native_trial.py\n'
GRADER = calibration.SOURCES + ('app/runtime/check_delivery.py', 'benchmarks/r67_r71/grading_guest.py')


def require(ok):
    if not ok:
        raise ValueError('unconfirmed guest operation')


def sources(grader, native=None, *, commit=None):
    if commit is not None:
        from r67_r71 import product_snapshot
        require(not grader and native is None)
        return product_snapshot.sources(commit, trusted=sources(False))
    require(native is None or (not grader and native in ('pi', 'codex')))
    # The production Release preset still configures the default example
    # target with its fake adapter, even when only the mu target is built.
    files = {} if grader else {name: entry for name, entry in checked.sources().items()
                               if not name.startswith('tests/') or name in (
                                   'tests/fake_adapters.c', 'tests/fake_adapters.h')}
    support = GRADER if grader else trial_console.SOURCES
    if native:
        files = {k: v for k, v in files.items() if k.startswith('app/runtime/')}
        support += ('benchmarks/r67_r71/native_trial.py',)
    for name in support:
        item = ROOT/name
        require(item.is_file() and not item.is_symlink())
        files[name] = (0o100644, item.read_bytes())
    return files


def inventory(files):
    return {name: [mode, len(data), matrix.launch.digest(data)] for name, (mode, data) in files.items()}


@contextmanager
def image(client, data, *, attempt=None, native=None, local=None, installed=None, product=None):
    """Build a private image with either client inputs or grading records."""
    require(type(data) is bytes and 0 < len(data) <= link.BUNDLE)
    grader = attempt is not None
    require(installed is None or (not native and not grader and local is not None
            and installed.keys() == {'mu', 'mu-study'}))
    require(product is None or (local is not None and not grader and product['entry'] == (native or 'mu run')))
    require((product is not None and native is None) == (installed is not None))
    commit = product['commit'] if installed is not None else None
    files = sources(grader, native, commit=commit)
    manifest = inventory(files)
    source = matrix.launch.digest(matrix.canonical(manifest))
    if installed is not None:
        require(commit and source == product['source_sha256']
                and matrix.launch.digest(installed['mu']) == product['product_sha256']
                and matrix.launch.digest(installed['mu-study']) == product['binary_sha256'])
    with calibration._system(client, files, manifest, local) as (args, folder, stream, _, seen):
        fd = stream.fileno()
        tail = matrix.launch.Initramfs(stream)
        tail.seen = seen
        if native:
            from r67_r71 import native_image
            pin = native_image.install(tail, client/'cache', native)
            if product is not None:
                keys = ('entry', 'release', 'source_sha256', 'adapter_sha256')
                require(pin == {k: product[k] for k in keys}
                        and cases._digest([source, pin['adapter_sha256']]) == product['executor_sha256'])
            job, suite = NATIVE, b'r71\n'
        elif grader:
            job, suite = GRADE, b'r67-grading\n'
        else:
            job, suite = trial_console.JOB, b'r67-trial\n'
            if installed is not None:
                require('tmp/r67' not in seen and job.endswith(b'trial_guest.py\n'))
                for name in ('mu', 'mu-study'):
                    tail.add('tmp/r67/'+name, 0o100555, installed[name])
                job = job[:-1]+b' --installed\n'
        tail.add('job', 0o100755, job)
        tail.add('suite', 0o100644, suite)
        tail.add('privileged', 0o100600)
        if grader:
            require(type(attempt) is bytes and 0 < len(attempt) <= link.RECEIPT)
            tail.add('control', 0o100600, data)
            tail.add('attempt', 0o100600, attempt)
        else:
            tail.add('trial', 0o100600, data)
        tail.finish()
        stream.flush()
        yield args, folder, fd, source


def _diagnose(raw, phase):
    # Restricted to a synthetic deployment. Do not print any guest output.
    print('R67 synthetic stage', phase, flush=True)
    for frame, number in re.findall(rb'File "/(?:src|r71)/[^"]*/([a-z0-9_]+\.py)", line (\d+)', raw)[-5:]:
        print('R67 frame', frame.decode(), number.decode(), flush=True)
    for flag in (b'LOADER restricted compile and run verified', b'R67 binary', b'GUEST_EXIT=0'):
        if flag in raw:
            print('R67 reached', flag.decode(), flush=True)


@contextmanager
def _boot_log(args, fd, local):
    if local is not None:
        from r67_r71.local_guest import boot_log
        with boot_log(args, 1024*1024) as log:
            yield log
        return
    with os.fdopen(os.memfd_create('boot'), 'w+b') as log:
        os.fchmod(log.fileno(), 0o600)
        args[args.index('stdio')] = f'file:/proc/self/fd/{log.fileno()}'

        def finish():
            log.seek(0)
            return log.read(1024*1024+1)

        yield (fd, log.fileno()), finish


def _console(args, folder, fd, local, serve, *, timeout, diagnose=None):
    """Keep UART data provisional until both the process and the guest confirm cleanup."""
    with _boot_log(args, fd, local) as (passed, finish):
        args[args.index('file:receipt')] = 'stdio'
        deadline = time.monotonic()+timeout
        with subprocess.Popen(args, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                              stderr=subprocess.DEVNULL, pass_fds=passed,
                              env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'} if local is None else local.environment()) as child:
            try:
                raw = serve(child.stdout, child.stdin, deadline)
                code = child.wait(timeout=max(0, min(60, deadline-time.monotonic())))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                output = finish()
                if diagnose:
                    _diagnose(output, diagnose)
        require(len(output) <= 1024*1024 and matrix.complete(matrix.summary(output, code)))
        return raw, output


def trial(client, payload, session, *, native=None, diagnose=False, local=None, installed=None, product=None):
    def exchange(reader, writer, deadline):
        return trial_console.serve(reader, writer, session, deadline)

    with image(client, payload, native=native, local=local, installed=installed,
               product=product) as (args, folder, fd, pin):
        raw, _ = _console(args, folder, fd, local, exchange, timeout=10800, diagnose='trial' if diagnose else None)
        result = json.loads(raw, object_pairs_hook=cases._unique)
        require(cases._encode(result) == raw and result['launch']['manifest_sha256'] == pin
                and result['launch']['config']['entry'] == (native or 'mu run'))
        return result


def grade(client, control, result, *, diagnose=False, local=None, expected_manifest=None):
    start = time.monotonic_ns()
    attempt = cases._encode({key: result[key] for key in ('changes', 'delivery')})
    with image(client, control, attempt=attempt, local=local) as (args, folder, fd, pin):
        require(expected_manifest is None or expected_manifest == pin)
        args[args.index('file:receipt')] = 'null'
        output, code = calibration._boot(args, folder, fd, local=local)
    if diagnose:
        _diagnose(output, 'grade')
    require(matrix.complete(matrix.summary(output, code)))
    prefix = b'R67_GRADE '
    lines = [line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)]
    require(len(lines) == 1 and len(lines[0]) <= 256*1024)
    row = json.loads(lines[0], object_pairs_hook=cases._unique)
    require(cases._encode(row) == lines[0] and row['attempt_sha256'] == sha256(attempt).hexdigest()
            and row['bundle_sha256'] == sha256(control).hexdigest()
            and row['final_sha256'] == result['delivery']['final_sha256'])
    row['elapsed_ns'] = time.monotonic_ns()-start
    return row


def serve(client, entry, folder, run, pin):
    """One trusted job. The second image cannot be prepared until the first has powered off."""
    require(entry in ('mu', 'pi', 'codex'))

    def worker(kind, data, session):
        require(kind == 'trial')
        result = trial(client, data, session, native=None if entry == 'mu' else entry)
        control = session.grading_input(cases._encode(result))
        return cases._encode(grade(client, control, result))

    return link.runner(folder, run, pin, worker)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('client', type=Path)
    parser.add_argument('entry', choices=('mu', 'pi', 'codex'))
    parser.add_argument('folder', type=Path)
    parser.add_argument('run')
    parser.add_argument('pin')
    parser.add_argument('count', choices=['1'])
    params = parser.parse_args()
    try:
        proof = serve(params.client, params.entry, params.folder, params.run, params.pin)
        print('R67 link', matrix.canonical(proof).decode(), flush=True)
    except Exception:
        raise SystemExit('R67 trial stopped') from None
