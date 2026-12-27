"""Verify the three public diagnostic images without unpacking or running project files."""
import argparse
import concurrent.futures
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


SOURCE = Path(__file__).with_name("source.json")
REGISTRY = "public.ecr.aws/d3j8x8q7/swe-bench-202605"
SHA = re.compile(r"sha256:[0-9a-f]{64}")


def require(value, reason):
    if not value:
        raise ValueError(reason)


def digest(stream):
    h = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
        size += len(block)
    return "sha256:" + h.hexdigest(), size


def catalog(directory, tasks):
    summary, layers = {}, {}
    for name, task in tasks.items():
        require(task["image"].rsplit(":", 1)[0] == REGISTRY and re.fullmatch("[a-z0-9-]+", name),
                "unexpected source")
        data = (directory / (name+"-manifest.json")).read_bytes()
        manifest = json.loads(data)
        config = (directory / (name+"-config.json")).read_bytes()
        identity = hashlib.sha256(config).hexdigest()
        require(identity == task["expected_image_sha256"] and manifest["config"]["digest"] == "sha256:"+identity
                and manifest["config"]["size"] == len(config), "config digest mismatch")
        image = json.loads(config)
        require(image["os"] == "linux" and image["rootfs"]["type"] == "layers" and
                manifest["schemaVersion"] == 2 and manifest["layers"], "unexpected image type")
        for layer, unpacked in zip(manifest["layers"], image["rootfs"]["diff_ids"], strict=True):
            key, size = layer["digest"], layer["size"]
            require(SHA.fullmatch(key) and SHA.fullmatch(unpacked) and type(size) is int and size > 0
                    and layer["mediaType"].endswith(".gzip"), "invalid layer metadata")
            require(layers.setdefault(key, (size, unpacked)) == (size, unpacked), "shared layer drift")
        summary[name] = dict(config_sha256=identity, manifest_sha256=hashlib.sha256(data).hexdigest(),
                             architecture=image["architecture"], layers=len(manifest["layers"]),
                             compressed_bytes=sum(x["size"] for x in manifest["layers"]))
    return summary, layers


def verify(path, layer, size, expected):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == size, "layer size")
    with path.open("rb") as stream:
        require(digest(stream) == (layer, size), "compressed layer digest")
    with gzip.open(path, "rb") as stream:
        actual, length = digest(stream)
    require(actual == expected, "rootfs digest")
    return length


def public_read(command, home, out, timeout):
    """Back off only on an explicit ECR throttle, before any guest is created."""
    for delay in (15, 30, 60, None):
        try:
            subprocess.run(command, stdout=out, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                           check=True, timeout=timeout, env={"PATH": "/bin:/usr/bin", "HOME": str(home)})
            return
        except subprocess.CalledProcessError as error:
            if delay is None or b"TOOMANYREQUESTS" not in (error.stderr or b"").upper():
                raise
            print("Public registry throttled, waiting", delay, "seconds", flush=True)
            out.seek(0)
            out.truncate()
            time.sleep(delay)


def obtain(directory, crane, item, *, paced=False):
    layer, (size, unpacked) = item
    path = directory / layer[7:]
    if path.exists() or crane is None:
        return verify(path, layer, size, unpacked)
    # No existing registry account or local configuration is consulted.
    with tempfile.TemporaryDirectory(dir=directory) as empty:
        part = Path(empty) / "part"
        with part.open("xb") as f:
            command = [crane, "blob", REGISTRY+"@"+layer]
            if paced:
                public_read(command, empty, f, 1200)
            else:
                subprocess.run(command, stdout=f, check=True, timeout=1200,
                               env={"PATH": "/bin:/usr/bin", "HOME": empty}, stderr=subprocess.DEVNULL)
        length = verify(part, layer, size, unpacked)
        os.link(part, path)
    return length


def inspect(directory, metadata=False, crane=None, *, paced=False):
    source = json.loads(SOURCE.read_bytes())
    summary, layers = catalog(directory, source["diagnostic"])
    result = dict(images=summary, unique_layers=len(layers), compressed_bytes=sum(v[0] for v in layers.values()),
                  verified_blobs=False)
    if not metadata:
        if crane:
            require(crane.is_absolute() and crane.is_file(), "absolute crane path required")
            pending = sum(v[0] for key, v in layers.items() if not (directory/key[7:]).exists())
            require(shutil.disk_usage(directory).free >= pending + 20480 * 1024**2, "insufficient storage")
        ordered = sorted(layers.items(), key=lambda row: row[1][0], reverse=True)
        if crane and paced:
            # ECR Public limits anonymous pulls to one per second.
            total = 0
            for row in ordered:
                time.sleep(1)
                total += obtain(directory, crane, row, paced=True)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                total = sum(pool.map(lambda row: obtain(directory, crane, row), ordered))
        result.update(uncompressed_bytes=total, verified_blobs=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--metadata", action="store_true")
    mode.add_argument("--public-crane", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.directory, args.metadata, args.public_crane), indent=2))
