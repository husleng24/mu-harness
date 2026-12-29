"""Independently freeze sealed inputs using fresh, offline amd64 identity probes."""
import argparse
from functools import partial
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import blind, images, registry
from goal.seal import v

BOOT = Path(__file__).resolve().parents[2]/'tests/guest/amd64/boot.py'
SECONDS = 1800
WALL = SECONDS + 60  # Include initrd construction and launcher teardown.
MAX_OUTPUT = 64 * 1024  # A valid identity transcript has only six nonempty lines.


def preflight(inputs):
    qemu = shutil.which('qemu-system-x86_64')
    v.require(qemu and Path(qemu).is_absolute() and BOOT.is_file(), 'missing guest launcher')
    entries = BOOT.with_name('alpine.lock').read_text().splitlines()
    v.require(entries, 'missing guest inputs')
    for entry in entries:
        digest, name = entry.split()
        path = inputs/name
        v.require(path.is_file() and not path.is_symlink(), 'missing guest input')
        with path.open('rb') as stream:
            v.require(images.digest(stream)[0] == 'sha256:'+digest, 'guest input drift')
    return Path(qemu).parent


def capture(command, env, failure):
    """Bound the whole launcher group, including a stalled child retaining the pipe."""
    end = time.monotonic()+WALL
    data = bytearray()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, env=env, start_new_session=True)
    try:
        with selectors.DefaultSelector() as poll:
            poll.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = end-time.monotonic()
                v.require(remaining > 0 and poll.select(remaining), 'guest timeout')
                available = MAX_OUTPUT-len(data)
                block = os.read(process.stdout.fileno(), min(8192, available+1))
                if not block:
                    break
                data.extend(block[:available])
                v.require(len(block) <= available, 'guest output limit')
        v.require(process.wait(timeout=end-time.monotonic()) == 0, 'guest not confirmed')
        return bytes(data)
    except BaseException:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
        with failure.open('xb') as private:
            private.write(data)
        raise
    finally:
        process.stdout.close()


def transcript(raw):
    # QEMU TCG writes these two feature notices to boot.py's combined pipe
    # before the first serial line. Never filter lines from the guest.
    prefix = b"qemu-system-x86_64: warning: TCG doesn't support requested feature: CPUID."
    notices = {prefix+b'01H:EDX.ht [bit 28]': 2, prefix+b'80000001H:ECX.cmp-legacy [bit 1]': 2}
    lines = raw.splitlines(keepends=True)
    if len(lines) >= 2 and lines[1].startswith(b'INITRD '):
        while len(lines) > 2 and notices.get(line := lines[2].rstrip(b'\r\n')):
            notices[line] -= 1
            del lines[2]
    return b''.join(lines)


def probe(inputs, binary_dir, disk, job):
    """Only accept the fixed observation program with one new correlation nonce."""
    nonce, = re.findall(rb'^NONCE=([0-9a-f]{64})$', job, re.M)
    v.require(job == blind.PROBE.replace(b'@NONCE@', nonce), 'unexpected observation job')
    blind.private(disk.parent)
    v.require(disk.is_file() and not disk.is_symlink() and not disk.stat().st_mode & 0o222,
              'read-only disk required')
    with tempfile.TemporaryDirectory(dir=disk.parent) as tmp:
        script = Path(tmp)/'probe'
        script.write_bytes(job)
        env = dict(PATH=str(binary_dir)+':/usr/bin:/bin', LC_ALL='C', HOME=tmp, TMPDIR=tmp)
        command = [sys.executable, '-IB', BOOT, '--inputs', inputs, '--disk', disk, '--job', script,
                   '--memory', '8192', '--cpus', '2', '--timeout', str(SECONDS)]
        raw = capture(command, env, disk.parent/'boot.failed')
        with (disk.parent/'boot.raw').open('xb') as private:
            private.write(raw)
        return transcript(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('manifest', 'archive', 'locked', 'history', 'expected', 'cache', 'index_sha256', 'crane', 'store'):
        parser.add_argument(key, type=str if key in ('expected', 'index_sha256') else Path)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--discard-reproducible-disks', action='store_true',
                        help='Re-export and compare each disk before discarding it')
    args = vars(parser.parse_args(argv))
    try:
        inputs = args.pop('inputs').resolve(strict=True)
        observer = partial(probe, inputs, preflight(inputs))
        # Only the already indexed, read-only branch of the registry is allowed.
        v.fingerprint(args['index_sha256'])
        keys = ('manifest', 'archive', 'locked', 'history', 'expected', 'cache', 'crane')
        local = registry.descriptors(*(args[k] for k in keys), index=args['index_sha256'], download=False)
        v.require(local['missing_bytes'] == 0, 'missing image layers')
        summary = blind.freeze(**args, probe=observer)
    except (Exception, KeyboardInterrupt):
        # Archive keys, guest text and filesystem errors may identify the task.
        parser.error('observation failed, no confirmed draft')
    print(v.canonical(summary))


if __name__ == '__main__':
    main()
