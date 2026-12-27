"""Exercise a disposable D1 work disk and project cgroup. No client, model or grader."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner_fetch as fetch
import runner_grade

v = runner_grade.v
images = fetch.images
NAME = "httpx-streaming-json-iteration"


def prepare(folder, spec):
    """Fetch only the public HTTPX image and pinned guest components."""
    inputs, extra = folder / "inputs", folder / "extra"
    inputs.mkdir()
    extra.mkdir()
    fetch._alpine(inputs)
    pins = (fetch.ALPINE_LOCK.parent / "work.lock").read_text().splitlines()
    v.require(len(pins) == 8, "unexpected workspace lock")
    for line in pins:
        digest, name = line.split()
        if name == "modloop-virt":
            tree = "releases/x86_64/netboot-3.22.8/"
        else:
            v.require(re.fullmatch(r"[a-z0-9._-]+\.apk", name), "unexpected workspace component")
            tree = "main/x86_64/"
        fetch._download(fetch.ALPINE + tree + name, extra / name, digest)

    # Drop the layer cache before allocating the fixed-size scratch device.
    with tempfile.TemporaryDirectory(dir=folder) as location:
        cache = Path(location)
        crane = cache / "crane"
        fetch._crane(crane)
        task = v.parse(images.SOURCE.read_bytes())["diagnostic"][NAME]
        image = task["image"]
        v.require(re.fullmatch(re.escape(images.REGISTRY) + r":[A-Za-z0-9_.-]+", image)
                  and task["expected_image_sha256"] == spec["disk"]["config_sha256"], "wrong image")
        for kind in ("manifest", "config"):
            time.sleep(1)
            fetch._read([crane, kind, image], cache / f"{NAME}-{kind}.json")
        metadata, layers = images.catalog(cache, {NAME: task})
        v.require(metadata[NAME]["architecture"] == "amd64", "wrong architecture")
        for item in layers.items():
            time.sleep(1)
            images.obtain(cache, crane, item, paced=True)
        pinned = dict(task, manifest_sha256=metadata[NAME]["manifest_sha256"])
        disk = runner_grade.rootfs.export(cache, NAME, crane, folder / "input.disk", task=pinned)
        v.require(disk == spec["disk"], "wrong input disk")


def job(spec):
    """Trusted, fixed exercise for work.sh only. No project text goes to the console."""
    identity = spec["identity"]
    v.require(spec["id"] == NAME and identity["clean"] is True
              and identity["disk_sha256"] == spec["disk"]["disk_sha256"]
              and all(re.fullmatch("[0-9a-f]{40}", identity[k]) for k in ("head", "tree")), "incorrect D1 identity")
    return (r'''set -eu
test "$0" = /work-job
test "$(cat /proc/1/comm)" = init
grep -qw 'rdinit=/init' /proc/cmdline
test "$(cat /sys/devices/system/cpu/online)" = 0-1
test "$(ls /sys/class/net)" = lo
test "$(cat /sys/block/vda/ro)" = 1
test "$(stat -f -c %a /work)" = 5242880
echo PREPARE
mount -t tmpfs -o size=6g,nodev,nosuid tmpfs /mnt
tar -xzf /dev/vda -C /mnt
for part in app app/.git dev tmp; do test ! -L "/mnt/$part"; done
mkdir -p /mnt/dev /mnt/tmp
mount -t tmpfs -o nosuid,noexec tmpfs /mnt/dev
for dev in null zero random urandom; do
    touch "/mnt/dev/$dev"
    mount --bind "/dev/$dev" "/mnt/dev/$dev"
done
cp -a /mnt/app/. /work/project/
chown -R 1000:1000 /work/project
mount --bind /work/project /mnt/app
echo UNPACKED

mount -t cgroup2 none /sys/fs/cgroup
echo '+memory +pids +cpu' >/sys/fs/cgroup/cgroup.subtree_control
g=/sys/fs/cgroup/project
mkdir "$g"
drain() {
    echo 1 >"$g/cgroup.kill"
    n=0
    until grep -qx 'populated 0' "$g/cgroup.events"; do
        n=$((n+1))
        test "$n" -le 100 || return 1
        sleep 0.05
    done
}
# A nonzero phase code identifies the failure without publishing project output.
phase=41
trap 'if test -d "$g"; then drain || exit 49; fi; exit "$phase"' EXIT
echo 64 >"$g/pids.max"
echo 536870912 >"$g/memory.max"
echo '200000 100000' >"$g/cpu.max"
test "$(cat "$g/pids.max")" = 64
test "$(cat "$g/memory.max")" = 536870912
test "$(cat "$g/cpu.max")" = '200000 100000'
inside() {
    timeout 300 /bin/sh -ec '
        echo 0 >/sys/fs/cgroup/project/cgroup.procs
        exec env -i PATH=/usr/bin:/bin LC_ALL=C HOME=/tmp GIT_CONFIG_NOSYSTEM=1 GIT_OPTIONAL_LOCKS=0 \
            /usr/sbin/chroot --userspec=1000:1000 --groups= /mnt /bin/bash -euc "$1" probe "$2"
    ' launch "$probe" "$1" </dev/null >/dev/null 2>&1
}
probe='
cd /app
test "$(id -u)" = 1000
test "$(id -g)" = 1000
test "$(id -G)" = 1000
for path in /work-job /dev/vda /dev/vdb /dev/ttyS0 /dev/ttyS1 /sys/fs/cgroup /proc/1; do
    test ! -e "$path"
done
test "$(git rev-parse HEAD)" = @BASE@
test "$(git rev-parse "HEAD^{tree}")" = @TREE@
@CLEAN@
test ! -e .mu-work-check
test ! -L .mu-work-check
if test "$1" = writable; then
    test -w .git
    echo checked >.mu-work-check
    test "$(cat .mu-work-check)" = checked
    rm .mu-work-check
    # Leave a real descendant after its shell exits to exercise group reclamation.
    sleep 120 </dev/null >/dev/null 2>&1 &
else
    if (echo unexpected >.mu-work-check) 2>/dev/null; then exit 1; fi
    test ! -e .mu-work-check
fi
'
phase=42
inside writable
phase=43
grep -qx 'populated 1' "$g/cgroup.events"
pid=$(cat "$g/cgroup.procs")
grep -Eq '^Uid:[[:space:]]+1000[[:space:]]+1000[[:space:]]+1000[[:space:]]+1000$' "/proc/$pid/status"
echo 'PROJECT uid=1000 gid=1000 writable=1 clean=1 residual=1'
phase=44
drain
grep -qx 'frozen 0' "$g/cgroup.events"
echo 'DRAIN populated=0 frozen=0'
phase=45
umount /mnt/app
sync
umount /work
mount -t ext4 -o nodev,nosuid,noexec,ro /dev/vdb /work
mount --bind /work/project /mnt/app
grep -q '^/dev/vdb /mnt/app ext4 ro,' /proc/mounts
phase=46
inside readonly
drain
echo 'FROZEN ro=1 clean=1 write_refused=1'
phase=47
umount /mnt/app
echo "USAGE memory_peak=$(cat "$g/memory.peak") pids_peak=$(cat "$g/pids.peak") cpu_usec=$(awk '$1=="usage_usec"{print $2}' "$g/cpu.stat")"
rmdir "$g"
test ! -d "$g"
trap - EXIT
echo GROUP_REMOVED=1
'''.replace("@BASE@", identity["head"]).replace("@TREE@", identity["tree"])
            .replace("@CLEAN@", runner_grade.grade.CLEAN)).encode()


def receipt(raw, spec):
    """Require the independent boot exit and the entire ordered cleanup sequence."""
    program = v.sha(job(spec))
    sectors = spec["disk"]["bytes"] // 512
    v.require(0 < len(raw) <= 65536, "invalid guest evidence size")
    log = raw.replace(b"\r\n", b"\n")
    # Filesystem tools can print messages before the workspace becomes ready.
    # Keep every occurrence of each protocol field, including malformed repeats.
    fields = (b"JOB ", b"ACCEL_REQUEST=", b"INITRD ", b"ARCH=", b"DISK=", b"WORKSPACE=", b"PREPARE",
              b"UNPACKED", b"PROJECT ", b"DRAIN ", b"FROZEN ", b"USAGE ", b"GROUP_REMOVED=",
              b"WORK_JOB_EXIT=", b"WORKSPACE_UNMOUNTED=", b"GUEST_EXIT=")
    records = b"\n".join(line for line in log.split(b"\n") if line.startswith(fields))
    pattern = (f"JOB {program} MEMORY_MIB 8192 CPUS 2\nACCEL_REQUEST=kvm\n".encode()
               + rb"INITRD ([0-9a-f]{64})\nARCH=x86_64 KERNEL=[\w.-]+ NET=lo\n"
               + f"DISK=/dev/vda RO=1 SECTORS={sectors}\n".encode()
               + rb"WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880\nPREPARE\nUNPACKED\n"
                 rb"PROJECT uid=1000 gid=1000 writable=1 clean=1 residual=1\nDRAIN populated=0 frozen=0\n"
                 rb"FROZEN ro=1 clean=1 write_refused=1\n"
                 rb"USAGE memory_peak=([0-9]+) pids_peak=([0-9]+) cpu_usec=([0-9]+)\n"
                 rb"GROUP_REMOVED=1\nWORK_JOB_EXIT=0\nWORKSPACE_UNMOUNTED=1\nGUEST_EXIT=0")
    result = re.fullmatch(pattern, records)
    v.require(result and log.endswith(b"\nGUEST_EXIT=0\n"), "incomplete workspace evidence")
    memory, pids, cpu = map(int, result.groups()[1:])
    v.require(0 < memory <= 536870912 and 1 <= pids <= 64 and cpu > 0, "invalid project counters")
    return dict(task="D1", kind="offline_workspace", synthetic=True, model_requests=0, accelerator="kvm",
                cpu=2, memory_mib=8192, disk_sha256=spec["disk"]["disk_sha256"], head=spec["identity"]["head"],
                tree=spec["identity"]["tree"], job_sha256=program, initrd_sha256=result[1].decode(), log_sha256=v.sha(raw),
                project_uid=1000, project_gid=1000, pids_peak=pids, memory_peak=memory, cpu_usec=cpu,
                workspace_bytes=20 * 1024**3, residual_observed=True, populated=0, group_removed=True,
                read_only_replay=True, workspace_unmounted=True, guest_exit=0)


def check_disk(path, expected):
    info = path.lstat()
    v.require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o222 and info.st_size > 0
              and info.st_size % 512 == 0 and info.st_size == expected["bytes"], "invalid input file")
    with path.open("rb") as stream:
        v.require(images.digest(stream) == ("sha256:" + expected["disk_sha256"], info.st_size), "changed input")


def run(root, spec):
    info = root.lstat()
    v.require(root.is_absolute() and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
              and not info.st_mode & 0o077 and not any(root.iterdir()), "empty private directory required")
    program = job(spec)
    with tempfile.TemporaryDirectory(dir=root) as location:
        folder = Path(location)
        print("Preparing public D1 disk", flush=True)
        prepare(folder, spec)
        disk, script = folder / "input.disk", folder / "probe.job"
        check_disk(disk, spec["disk"])
        script.write_bytes(program)
        raw = runner_grade.execute(folder, "--job", script, "--disk", disk, "--work-inputs",
                                   folder / "extra", timeout=1800)
        check_disk(disk, spec["disk"])
        row = receipt(raw, spec)
    v.require(not any(root.iterdir()), "temporary files remain")
    return row


def main(root, output):
    if ((platform.system(), platform.machine()) != ("Linux", "x86_64") or os.geteuid() == 0
            or not os.access("/dev/kvm", os.R_OK | os.W_OK)):
        raise SystemExit("Unprivileged Linux x86_64 KVM runner required")
    try:
        spec = v.parse((HERE / "public.json").read_bytes())["D1"]
        row = run(root, spec)
        with output.open("x") as report:
            json.dump(row, report, indent=2)
            report.write("\n")
    except Exception as error:
        raise SystemExit("D1 workspace preflight stopped: " + type(error).__name__) from None
    print("D1 workspace verified", row["log_sha256"], flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("output", type=Path)
    opts = args.parse_args()
    os.umask(0o077)
    main(opts.root, opts.output)
