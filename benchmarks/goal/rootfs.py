"""Flatten one verified local image into a read-only disk. No container daemon."""
import argparse
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import zlib
import tarfile
import tempfile
import time

if __package__:
    from . import images
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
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


STREAM_SECONDS = 1800


def compare_stream(stream, original):
    """Drain the complete compressed export and compare the sector-padded disk."""
    h = hashlib.sha256()
    length = matched = 0

    def compare(block):
        nonlocal length, matched
        h.update(block)
        same = original.read(len(block)) == block
        if same and matched == length:
            matched += len(block)
        length += len(block)

    while block := stream.read(1024*1024):
        compare(block)
    images.require(length > 0, "empty compressed stream")
    padding = -length % 512
    if padding:
        compare(bytes(padding))
    eof = not original.read(1)
    return dict(disk_sha256=h.hexdigest(), bytes=length, padding_bytes=padding,
                compared_bytes=matched, identical=eof and matched == length)


def pump(sender, child, compressor, original):
    # Both pipes can fill before either side finishes. Never wait on the
    # writer alone, or stop draining the reader after the first mismatch.
    deadline = time.monotonic()+STREAM_SECONDS
    with ThreadPoolExecutor(max_workers=2) as workers:
        try:
            writer = workers.submit(sender)
            reader = workers.submit(compare_stream, compressor.stdout, original)
            done, pending = wait((writer, reader), timeout=STREAM_SECONDS, return_when=FIRST_EXCEPTION)
            for worker in done:
                worker.result()
            images.require(not pending, "streaming rebuild timed out")
            images.require(child.wait(timeout=deadline-time.monotonic()) == 0, "image export failed")
            images.require(compressor.wait(timeout=deadline-time.monotonic()) == 0, "compression failed")
            return reader.result()
        except BaseException:
            # Release blocked readers/writers before the executor joins them.
            for proc in (child, compressor):
                if proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except PermissionError:
                        # Darwin may report EPERM for an already exited group.
                        if proc.poll() is None:
                            proc.kill()
            raise


def compress(source, dest):
    """Match the frozen level-1 zlib stream and deterministic Unix gzip header."""
    codec = zlib.compressobj(1, zlib.DEFLATED, 31)
    while block := source.read(1024 * 1024):
        dest.write(codec.compress(block))
    dest.write(codec.flush())


def generate(cache, name, crane, task, tmp, *, target=None, original=None):
    images.require(crane.is_absolute() and crane.is_file(), "absolute crane path required")
    streaming = original is not None
    images.require(streaming == (target is None), "choose one output")
    env = dict(PATH="/bin:/usr/bin", HOME=tmp, TMPDIR=tmp)
    stderr = subprocess.DEVNULL if "manifest_sha256" in task else None
    # GNU gzip and Apple gzip need not produce identical deflate streams.
    command = ([sys.executable, "-IB", str(Path(__file__).resolve()), "--compress"]
               if sys.platform == "linux" else ["/usr/bin/gzip", "-1", "-n"])
    with subprocess.Popen(command, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE if streaming else target,
                          stderr=stderr, env=env, start_new_session=streaming) as compressor:
        with subprocess.Popen([crane, "export", "-", "-"], env=env,
                              stdin=subprocess.PIPE, stdout=compressor.stdin,
                              stderr=stderr, start_new_session=streaming) as child:
            compressor.stdin.close()

            def send():
                with child.stdin:
                    pack(cache, name, task, child.stdin)

            if streaming:
                return pump(send, child, compressor, original)
            send()
            images.require(child.wait() == 0, "image export failed")
        images.require(compressor.wait() == 0, "compression failed")


def rebuild(cache, name, crane, disk, *, task):
    """Generate again into a pipe. Never create or publish a second disk."""
    with tempfile.TemporaryDirectory(dir=disk.parent) as tmp, disk.open("rb") as original:
        result = generate(cache, name, crane, task, tmp, original=original)
    receipt = dict(config_sha256=task["expected_image_sha256"], disk_sha256=result.pop("disk_sha256"),
                   bytes=result.pop("bytes"))
    return dict(rebuilt=receipt, **result)


def export(cache, name, crane, disk, *, task=None):
    source = json.loads(images.SOURCE.read_bytes())
    if task is None:
        task = source["diagnostic"][name]
    images.require(shutil.disk_usage(disk.parent).free >= source["storage_mb"] * 1024**2, "image storage")
    with tempfile.TemporaryDirectory(dir=disk.parent) as tmp:
        result = Path(tmp)/"rootfs"
        with result.open("xb") as target:
            generate(cache, name, crane, task, tmp, target=target)
            target.write(b"\0" * (-target.tell() % 512))
        with result.open("rb") as data:
            sha, length = images.digest(data)
        images.require(length > 0, "empty disk")
        result.chmod(0o400)
        os.link(result, disk)
    return dict(config_sha256=task["expected_image_sha256"], disk_sha256=sha[7:], bytes=length)


if __name__ == "__main__":
    if sys.argv[1:] == ["--compress"]:
        compress(sys.stdin.buffer, sys.stdout.buffer)
        sys.exit(0)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("name", choices=sorted(json.loads(images.SOURCE.read_bytes())["diagnostic"]))
    cli.add_argument("crane", type=Path)
    cli.add_argument("disk", type=Path)
    args = cli.parse_args()
    print(json.dumps(export(args.cache, args.name, args.crane, args.disk)))
