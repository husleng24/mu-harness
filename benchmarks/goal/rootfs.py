"""Flatten one verified local image into a read-only disk. No container daemon."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

if __package__:
    from . import images
else:
    import images


def member(stream, name, data):
    item = tarfile.TarInfo(name)
    item.size = len(data)
    stream.addfile(item, io.BytesIO(data))


def pack(cache, name, task, stream):
    configs, layers = images.catalog(cache, {name: task})
    config = (cache/(name+"-config.json")).read_bytes()
    binding = configs[name]
    if "manifest_sha256" in task:
        images.require(binding["manifest_sha256"] == task["manifest_sha256"]
                       and binding["architecture"] == "amd64", "unexpected private image")
    raw = (cache/(name+"-manifest.json")).read_bytes()
    images.require(hashlib.sha256(raw).hexdigest() == binding["manifest_sha256"]
                   and hashlib.sha256(config).hexdigest() == binding["config_sha256"], "changed descriptor")
    manifest = json.loads(raw)
    ordered = [entry["digest"][7:] for entry in manifest["layers"]]
    with tarfile.open(fileobj=stream, mode="w|", bufsize=1024*1024) as archive:
        meta = [dict(Config="config.json", RepoTags=[task["image"]], Layers=ordered)]
        member(archive, "manifest.json", json.dumps(meta).encode())
        member(archive, "config.json", config)
        for key, (size, diff) in layers.items():
            path = cache/key[7:]
            images.verify(path, key, size, diff)
            item = tarfile.TarInfo(key[7:])
            item.size = size
            with path.open("rb") as data:
                archive.addfile(item, data)


def export(cache, name, crane, disk, *, task=None):
    source = json.loads(images.SOURCE.read_bytes())
    if task is None:
        task = source["diagnostic"][name]
    images.require(crane.is_absolute() and crane.is_file(), "absolute crane path required")
    images.require(shutil.disk_usage(disk.parent).free >= source["storage_mb"] * 1024**2, "image storage")
    stderr = subprocess.DEVNULL if "manifest_sha256" in task else None
    with tempfile.TemporaryDirectory(dir=disk.parent) as tmp:
        result = Path(tmp)/"rootfs"
        env = dict(PATH="/bin:/usr/bin", HOME=tmp, TMPDIR=tmp)
        with result.open("xb") as target, subprocess.Popen(["/usr/bin/gzip", "-1", "-n"],
                stdin=subprocess.PIPE, stdout=target, stderr=stderr, env=env) as compressor:
            with subprocess.Popen([crane, "export", "-", "-"], env=env,
                                  stdin=subprocess.PIPE, stdout=compressor.stdin, stderr=stderr) as child:
                compressor.stdin.close()
                pack(cache, name, task, child.stdin)
                child.stdin.close()
                images.require(child.wait() == 0, "image export failed")
            images.require(compressor.wait() == 0, "compression failed")
            target.write(b"\0" * (-target.tell() % 512))
        with result.open("rb") as data:
            sha, length = images.digest(data)
        images.require(length > 0, "empty disk")
        result.chmod(0o400)
        os.link(result, disk)
    return dict(config_sha256=task["expected_image_sha256"], disk_sha256=sha[7:], bytes=length)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("name", choices=sorted(json.loads(images.SOURCE.read_bytes())["diagnostic"]))
    cli.add_argument("crane", type=Path)
    cli.add_argument("disk", type=Path)
    args = cli.parse_args()
    print(json.dumps(export(args.cache, args.name, args.crane, args.disk)))
