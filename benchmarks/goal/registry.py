"""Anonymous read of the pinned public DeepSWE registry. Never print task identifiers."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import blind, images
from goal.seal import v, smoke


class StorageError(ValueError):
    """Aggregate capacity only. This message is safe to report outside the preparer."""


def acquire(cache, name, image, kind, crane):
    path = cache / (name+'-'+kind+'.json')
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=cache) as home:
            part = Path(home)/'descriptor'
            with part.open('xb') as out:
                subprocess.run([crane, kind, image], env=dict(PATH='/bin:/usr/bin', HOME=home),
                               stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                               check=True, timeout=120)
            os.link(part, path)
    return path


def descriptors(manifest, archive, locked, history, expected, cache, crane, *, index=None, download=False):
    stamp, _, _, tasks, _ = blind.registered(manifest, archive, locked, history)
    v.require(stamp == expected and crane.is_absolute() and crane.is_file(), 'unregistered input')
    blind.private(cache)
    target = cache/'index.json'
    if index is None:
        v.require(not download and not target.exists(), 'index already present or not approved')
    else:
        v.require(v.sha(target.read_bytes()) == index, 'changed index')
    specs, hashes = {}, {}
    for item in tasks.values():
        name, image = item['row']['id'], item['image']
        v.require(re.fullmatch('[a-z0-9-]+', name)
                  and re.fullmatch(re.escape(images.REGISTRY)+r':[a-z0-9._-]+', image), 'wrong source')
        if index is None:
            for kind in ('manifest', 'config'):
                acquire(cache, name, image, kind, crane)
        raw = (cache/(name+'-manifest.json')).read_bytes()
        identity = v.parse(raw)['config']['digest'].removeprefix('sha256:')
        v.fingerprint(identity)
        if name in v.D:
            v.require(identity == smoke.TASKS[name][1], 'diagnostic mismatch')
        specs[name] = dict(image=image, expected_image_sha256=identity)
        hashes[image] = v.sha(raw)
    content = v.canonical(hashes).encode()
    if index is not None:
        v.require(index == v.sha(content), 'cached manifest drift')
    info, layers = images.catalog(cache, specs)
    v.require(len(info) == 9 and all(entry['architecture'] == 'amd64' for entry in info.values()),
              'unsupported guest')
    missing = sum(value[0] for key, value in layers.items() if not (cache/key[7:]).exists())
    summary = dict(index_sha256=v.sha(content), images=len(info), layers=len(layers),
                   compressed_bytes=sum(value[0] for value in layers.values()),
                   missing_bytes=missing, verified_blobs=False)
    if index is None:
        with target.open('xb') as out:
            out.write(content)
    if download:
        required = missing + v.parse(images.SOURCE.read_bytes())['storage_mb'] * 1024**2
        free = shutil.disk_usage(cache).free
        if free < required:
            raise StorageError(f'storage required={required} available={free} bytes')
        total = sum(images.obtain(cache, crane, pair) for pair in layers.items())
        summary.update(verified_blobs=True, missing_bytes=0, uncompressed_bytes=total)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('manifest', 'archive', 'locked', 'history'):
        cli.add_argument(key, type=Path)
    cli.add_argument('expected')
    cli.add_argument('cache', type=Path)
    cli.add_argument('crane', type=Path)
    cli.add_argument('--index')
    cli.add_argument('--download', action='store_true')
    try:
        print(v.canonical(descriptors(**vars(cli.parse_args()))))
    except StorageError as exc:
        cli.exit(1, str(exc)+'\n')
    except Exception:
        cli.exit(1, 'Registry inputs unavailable or inconsistent. No trial started.\n')


if __name__ == '__main__':
    main()
