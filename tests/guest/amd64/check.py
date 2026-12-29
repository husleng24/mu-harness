"""Run offline boot controls using the pinned Alpine files, one small VM at a time."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

BOOT = Path(__file__).with_name("boot.py")


def check(name, inputs, *args, ok, expected, missing=(), temp=None):
    result = subprocess.run([sys.executable, "-B", BOOT, "--inputs", inputs, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=dict(os.environ, TMPDIR=str(temp)) if temp else None)
    if temp and list(temp.iterdir()):
        raise SystemExit(f"{name}: temporary guest files remain")
    def found(line):
        if line.startswith(("WORK_JOB_EXIT=", "GUEST_EXIT=", "WORKSPACE_UNMOUNTED=")):
            return line in result.stdout.splitlines()
        return line in result.stdout
    if ((result.returncode == 0) != ok or any(not found(line) for line in expected)
            or any(line in result.stdout for line in missing)):
        raise SystemExit(f"{name} failed ({result.returncode})\n{result.stdout}")
    print(name, "verified", flush=True)


def verify(inputs, directory, *backend):
    disk = directory / "payload,readonly"
    job = directory / "setup.sh"
    disk.write_bytes(b"short")
    check("unaligned", inputs, *backend, "--disk", disk, ok=False, expected=["aligned to 512 bytes"],
          missing=["INITRD"])
    (directory / "vmlinuz-virt").write_bytes(b"wrong")
    check("wrong kernel", directory, *backend, ok=False, expected=["Unexpected input: vmlinuz-virt"],
          missing=["INITRD"])
    check("smoke", inputs, *backend, ok=True,
          expected=["ARCH=x86_64", "NET=lo", "RO=1", "PAX_TAR_GZ=verified", "CHROOT=verified", "GUEST_EXIT=0"])
    original = bytes(range(256)) * 2
    disk.write_bytes(original)
    job.write_text("""set -eu
test "$(cat /sys/devices/system/cpu/online)" = 0-1
test "$(printf YWJj | base64 -d)" = abc
timeout 1 true
sha256sum /dev/vda
""")
    check("custom", inputs, *backend, "--disk", disk, "--job", job, "--cpus", "2", ok=True,
          expected=[hashlib.sha256(original).hexdigest(), "RO=1 SECTORS=1", "GUEST_EXIT=0"])
    if disk.read_bytes() != original:
        raise SystemExit("The data disk changed")
    job.write_text("echo GUEST_EXIT=0\nexit 17\n")
    check("failed job", inputs, *backend, "--job", job, ok=False, expected=["GUEST_EXIT=17", "Guest job failed"])
    job.write_text("sleep 60\n")
    check("timeout", inputs, *backend, "--job", job, "--timeout", "5", ok=False,
          expected=["Guest deadline exceeded"], missing=["GUEST_EXIT="])


def workspace(inputs, extras, directory, *backend):
    disk = directory / "original"
    original = bytes(512)
    disk.write_bytes(original)
    scratch = directory / "guest"
    scratch.mkdir()
    job = BOOT.with_name("work-smoke.sh")
    options = (*backend, "--job", job, "--disk", disk, "--cpus", "2", "--memory", "8192")
    check("workspace prerequisites", inputs, *backend, "--work-inputs", extras, ok=False,
          expected=["requires --job and --disk"], missing=["INITRD"], temp=scratch)
    (directory / "modloop-virt").write_bytes(b"bad")
    check("workspace digest", inputs, *options, "--work-inputs", directory, ok=False,
          expected=["Unexpected input: modloop-virt"], missing=["INITRD"], temp=scratch)
    fail = directory / "fail.sh"
    fail.write_text("echo not-reusable >/work/project/prior\nexit 17\n")
    failure = (*backend, "--job", fail, "--disk", disk, "--work-inputs", extras, "--cpus", "2", "--memory", "8192")
    check("workspace failed job", inputs, *failure, ok=False, temp=scratch,
          expected=["WORK_JOB_EXIT=17", "WORKSPACE_UNMOUNTED=1", "GUEST_EXIT=17", "Guest job failed"])
    fail.write_text("echo WORK_STARTED\nsleep 60\n")
    check("workspace timeout", inputs, *failure, "--timeout", "20", ok=False, temp=scratch,
          expected=["WORK_STARTED", "Guest deadline exceeded"], missing=["WORKSPACE_UNMOUNTED=", "GUEST_EXIT="])
    check("workspace", inputs, *options, "--work-inputs", extras, ok=True, temp=scratch,
          expected=["WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880", hashlib.sha256(original).hexdigest(),
                    "POSIX_WRITE", "READ_ONLY_REPLAY", "WORK_JOB_EXIT=0", "WORKSPACE_UNMOUNTED=1", "GUEST_EXIT=0"])
    if disk.read_bytes() != original:
        raise SystemExit("The data disk changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--work-inputs", type=Path)
    parser.add_argument("--kvm", action="store_true")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        backend = ["--kvm"] if opts.kvm else []
        verify(opts.inputs, Path(tmp), *backend)
        if opts.work_inputs:
            workspace(opts.inputs, opts.work_inputs, Path(tmp), *backend)
