"""Acquire verified, public D calibration inputs into an empty private runner directory."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import images

ALPINE_LOCK = HERE.parents[1] / "tests/guest/amd64/alpine.lock"
ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.22/"
CRANE = ("https://github.com/google/go-containerregistry/releases/download/v0.20.6/"
         "go-containerregistry_Linux_x86_64.tar.gz")
CRANE_SHA = "c1d593d01551f2c9a3df5ca0a0be4385a839bd9b86d4a76e18d7b17d16559127"
ARCHIVE = "https://codeload.github.com/datacurve-ai/deep-swe/tar.gz/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea"


def _read(args, path):
    with tempfile.TemporaryDirectory(dir=path.parent) as home, path.open("xb") as out:
        try:
            if args[1] in ("manifest", "config"):
                images.public_read(args, home, out, 180)
            else:
                subprocess.run(args, env={"PATH": "/bin:/usr/bin", "HOME": home}, stdin=subprocess.DEVNULL,
                               stdout=out, stderr=subprocess.PIPE, check=True, timeout=180)
        except subprocess.CalledProcessError as error:
            # Never print a remote response or a redirect URL in public logs.
            message = (error.stderr or b"").lower()
            tags = ("unauthorized", "denied", "forbidden", "too many", "toomanyrequests", "rate exceeded", "ratelimit", "quota", "expired",
                    "manifest_unknown", "not found", "bad request", "unexpected status", "invalid", "unsupported",
                    "missing", "permission", "no such", "timeout", "eof", "lookup", "certificate", "handshake",
                    "connect", "token", "pull", "credentials", "redirect", "panic", "error parsing", "digest")
            statuses = sorted(set(re.findall(rb"\b[45][0-9]{2}\b", message)))
            print("Downloader exit", error.returncode, [tag for tag in tags if tag.encode() in message],
                  statuses, flush=True)
            raise


def _download(url, path, digest):
    _read(["/usr/bin/curl", "-q", "--fail", "--silent", "--location", "--proto", "=https",
           "--proto-redir", "=https", "--max-redirs", "3", "--max-filesize", "134217728", url], path)
    with path.open("rb") as stream:
        images.require(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "input digest mismatch")


def _alpine(inputs):
    pins = ALPINE_LOCK.read_text().splitlines()
    images.require(len(pins) == 10, "Alpine lock changed")
    for pin in pins:
        digest, name = pin.split()
        if name in ("vmlinuz-virt", "initramfs-virt"):
            directory = "releases/x86_64/netboot-3.22.8/"
        elif name == "alpine-minirootfs-3.22.8-x86_64.tar.gz":
            directory = "releases/x86_64/"
        else:
            images.require(re.fullmatch(r"[a-z0-9.-]+\.apk", name), "unknown Alpine input")
            directory = "main/x86_64/"
        _download(ALPINE + directory + name, inputs / name, digest)


def _crane(path):
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        archive = Path(directory) / "release.tar.gz"
        _download(CRANE, archive, CRANE_SHA)
        with tarfile.open(archive, "r:gz") as package:
            entry, = [m for m in package if m.name in ("crane", "./crane")]
            images.require(entry.isfile(), "missing crane binary")
            with package.extractfile(entry) as source, path.open("xb") as output:
                shutil.copyfileobj(source, output)
        path.chmod(0o700)


def prepare(root):
    """Never reuse a partial directory. No account, project execution, VM or upload."""
    images.require(root.is_absolute(), "absolute scratch path required")
    info = root.lstat()
    images.require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                   and not info.st_mode & 0o077 and not any(root.iterdir()), "empty private directory required")
    source = json.loads(images.SOURCE.read_bytes())
    tasks = source["diagnostic"]
    images.require(set(tasks) == {"httpx-streaming-json-iteration", "tengo-destructuring-bindings",
                                  "eicrud-keyset-pagination-cursor"}, "unexpected diagnostic set")
    inputs, cache, crane = root / "inputs", root / "cache", root / "crane"
    inputs.mkdir(mode=0o700)
    cache.mkdir(mode=0o700)
    print("Checking ten Alpine inputs", flush=True)
    _alpine(inputs)
    print("Checking upstream archive and crane", flush=True)
    _download(ARCHIVE, root / "archive.tar.gz", source["archive_sha256"])
    _crane(crane)
    print("Checking public registry metadata", flush=True)
    for name, task in tasks.items():
        image = task["image"]
        images.require(re.fullmatch(re.escape(images.REGISTRY) + r":[A-Za-z0-9_.-]+", image), "unexpected registry")
        for kind in ("manifest", "config"):
            time.sleep(1)
            print(name, kind, flush=True)
            _read([crane, kind, image], cache / f"{name}-{kind}.json")
    metadata = images.inspect(cache, metadata=True)
    images.require(all(img["architecture"] == "amd64" for img in metadata["images"].values()), "image architecture")
    print("Checking public layers", metadata["unique_layers"], flush=True)
    fetched = images.inspect(cache, crane=crane, paced=True)
    images.require(fetched == images.inspect(cache), "image verification mismatch")
    return fetched["unique_layers"]


def main(args):
    if len(args) != 1:
        raise SystemExit("usage: runner_fetch.py ABS_DIR")
    try:
        count = prepare(Path(args[0]))
    except Exception as error:
        raise SystemExit("public calibration input acquisition failed: " + type(error).__name__) from None
    print("Public D images verified, unique layers", count, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
