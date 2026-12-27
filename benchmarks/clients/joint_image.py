"""Add the D1 block devices and isolated ext4 helpers to the Debian client guest."""
import os
from pathlib import Path
import stat
import sys

GUEST = Path(__file__).resolve().parents[2] / "tests/guest"
sys.path.insert(0, str(GUEST))
from amd64 import boot


class WorkFiles:
    """Select entries through boot.package without replacing the client distribution."""

    def __init__(self):
        self.files = {}

    def add(self, name, mode, data):
        if name in ("bin/busybox", "sbin/mke2fs", "usr/sbin/tune2fs", "etc/mke2fs.conf"):
            target = "work-tools/" + Path(name).name
        elif name.startswith("usr/lib/") and ".so." in name:
            target = "work-libs/" + Path(name).name
            if stat.S_ISLNK(mode):
                # Alpine's absolute library aliases must stay in the isolated directory.
                data = os.path.basename(data)
                if not data or data in (b".", b".."):
                    raise ValueError("invalid library link")
        else:
            return
        if target in self.files:
            raise ValueError("duplicate work component")
        self.files[target] = mode, data

    def verify(self):
        for path in ("work-tools/mke2fs", "work-tools/tune2fs", "work-tools/busybox", "work-tools/mke2fs.conf",
                     "work-libs/libext2fs.so.2"):
            if path not in self.files:
                raise ValueError("missing work component")
        for mode, data in self.files.values():
            if stat.S_ISLNK(mode) and "work-libs/" + data.decode() not in self.files:
                raise ValueError("missing work library")


# work.sh runs unchanged in a subshell. Shell functions keep Alpine applets and
# musl's library path out of the Debian client and the separate /work-job.
SETUP = rb'''#!/bin/sh
set -eu
export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C
test "$(id -u)" = 0
test -f /privileged
test -f /work-job
test "$(cat /suite)" = r41
grep -qw 'rdinit=/init' /proc/cmdline
test "$(uname -m)" = x86_64
test "$(cat /sys/devices/system/cpu/online)" = 0-1
test "$(ls /sys/class/net)" = lo
test ! -e /work
test ! -e /modules
test ! -e /dev/vda
loader=/lib/ld-musl-x86_64.so.1
musl() {
    "$loader" --library-path /work-libs "$@"
}
for tool in mke2fs tune2fs; do
    deps=$(musl --list "/work-tools/$tool")
    case "$deps" in
        *"/work-libs/libext2fs.so."*) ;;
        *) exit 1 ;;
    esac
done
insmod() { musl /work-tools/busybox insmod "$@"; }
blockdev() { musl /work-tools/busybox blockdev "$@"; }
mke2fs() {
    MKE2FS_CONFIG=/work-tools/mke2fs.conf "$loader" --library-path /work-libs /work-tools/mke2fs "$@" >/dev/null
}
tune2fs() { musl /work-tools/tune2fs "$@" >/dev/null; }
insmod /virtio_blk.ko
i=0
until test -b /dev/vda && test -b /dev/vdb && test -b /dev/vdc; do
    i=$((i+1))
    test "$i" -le 100
    sleep 0.05
done
test ! -e /dev/vdd
test "$(cat /sys/block/vda/ro)" = 1
test "$(cat /sys/block/vda/size)" = @SECTORS@
test "$(cat /sys/block/vdb/ro)" = 0
test "$(cat /sys/block/vdc/ro)" = 1
echo JOINT_DISKS=verified
echo "DISK=/dev/vda RO=1 SECTORS=@SECTORS@"
( . /joint-work )
left=$(awk '$2=="/work" || $1=="/dev/vdb" || $1=="/dev/vdc" {print $2}' /proc/self/mounts)
test -z "$left"
'''


def attach(image, folder, args, project, inputs):
    """Finish drive selection before launch. Caller discards the folder on any failure.

    The caller supplies a clean KVM command, the staged Debian kernel and musl
    runtime, the measured project disk and a trusted /work-job. The owner must
    check the input digest before and after the guest and inspect cleanup.
    """
    if args != boot.command(8192, 2, None, kvm=True):
        raise ValueError("clean KVM machine required")
    disk = project / "input.disk"
    info = disk.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o222 or info.st_size <= 0 or info.st_size % 512:
        raise ValueError("read-only sector-aligned input required")
    if "usr/lib/ld-musl-x86_64.so.1" not in image.seen:
        raise ValueError("missing client runtime")
    alpine = project / "inputs"
    lock = dict(line.split()[::-1] for line in (boot.HERE / "alpine.lock").read_text().splitlines())
    for path in (inputs / "vmlinuz-virt", alpine / "vmlinuz-virt", folder / "kernel"):
        boot.checked(path, lock["vmlinuz-virt"])
    archive = boot.checked(alpine / "initramfs-virt", lock["initramfs-virt"])
    mini, = [name for name in lock if name.startswith("alpine-minirootfs-")]
    tools = WorkFiles()
    boot.package(tools, boot.checked(alpine / mini, lock[mini]), True)
    modules = None
    for line in (boot.HERE / "work.lock").read_text().splitlines():
        digest, name = line.split()
        raw = boot.checked(project / "extra" / name, digest)
        if name == "modloop-virt":
            modules = raw
        else:
            boot.package(tools, raw, False)
    if not modules:
        raise ValueError("missing module archive")
    tools.verify()
    files = tools.files
    for name, suffix in (("virtio_blk.ko", b"/drivers/block/virtio_blk.ko"),
                         ("squashfs.ko", b"/fs/squashfs/squashfs.ko")):
        files[name] = 0o100600, boot.kernel_module(archive, suffix)
    files["joint-work"] = 0o100600, (boot.HERE / "work.sh").read_bytes()
    files["joint-setup"] = 0o100700, SETUP.replace(b"@SECTORS@", str(info.st_size // 512).encode())
    if image.seen.intersection(files):
        raise ValueError("guest input collision")
    for name, (mode, data) in files.items():
        image.add(name, mode, data)
    with (folder / "modloop-virt").open("xb") as out:
        out.write(modules)
    command = args.copy()
    boot.attach(command, "payload", disk, readonly=True)
    boot.add_workspace(command, folder)
    args[:] = command
