#!/usr/bin/python3 -IBS
"""Build the frozen Linux pair in a task-free guest. The Mac only handles bytes."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import struct
import sys
import time

# One trial_console receipt frame. Fixed roles, no archive paths or compression.
HEADER = struct.Struct('!4sII32s32s32s')
SUITE = b'r67-build\n'
NAMES = ('mu', 'mu-study')


def _require(ok):
    if not ok:
        raise ValueError('unconfirmed local build')


def _elf(raw):
    # Only the existing Linux x86_64 release executable or PIE formats.
    _require(len(raw) >= 64 and raw[:7] == b'\x7fELF\x02\x01\x01')
    kind, cpu, version = struct.unpack_from('<HHI', raw, 16)
    _require(kind in (2, 3) and cpu == 62 and version == 1)


def _unpack(packet, source, limit):
    _require(HEADER.size <= len(packet) <= limit)
    tag, size, rest, manifest, first, second = HEADER.unpack_from(packet)
    _require(tag == b'mub1' and manifest == source and HEADER.size+size+rest == len(packet))
    product, study = packet[HEADER.size:HEADER.size+size], packet[HEADER.size+size:]
    _require(sha256(product).digest() == first and sha256(study).digest() == second)
    _elf(product)
    _elf(study)
    service = b'https://api.deepseek.com/chat/completions'
    marker = b'mu-r67-synthetic'
    _require(service in product and marker not in product and marker in study and service not in study)
    return dict(zip(NAMES, (product, study)))


def _source(root, inventory):
    """Check the files actually visible to the guest compiler against the host inventory."""
    seen = {}
    for path in root.rglob('*'):
        info = path.lstat()
        _require(info.st_uid == 0 and not info.st_mode & 0o022)
        if stat.S_ISDIR(info.st_mode):
            continue
        _require(info.st_mode in (0o100644, 0o100755))
        with path.open('rb') as stream:
            pin = file_digest(stream, 'sha256').hexdigest()
        seen[path.relative_to(root).as_posix()] = [info.st_mode, info.st_size, pin]
    encoded = json.dumps(seen, sort_keys=True, separators=(',', ':')).encode()
    _require(inventory.read_bytes() == encoded)
    return sha256(encoded).digest()


def _guest():
    _require(sys.platform == 'linux' and sys.flags.isolated and sys.flags.dont_write_bytecode
             and Path(__file__) == Path('/job') and Path('/suite').read_bytes() == SUITE)
    sys.path[:0] = ['/src/app/runtime', '/src/benchmarks']
    import supervisor
    supervisor.require_guest()
    from r67_r71 import guest_controls, trial_console

    directory = guest_controls.BUILD
    _require(not any(os.path.lexists(path) for path in ('/control', '/trial', '/attempt', directory)))
    source = _source(Path('/src'), Path('/manifest.json'))
    guest_controls.build()
    _require(_source(Path('/src'), Path('/manifest.json')) == source)
    remaining = trial_console.RECEIPT-HEADER.size
    files = []
    for name in NAMES:
        path = directory/name
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_mode & 0o111
                 and 0 < info.st_size <= remaining)
        with path.open('rb') as stream:
            content = stream.read(info.st_size+1)
        _require(len(content) == info.st_size)
        files.append(content)
        remaining -= len(content)
    header = HEADER.pack(b'mub1', *map(len, files), source, *(sha256(raw).digest() for raw in files))
    packet = header+b''.join(files)
    digest = sha256(packet).digest()
    with trial_console.open_peer(time.monotonic()+900) as peer:
        peer.stream.send(1, b'r', packet)
        _require(peer.stream.receive(1, b'R') == (b'R', digest))
    print('R67_BUILD', digest.hex(), flush=True)


def _receive(reader, writer, deadline, source):
    """The build port accepts one bounded frame. It has no model or approval callbacks."""
    from . import trial_console
    wire = trial_console._Stream(reader.fileno(), writer.fileno(), deadline)
    os.set_blocking(wire.reader, False)
    os.set_blocking(wire.writer, False)
    _, packet = wire.receive(1, b'r')
    files = _unpack(packet, source, trial_console.RECEIPT)
    digest = sha256(packet).digest()
    wire.send(1, b'R', digest)
    wire.deadline = min(deadline, time.monotonic()+60)
    wire._ready(True)
    _require(not os.read(wire.reader, 1))
    return files, digest


def build(deployment, *, commit=None):
    """Return the two verified ELF byte strings only after the guest and staging area are gone."""
    from . import calibration, trial_runner as runner
    from .local_platform import Deployment

    _require(type(deployment) is Deployment and deployment.local is not None)
    files = runner.sources(False, commit=commit)
    manifest = runner.inventory(files)
    source = sha256(runner.matrix.canonical(manifest)).digest()
    job = Path(__file__).read_bytes()

    def receive(reader, writer, deadline):
        return _receive(reader, writer, deadline, source)

    with calibration._system(deployment.client, files, manifest, deployment.local) as (args, folder, stream, _, seen):
        image = runner.matrix.launch.Initramfs(stream)
        image.seen = seen
        image.add('job', 0o100755, job)
        image.add('suite', 0o100644, SUITE)
        image.add('privileged', 0o100600)
        image.finish()
        stream.flush()
        (pair, digest), log = runner._console(args, folder, stream.fileno(), deployment.local, receive,
                                              timeout=900, diagnose='build')
    expected = [b'R67 built cmake', b'R67 built cmake', b'R67 built python3',
                b'R67 binary '+sha256(pair['mu-study']).hexdigest().encode(),
                b'R67_BUILD '+digest.hex().encode()]
    _require([line for line in log.splitlines() if line.startswith(b'R67')] == expected
             and b'LOADER restricted compile and run verified' in log.splitlines())
    _require(runner.inventory(runner.sources(False, commit=commit)) == manifest and Path(__file__).read_bytes() == job)
    return pair


if __name__ == '__main__':
    _guest()
