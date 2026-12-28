"""Calibrate the three public D tasks on a single disposable x86_64 Linux runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade
import rootfs

v = grade.v
BOOT = HERE.parents[1] / "tests/guest/amd64/boot.py"


def execute(folder, *options, timeout):
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise SystemExit("KVM device unavailable before guest launch")
    print("KVM device accessible to unprivileged driver", flush=True)
    result = subprocess.run(
        [sys.executable, "-IB", BOOT, "--kvm", "--inputs", folder / "inputs",
         "--cpus", "2", "--memory", "8192", "--timeout", str(timeout), *options],
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(folder)},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    raw = result.stdout
    if result.returncode:
        # Only emit fixed stage names. Guest text is never a workflow command.
        marks = ("ACCEL_REQUEST=kvm", "INITRD ", "NET=lo", "PREPARE", "UNPACKED", "COLLECTED",
                 "VERIFIER_EXIT=0", "Guest deadline exceeded", "Unexpected boot image", "Invalid guest receipt",
                 "Empty guest receipt", "without a receipt", "Guest job failed", "Permission denied",
                 "kernel panic", "out of memory", "read-only", "blockdev", "cannot allocate",
                 "could not open", "failed to", "qemu-system-x86_64:", "KVM:", "KVM internal error",
                 "hardware error", "operation not permitted", "no such file", "unexpected input", "Traceback",
                 "failed to initialize kvm", "could not access KVM kernel module", "failed to create",
                 "memory region", "failed to set", "failed to open", "failed to get", "failed to lock",
                 "/dev/kvm", "could not load", "failed to load", "failed to map", "failed to register")
        codes = re.findall(rb"^(?:GUEST_EXIT=|QEMU exit |VERIFIER_EXIT=)-?[0-9]{1,3}$", raw, re.M)
        print("Failed boot", result.returncode, [m for m in marks if m.lower().encode() in raw.lower()],
              codes, len(raw), v.sha(raw), flush=True)
        from runner_probe import failed
        failed(raw)
        raise ValueError("guest failed")
    return raw


def measured(raw, spec, mode):
    name = spec["id"]
    row = grade.calibration_row(raw, name, mode, spec["jobs"][mode])
    sectors = spec["disk"]["bytes"] // 512
    v.require(row["accelerator"] == "kvm" and b"ARCH=x86_64 KERNEL=" in raw
              and f"DISK=/dev/vda RO=1 SECTORS={sectors}".encode() in raw
              and all(row[k] == spec["identity"][k] for k in ("head", "tree"))
              and row["patch_sha256"] == spec["patches"][mode], "changed guest or baseline")
    _, new, old = v.D[name]
    v.rewards(dict(f2p_total=new, p2p_total=old), row["rewards"])
    if name == "eicrud-keyset-pagination-cursor":
        v.require(b"NOFILE=65536" in raw and b"MONGO_LOG=ready" in raw, "database preflight")
        row.update(nofile=65536, mongo_log=b"MONGO_LOG=written" in raw, mongo_ready=b"MONGO_LISTENING=yes" in raw)
    return row


def pair(folder, work, task, spec):
    name, disk = spec["id"], work / "input.disk"
    print(task, "exporting", flush=True)
    meta = rootfs.export(folder / "cache", name, folder / "crane", disk)
    print(task, "input", meta["bytes"], meta["disk_sha256"], flush=True)
    v.require(meta == spec["disk"], "different task input")
    rows = []
    for mode in ("nop", "oracle"):
        pins = spec["jobs"][mode]
        job = grade.job(folder / "cache", folder / "archive.tar.gz", name, mode)
        v.require(v.sha(job) == pins["job_sha256"], "different program")
        script = work / (mode + ".job")
        with script.open("xb") as dest:
            dest.write(job)
        print(task, mode, "starting", flush=True)
        start = time.monotonic_ns()
        raw = execute(folder, "--job", script, "--disk", disk, "--expect-initrd", pins["initrd_sha256"],
                      timeout=1800)
        elapsed = (time.monotonic_ns() - start) // 1_000_000
        row = measured(raw, spec, mode)
        row["elapsed_ms"] = elapsed
        print(task, mode, elapsed, row["log_sha256"], row["rewards"], flush=True)
        rows.append(row)
    with disk.open("rb") as stream:
        v.require(hashlib.file_digest(stream, "sha256").hexdigest() == meta["disk_sha256"], "disk changed")
    return dict(rows=rows, disk=meta, identity=spec["identity"], verifier_sha256=spec["verifier_sha256"],
                method="independent offline grader")


def calibrate(folder, report, specs, *, only=None):
    v.require(list(specs) == ["D1", "D2", "D3"] and [x["id"] for x in specs.values()] == list(v.D),
              "unexpected calibration plan")
    if only is not None:
        v.require(only in specs, "unknown diagnostic pair")
        specs = {only: specs[only]}
    report.mkdir(mode=0o700)
    raw = execute(folder, timeout=120)
    v.require(all(mark in raw.splitlines() for mark in
                  (b"ACCEL_REQUEST=kvm", b"PAX_TAR_GZ=verified", b"CHROOT=verified", b"GUEST_EXIT=0")),
              "KVM smoke test failed")
    print("KVM smoke passed", v.sha(raw), flush=True)
    ok = True
    for task, spec in specs.items():
        with tempfile.TemporaryDirectory(dir=folder) as work:
            result = pair(folder, Path(work), task, spec)
        try:
            v.deep_swe.verify_controls(spec["id"], result["rows"])
            passed = True
        except ValueError:
            # A complete, negative calibration remains evidence.
            ok = passed = False
        key = "grade_" + task
        data = dict(platform="linux", commit=v.A, checks={key: passed}, details={key: result})
        with (report / (task + ".json")).open("x") as out:
            json.dump(data, out, indent=2, allow_nan=False)
            out.write("\n")
    return ok


if __name__ == "__main__":
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or os.geteuid() == 0:
        raise SystemExit("Unprivileged Linux x86_64 runner required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--only", choices=("D1", "D2", "D3"), help="Run one missing pair after interruption")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        folder = args.folder.resolve(strict=True)
        specs = v.parse((HERE / "public.json").read_bytes())
        ok = calibrate(folder, args.report, specs, only=args.only)
    except Exception as error:
        raise SystemExit("Calibration stopped: " + type(error).__name__) from None
    sys.exit(0 if ok else 1)
