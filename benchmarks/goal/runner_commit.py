"""Independently grade a public D result in a fresh, disk-only KVM guest."""
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner_workspace as workspace
from runner_workspace import NAME, fetch, images, runner_grade, v

grade = runner_grade.grade


def _baseline(cache, spec):
    # Rebuild before the client starts and again for a fresh nop grade.
    # grade.job checks the selected directory checksum against v.D.
    program = grade.job(cache, cache / "archive.tar.gz", spec["id"], "nop")
    v.require(v.sha(program) == spec["jobs"]["nop"]["job_sha256"], "different baseline grader")
    return program


def prepare(project: Path, spec: dict) -> None:
    """Prepare grader-only inputs after workspace.prepare, outside the client image."""
    _, source, task = workspace.source(spec)
    name = spec["id"]
    workspace.check_disk(project / "input.disk", spec["disk"])
    cache = project / "commit-grader"
    cache.mkdir(mode=0o700)
    fetch._download(fetch.ARCHIVE, cache / "archive.tar.gz", source["archive_sha256"])
    # The workspace preparer discards its large layer cache. Grading needs
    # just the original image configuration and its manifest, never the layers.
    with tempfile.TemporaryDirectory(dir=cache) as location:
        crane = Path(location) / "crane"
        fetch._crane(crane)
        for kind in ("manifest", "config"):
            time.sleep(1)
            fetch._read([crane, kind, task["image"]], cache / f"{name}-{kind}.json")
    metadata, _ = images.catalog(cache, {name: task})
    v.require(metadata[name]["architecture"] == "amd64", "unexpected image architecture")
    _baseline(cache, spec)


def _boot(raw, spec, program):
    """Require one ordered guest record, including the out-of-band exit."""
    v.require(type(raw) is bytes and 0 < len(raw) <= 65536 and raw.endswith(b"\nGUEST_EXIT=0\n"),
              "incomplete grading guest")
    fields = (b"JOB ", b"ACCEL_REQUEST=", b"INITRD ", b"ARCH=", b"DISK=", b"PREPARE", b"UNPACKED",
              b"NOFILE=", b"MONGO_LOG=ready", b"HEAD ", b"COLLECTED", b"VERIFIER_EXIT=", b"REWARD",
              b"END_REWARD", b"GUEST_EXIT=")
    records = [line for line in raw.splitlines() if line.startswith(fields)]
    sectors = spec["disk"]["bytes"] // 512
    database = [b"NOFILE=65536", b"MONGO_LOG=ready"] if spec["id"] == "eicrud-keyset-pagination-cursor" else []
    v.require(len(records) >= 4
              and re.fullmatch(rb"INITRD [a-f0-9]{64}", records[2])
              and re.fullmatch(rb"ARCH=x86_64 KERNEL=\S+ NET=lo", records[3])
              and records == [f"JOB {v.sha(program)} MEMORY_MIB 8192 CPUS 2".encode(),
                              b"ACCEL_REQUEST=kvm", records[2], records[3],
                              f"DISK=/dev/vda RO=1 SECTORS={sectors}".encode(), b"PREPARE", b"UNPACKED",
                              *database, b"HEAD " + spec["identity"]["head"].encode(), b"COLLECTED",
                              b"VERIFIER_EXIT=0", b"REWARD", b"END_REWARD", b"GUEST_EXIT=0"],
              "invalid grading guest")
    return records[2].split()[1].decode()


def _measure(project, spec, delivery, bundle):
    slot, _, _ = workspace.source(spec)
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
              "unprivileged Linux x86_64 runner required")
    name, identity = spec["id"], spec["identity"]
    mode = "nop" if delivery is None else "commit"
    if mode == "commit":
        v.require(type(delivery) is dict and delivery["base"] == identity["head"]
                  and delivery["tree"] != identity["tree"], "wrong commit baseline")
    disk, cache = project / "input.disk", project / "commit-grader"
    archive = cache / "archive.tar.gz"
    workspace.check_disk(disk, spec["disk"])
    if mode == "nop":
        program = _baseline(cache, spec)
        options = ["--expect-initrd", spec["jobs"]["nop"]["initrd_sha256"]]
    else:
        program = grade.job(cache, archive, name, mode, delivery=delivery, bundle=bundle)
        options = []
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        script = Path(tmp) / (mode + ".job")
        script.write_bytes(program)
        start = time.monotonic_ns()
        try:
            raw = runner_grade.execute(project, "--job", script, "--disk", disk, *options, timeout=1800)
            elapsed = (time.monotonic_ns() - start) // 1_000_000
        finally:
            workspace.check_disk(disk, spec["disk"])
    v.require(0 <= elapsed < 1_800_000, "late grading guest")
    initrd = _boot(raw, spec, program)
    if mode == "commit":
        proof = grade.commit_receipt(raw, cache, archive, name, delivery, bundle, identity)
    else:
        row = runner_grade.measured(raw, spec, "nop")
        v.require(row["checksum"] == v.D[name][0] and row["task"] == "datacurve/"+name
                  and row["agent"] == "nop" and row["valid"] is True, "different baseline")
        proof = dict(base=row["head"], tree=row["tree"], patch_sha256=row["patch_sha256"],
                     input_sha256=identity["disk_sha256"], verifier_sha256=spec["verifier_sha256"],
                     job_sha256=row["job_sha256"], log_sha256=row["log_sha256"], guest_exit=row["guest_exit"],
                     accelerator=row["accelerator"], rewards=row["rewards"])
    v.require(proof["accelerator"] == "kvm" and proof["job_sha256"] == v.sha(program)
              and proof["verifier_sha256"] == spec["verifier_sha256"], "unexpected grader")
    return slot, dict(proof, arch="x86_64", cpu=2, memory_mib=8192, initrd_sha256=initrd, elapsed_ms=elapsed)


def evaluate(project: Path, spec: dict, delivery: dict | None, bundle: bytes | None) -> dict:
    """Grade after confirmed client cleanup. Supply collect.read's pair or explicitly (None, None)
    for a confirmed non-delivery. A malformed pair or failed grade never triggers a nop retry.
    """
    v.require((delivery is None) == (bundle is None), "incomplete delivery")
    slot, proof = _measure(project, spec, delivery, bundle)
    return dict(proof, task=slot, checksum=v.D[spec["id"]][0],
                delivery="none" if delivery is None else "commit")


def verify(project: Path, spec: dict, delivery: dict, bundle: bytes) -> dict:
    """Retain the original HTTPX unrelated-commit control and its exact receipt shape."""
    v.require(spec["id"] == NAME and delivery is not None, "expected D1 commit")
    _, proof = _measure(project, spec, delivery, bundle)
    expected = dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108)
    v.require(proof["rewards"] == expected, "unexpected D1 negative control")
    return proof
