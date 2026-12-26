"""Boot an offline, disposable Linux x86_64 guest using QEMU TCG or explicitly requested KVM."""

import argparse
import gzip
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from launch import Initramfs, checked, digest


def block_driver(archive):
    """Read only the matching kernel's dependency-free virtio block module."""
    data = gzip.decompress(archive)
    position = 0
    while data[position:position + 6] == b"070701":
        header = data[position:position + 110]
        size = int(header[54:62], 16)
        end = position + 110 + int(header[94:102], 16)
        name = data[position + 110:end - 1]
        start = (end + 3) & ~3
        if name.endswith(b"/drivers/block/virtio_blk.ko"):
            return data[start:start + size]
        position = (start + size + 3) & ~3
    raise ValueError("No virtio_blk module")


def package(image, raw, mini):
    with tarfile.open(fileobj=io.BytesIO(raw), ignore_zeros=not mini) as entries:
        for entry in entries:
            name = entry.name.removeprefix("./")
            if mini:
                keep = name in {"bin/busybox", "lib/ld-musl-x86_64.so.1", "lib/libc.musl-x86_64.so.1",
                                "usr/lib/libcrypto.so.3"} or (entry.issym() and entry.linkname == "/bin/busybox")
            else:
                keep = name in {"bin/coreutils", "bin/tar", "bin/gzip"} or (name.startswith("usr/lib/") and ".so." in name)
            if keep and entry.issym():
                image.add(name, stat.S_IFLNK | 0o777, entry.linkname.encode())
            elif keep and entry.isfile():
                image.add(name, stat.S_IFREG | (entry.mode & 0o755), entries.extractfile(entry).read())


def pack(directory, inputs, job, sectors, fixture):
    with (directory / "initrd.cpio").open("xb") as stream:
        image = Initramfs(stream)
        for name in ("proc", "sys", "dev", "tmp", "run", "root", "mnt", "etc", "var"):
            image.add(name, stat.S_IFDIR | 0o755)
        image.add("dev/console", stat.S_IFCHR | 0o600, major=5, minor=1)
        image.add("etc/passwd", 0o100644, b"root:x:0:0:root:/root:/bin/sh\nmu:x:1000:1000:mu:/tmp:/bin/sh\n")
        image.add("etc/group", 0o100644, b"root:x:0:\nmu:x:1000:\n")
        image.add("etc/hosts", 0o100644, b"127.0.0.1 localhost\n::1 localhost\n")
        # GNU chroot handles numeric user and group selection before exec.
        image.add("usr/sbin/chroot", stat.S_IFLNK | 0o777, b"/bin/coreutils")
        for line in (HERE / "alpine.lock").read_text().splitlines():
            sha, name = line.split()
            raw = checked(inputs / name, sha)
            if name == "vmlinuz-virt":
                (directory / "kernel").write_bytes(raw)
            elif name == "initramfs-virt":
                image.add("virtio_blk.ko", 0o100644, block_driver(raw))
            else:
                package(image, raw, name.startswith("alpine-minirootfs-"))
        if sectors:
            image.add("sectors", 0o100600, str(sectors).encode())
        if fixture:
            image.add("fixture", 0o100600)
        image.add("init", 0o100755, (HERE / "init").read_bytes())
        image.add("job", 0o100600, job)
        image.finish()
    with (directory / "initrd.cpio").open("rb") as stream:
        print("INITRD", hashlib.file_digest(stream, "sha256").hexdigest(), flush=True)


def command(memory, cpus, disk, *, kvm=False):
    if kvm and (platform.system() != "Linux" or platform.machine() != "x86_64"):
        raise ValueError("KVM requires a Linux x86_64 host")
    # Exactly one accelerator. A refused acceleration request must stop the boot.
    accel, cpu = ("kvm", "host") if kvm else ("tcg,thread=multi", "max")
    args = ["qemu-system-x86_64", "-machine", "pc", "-accel", accel, "-cpu", cpu,
            "-smp", str(cpus), "-m", str(memory), "-no-user-config", "-nodefaults", "-no-reboot",
            "-display", "none", "-serial", "stdio", "-serial", "file:receipt",
            "-monitor", "none", "-nic", "none",
            "-kernel", "kernel", "-initrd", "initrd.cpio", "-append",
            "console=ttyS0 rdinit=/init loglevel=0 panic=1"]
    if disk:
        device = {"driver": "raw", "node-name": "payload", "read-only": True,
                  "file": {"driver": "file", "filename": str(disk.resolve(strict=True)), "read-only": True}}
        args.extend(["-blockdev", json.dumps(device), "-device", "virtio-blk-pci,drive=payload"])
    return args


def boot(args, directory):
    disk = args.disk
    fixture = not disk and not args.job
    if fixture:
        disk = directory / "fixture.tar.gz"
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as output:
            body = b"read-only fixture\n"
            entry = tarfile.TarInfo("deep/" + "x" * 160 + "/input")
            entry.size = len(body)
            output.addfile(entry, io.BytesIO(body))
            link = tarfile.TarInfo("absolute")
            link.type, link.linkname = tarfile.SYMTYPE, "/" + entry.name
            output.addfile(link)
        compressed = gzip.compress(stream.getvalue(), mtime=0)
        disk.write_bytes(compressed + bytes(-len(compressed) % 512))
    sectors = 0
    if disk:
        info = disk.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or info.st_size % 512:
            raise ValueError("Supply a nonempty regular raw disk or tar aligned to 512 bytes")
        sectors = info.st_size // 512
    cmd = command(args.memory, args.cpus, disk, kvm=args.kvm)
    job = (args.job or HERE / "smoke.sh").read_bytes()
    print("JOB", digest(job), "MEMORY_MIB", args.memory, "CPUS", args.cpus, flush=True)
    if args.kvm:
        print("ACCEL_REQUEST=kvm", flush=True)
    pack(directory, args.inputs, job, sectors, fixture)
    try:
        result = subprocess.run(cmd, cwd=directory, stdin=subprocess.DEVNULL,
                                stderr=subprocess.STDOUT, timeout=args.timeout,
                                env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"})
    except subprocess.TimeoutExpired as error:
        raise SystemExit("Guest deadline exceeded") from error
    # A line printed by a project on the console is not a completion receipt.
    path = directory / "receipt"
    if result.returncode or not path.is_file() or path.stat().st_size > 3:
        raise SystemExit("Guest failed or stopped without a receipt")
    status = path.read_bytes()
    if not re.fullmatch(rb"0|[1-9][0-9]{0,2}", status) or int(status) > 255:
        raise SystemExit("Invalid guest receipt")
    print(f"\nGUEST_EXIT={int(status)}", flush=True)
    if status != b"0":
        raise SystemExit("Guest job failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--disk", type=Path, help="Read-only, sector-aligned regular file for /dev/vda")
    parser.add_argument("--job", type=Path, help="Trusted guest setup script executed as root with /bin/sh -e")
    parser.add_argument("--kvm", action="store_true", help="Require KVM on Linux x86_64, with no fallback")
    parser.add_argument("--memory", type=int, default=384, help="Guest RAM in MiB")
    parser.add_argument("--cpus", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=120, help="QEMU wall time in seconds")
    args = parser.parse_args()
    if min(args.memory, args.cpus, args.timeout) < 1:
        parser.error("Memory, vCPU count and timeout must all be positive")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            boot(args, Path(tmp))
    except (OSError, ValueError, tarfile.TarError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
