"""Offline D1 delivery control only. Never start a client or use an account."""
import argparse
import base64
import json
from pathlib import Path
import re
import shlex
import sys
import tempfile

import collect
import grade
import observe

v = grade.v
NAME = "httpx-streaming-json-iteration"
EVIDENCE = Path(__file__).resolve().parents[2] / "docs/acceptance/r34-r41"


def identity():
    known = v.parse((EVIDENCE / "evidence/a-d1.json").read_bytes())
    first, other = known["details"]["grade_D1"]["rows"]
    v.require(first["task"] == "datacurve/" + NAME and all(first[k] == other[k] for k in ("head", "tree")),
              "control baseline unavailable")
    start = v.parse((EVIDENCE / "manifest.json").read_bytes())["tasks"]["D1"]
    v.require(start["id"] == NAME, "incorrect control")
    return dict(head=first["head"], tree=first["tree"], disk_sha256=start["input_sha256"], clean=True)


def job():
    """Only boot.py --work-inputs installs this job. No grader or oracle files enter this guest."""
    start = identity()
    v.fingerprint(start["tree"], 40)
    return (r'''set -eu
test "$(cat /sys/devices/system/cpu/online)" = 0-1
test "$(ls /sys/class/net)" = lo
test "$(cat /sys/block/vda/ro)" = 1
test "$(stat -f -c %a /work)" = 5242880
mount -t tmpfs -o size=6g,nodev,nosuid tmpfs /mnt
echo PREPARE
tar -xzf /dev/vda -C /mnt
for part in app app/.git dev tmp; do test ! -L "/mnt/$part"; done
mkdir -p /mnt/dev /mnt/tmp
mount -t tmpfs -o nosuid,noexec tmpfs /mnt/dev
for dev in null zero random urandom; do
    touch "/mnt/dev/$dev"
    mount --bind "/dev/$dev" "/mnt/dev/$dev"
done
mkdir -m 700 /mnt/collection-output
chown 1001:1001 /mnt/collection-output
cp -a /mnt/app/. /work/project/
chown -R 1000:1000 /work/project
mount --bind /work/project /mnt/app
inside() {
    uid="$1"
    shift
    timeout 300 env -i PATH=/usr/bin:/bin LC_ALL=C HOME=/tmp GIT_CONFIG_NOSYSTEM=1 \
        /usr/sbin/chroot --userspec="$uid:$uid" --groups= /mnt "$@"
}
echo READY
inside 1000 /bin/bash -euc '
cd /app
test "$(id -u)" = 1000
test "$(git rev-parse HEAD)" = @BASE@
test "$(git rev-parse "HEAD^{tree}")" = @TREE@
@CLEAN@
test ! -e .mu-collection-control
test ! -L .mu-collection-control
printf "delivery fixture\0binary" >.mu-collection-control
git add -- .mu-collection-control
export GIT_AUTHOR_DATE=2025-01-01T00:00:00Z GIT_COMMITTER_DATE=2025-01-01T00:00:00Z
git -c core.hooksPath=/dev/null -c user.name=fixture -c user.email=fixture@local commit -qm "Unrelated control"
git diff --binary @BASE@ HEAD | sha256sum
git rev-parse HEAD
git rev-parse "HEAD^{tree}"
' >/run/control 2>/run/error
# The synchronous fixture has no background tasks. Remove the writable
# alias, then freeze the whole ext4 device before the independent read.
umount /mnt/app
sync
umount /work
mount -t ext4 -o nodev,nosuid,noexec,ro /dev/vdb /work
mount --bind /work/project /mnt/app
grep -q "^/dev/vdb /mnt/app ext4 ro," /proc/mounts
echo FROZEN
cat /run/control
inside 1001 /bin/bash -eu -c @SCRIPT@ collect /app /collection-output
umount /mnt/app
cd /mnt/collection-output/collection
echo RECEIPT
cat receipt.json
if test -f candidate.bundle; then
    echo BUNDLE
    test "$(wc -c <candidate.bundle)" -le 32768
    base64 candidate.bundle
    echo END_BUNDLE
fi
'''.replace("@BASE@", start["head"]).replace("@TREE@", start["tree"])
            .replace("@CLEAN@", grade.CLEAN).replace("@SCRIPT@", shlex.quote(collect.script(start["head"])))).encode()


def read(raw, private):
    """Validate the bounded fixture transcript before handing off the bundle."""
    v.require(type(raw) is bytes and len(raw) <= observe.MAX_OUTPUT, "control transcript size")
    raw = raw.replace(b"\r\n", b"\n")
    v.require(raw.startswith(f"JOB {v.sha(job())} MEMORY_MIB 8192 CPUS 2\n".encode())
              and raw.count(b"FROZEN\n") == raw.count(b"RECEIPT\n") == raw.count(b"GUEST_EXIT=") == 1
              and b"WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880\n" in raw, "missing control identity")
    match = re.search(rb"\nFROZEN\n([a-f0-9]{64})  -\n([a-f0-9]{40})\n([a-f0-9]{40})\n"
                      rb"RECEIPT\n([^\n]{1,1024})\n(?:BUNDLE\n([A-Za-z0-9+/=\n]+)\nEND_BUNDLE\n)?"
                      rb"WORK_JOB_EXIT=0\nWORKSPACE_UNMOUNTED=1\n\nGUEST_EXIT=0\n\Z", raw)
    v.require(match is not None, "control incomplete")
    folder = private / "collection"
    folder.mkdir(mode=0o700)
    (folder / "receipt.json").write_bytes(match[4])
    if match[5]:
        payload = base64.b64decode(match[5].replace(b"\n", b""), validate=True)
        v.require(len(payload) <= 32768, "fixture bundle too large")
        (folder / "candidate.bundle").write_bytes(payload)
    delivery, bundle = collect.read(identity()["head"], 0, private)
    for index, name in enumerate(("patch_sha256", "tip", "tree"), 1):
        v.require(delivery[name] == match[index].decode(), "delivery does not match fixture")
    return delivery, bundle


def check_disk(disk):
    observe.blind.private(disk.parent)
    info = disk.lstat()
    v.require(disk.is_file() and not disk.is_symlink() and not info.st_mode & 0o222, "read-only input required")
    with disk.open("rb") as f:
        stamp, size = grade.images.digest(f)
    v.require(stamp == "sha256:" + identity()["disk_sha256"] and size == info.st_size and not size % 512,
              "input disk drift")
    return size // 512


def run(args):
    supplied = args.disk.absolute()
    binary_dir = observe.preflight(args.inputs)
    args.output.mkdir(mode=0o700)
    observe.blind.private(args.output)

    def launch(name, program):
        sectors = check_disk(supplied)
        with tempfile.TemporaryDirectory(dir=args.output) as tmp:
            script = Path(tmp).absolute() / "job"
            script.write_bytes(program)
            cmd = [sys.executable, "-IB", observe.BOOT, "--inputs", args.inputs, "--disk", supplied,
                   "--job", script, "--cpus", "2", "--memory", "8192", "--timeout", str(observe.SECONDS)]
            if name == "collector":
                cmd.extend(["--work-inputs", args.work_inputs])
            if args.kvm:
                cmd.append("--kvm")
            env = dict(PATH=str(binary_dir)+":/usr/bin:/bin", LC_ALL="C", HOME=tmp, TMPDIR=tmp)
            raw = observe.capture(cmd, env, args.output/(name+".failed"))
        with (args.output/(name+".log")).open("xb") as out:
            out.write(raw)
        v.require(check_disk(supplied) == sectors and raw.count(b"GUEST_EXIT=") == 1
                  and raw.rstrip().endswith(b"GUEST_EXIT=0") and b" NET=lo" in raw
                  and f"DISK=/dev/vda RO=1 SECTORS={sectors}".encode() in raw.splitlines()
                  and (b"ACCEL_REQUEST=kvm" in raw) == args.kvm, "unconfirmed guest input or exit")
        return raw

    first = launch("collector", job())
    delivery, bundle = read(first, args.output)
    program = grade.job(args.cache, args.archive, NAME, "commit", delivery=delivery, bundle=bundle)
    second = launch("grader", program)
    proof = grade.commit_receipt(second, args.cache, args.archive, NAME, delivery, bundle, identity())
    expected = dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108)
    v.require(proof["rewards"] == expected, "unexpected negative control")
    return dict(kind="offline_unrelated_commit", task=NAME, synthetic=True, model_requests=0,
                collection_sha256=v.sha(first), job_sha256=v.sha(job()), independent=proof)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("disk", "inputs", "work-inputs", "cache", "archive", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--kvm", action="store_true")
    print(json.dumps(run(parser.parse_args()), indent=2))
