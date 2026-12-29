"""Fetch only the locked public x86_64 client inputs into an empty private directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
GUEST = HERE.parents[1] / "tests/guest"
sys.path.insert(0, str(GUEST))
import launch

ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.22/"
DEBIAN = "https://deb.debian.org/debian/"


def plan():
    """Map preflight-relative paths to a public URL, SHA-256 and optional exact byte count."""
    files = {}

    def add(path, url, digest, size=None):
        if (path in files or not re.fullmatch(r"[a-zA-Z0-9._+~-]+", Path(path).name)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or size is not None and (type(size) is not int or size <= 0)):
            raise ValueError("invalid input lock")
        files[path] = (url, digest, size)

    for line in (GUEST / "amd64/debian.lock").read_text().splitlines():
        name, size, digest, relative = line.split()
        if (not re.fullmatch(r"[a-z0-9.+-]+", name) or
                not re.fullmatch(r"pool/main/[a-z0-9+-]+/[a-z0-9.+-]+/[A-Za-z0-9._+~-]+_(amd64|all)\.deb", relative)):
            raise ValueError("invalid Debian input")
        add("inputs/deb/"+name+".deb", DEBIAN+relative, digest, int(size))

    pins = (GUEST / "amd64/alpine.lock").read_text().splitlines()
    kernel, = [sha for sha, name in map(str.split, pins) if name == "vmlinuz-virt"]
    add("inputs/vmlinuz-virt", ALPINE+"releases/x86_64/netboot-3.22.8/vmlinuz-virt", kernel)
    for name, digest in launch.AMD64_RUNTIME.items():
        if not re.fullmatch(r"(bubblewrap|libcap2|musl)-[0-9.r-]+\.apk", name):
            raise ValueError("invalid runtime input")
        add("runtime/"+name, ALPINE+"main/x86_64/"+name, digest)

    packages = json.loads((HERE / "packages.json").read_bytes())
    extra = json.loads((HERE / "packages-x86_64.json").read_bytes())
    if set(extra) != {"node-linux-x64", "@openai/codex"}:
        raise ValueError("invalid x86_64 overlay")
    del packages["node-linux-arm64"]
    packages.update(extra)
    for item in packages.values():
        url = item["url"]
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.netloc != "registry.npmjs.org" or parts.query or parts.fragment
                or not re.fullmatch(r"/[@a-zA-Z0-9+._/-]+\.tgz", parts.path)):
            raise ValueError("invalid npm origin")
        add("cache/"+Path(parts.path).name, url, item["sha256"], item["size"])
    return files


def download(path, url, digest, size):
    # Only the Alpine locks lack byte counts. Cap these small archives even
    # though their exact SHA-256 is checked again by the guest assembler.
    limit = size if size is not None else 32 * 1024**2
    args = ["/usr/bin/curl", "-q", "--silent", "--fail", "--proto", "=https",
            "--max-filesize", str(limit), "--globoff", url]
    with tempfile.TemporaryDirectory(dir=path.parent) as home, path.open("xb+") as out:
        try:
            subprocess.run(args, env={"HOME": home}, stdin=subprocess.DEVNULL, stdout=out,
                           stderr=subprocess.DEVNULL, timeout=180, check=True)
        except subprocess.SubprocessError:
            raise ValueError("download failed: "+path.name) from None
        length = out.seek(0, 2)
        out.seek(0)
        if (not 0 < length <= limit or size is not None and length != size
                or hashlib.file_digest(out, "sha256").hexdigest() != digest):
            raise ValueError("input mismatch: "+path.name)


def prepare(root):
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700 or any(root.iterdir())):
        raise ValueError("empty owner-only directory required")
    files = plan()
    with tempfile.TemporaryDirectory(dir=root) as folder:
        stage = Path(folder)
        for part in ("inputs", "inputs/deb", "runtime", "cache"):
            (stage / part).mkdir(mode=0o700)
        # Files are independent and unpublished until all pinned digests match.
        with ThreadPoolExecutor(max_workers=6) as pool:
            pending = [pool.submit(download, stage/path, *entry) for path, entry in files.items()]
            try:
                for task in pending:
                    task.result()
            except BaseException:
                for task in pending:
                    task.cancel()
                raise
        for part in ("inputs", "runtime", "cache"):
            (stage / part).rename(root / part)
    print("VERIFIED_CLIENT_INPUTS", len(files), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    prepare(parser.parse_args().root)
