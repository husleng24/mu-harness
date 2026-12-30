"""Verify the local amd64 guest cache. Fetch missing public archives only with --prepare."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import runner_inputs as runner

# From the trixie amd64 Packages.xz pinned in tests/guest/amd64/debian.md.
# This additional package supplies the guest installer normally provided by the Linux runner.
INSTALLER = (runner.DEBIAN + 'pool/main/p/patchelf/patchelf_0.18.0-1.4_amd64.deb',
             '1d39a7973504a4a5eb4101293cca142b83055a5a0f94e1d4286ded2563289b92', 99720)
ELF_SHA256 = 'db7d1d1be4a257c75a5bae14e68c2bc825a3be3d2bc13a405436bc56272cfc37'


def _private(path):
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700 and path.resolve(strict=True) == path):
        raise ValueError('expected owner-only guest cache')


def _file(path, size):
    info = path.lstat()
    if not (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and 0 < info.st_size <= (size or 32 * 1024**2)
            and (size is None or info.st_size == size)):
        raise ValueError('invalid guest input: ' + path.name)
    return info.st_size


def patchelf(client):
    """Supply verified bytes to the offline image builder. Never execute or extract on the host."""
    _private(client)
    path = client / 'patchelf.deb'
    _, digest, size = INSTALLER
    _file(path, size)
    raw = runner.launch.checked(path, digest, size)
    with tarfile.open(mode='r:', fileobj=io.BytesIO(runner.launch.deb_payload(raw))) as archive:
        item = archive.getmember('./usr/bin/patchelf')
        if not item.isfile():
            raise ValueError('invalid guest installer')
        data = archive.extractfile(item).read()
    if hashlib.sha256(data).hexdigest() != ELF_SHA256:
        raise ValueError('unverified guest installer')
    return data


def verify(client, *, prepare=False):
    """Hash every locked archive, retaining verified files across interrupted preparations."""
    _private(client)
    files = runner.plan()
    files['patchelf.deb'] = INSTALLER
    for part in ('inputs', 'inputs/deb', 'runtime', 'cache'):
        folder = client / part
        if prepare:
            folder.mkdir(mode=0o700, exist_ok=True)
        _private(folder)

    def check(name):
        path = client / name
        _, digest, size = files[name]
        if prepare and not path.exists():
            with tempfile.TemporaryDirectory(dir=client) as tmp:
                staged = Path(tmp) / path.name
                runner.download(staged, *files[name])
                path.hardlink_to(staged)
        length = _file(path, size)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError('unverified archive: ' + path.name)
        return name, (length, digest)

    with ThreadPoolExecutor(max_workers=6) as pool:
        pins = dict(pool.map(check, files))
    encoded = json.dumps(pins, sort_keys=True, separators=(',', ':')).encode()
    return dict(archives=len(pins), bytes=sum(size for size, _ in pins.values()),
                cache_sha256=hashlib.sha256(encoded).hexdigest(),
                installer_sha256=hashlib.sha256(patchelf(client)).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path)
    parser.add_argument('--prepare', action='store_true')
    options = parser.parse_args()
    print(json.dumps(verify(options.client.absolute(), prepare=options.prepare), sort_keys=True))
