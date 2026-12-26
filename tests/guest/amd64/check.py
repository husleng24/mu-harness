"""Run offline boot controls using the pinned Alpine files, one small VM at a time."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

BOOT = Path(__file__).with_name("boot.py")


def check(name, inputs, *args, ok, expected, missing=()):
    result = subprocess.run([sys.executable, "-B", BOOT, "--inputs", inputs, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if ((result.returncode == 0) != ok or any(line not in result.stdout for line in expected)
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--kvm", action="store_true")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        verify(opts.inputs, Path(tmp), *(["--kvm"] if opts.kvm else []))
