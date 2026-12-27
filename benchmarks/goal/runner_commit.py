"""Independently grade the public HTTPX unrelated-commit control in a fresh KVM guest."""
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


def _source(spec):
    source = v.parse(images.SOURCE.read_bytes())
    task = source["diagnostic"][NAME]
    identity, disk = spec["identity"], spec["disk"]
    v.require(spec["id"] == NAME and identity["clean"] is True and identity["disk_sha256"] == disk["disk_sha256"]
              and disk["config_sha256"] == task["expected_image_sha256"]
              and spec["verifier_sha256"] == task["verifier_sha256"]
              and re.fullmatch(re.escape(images.REGISTRY) + r":[A-Za-z0-9_.-]+", task["image"]),
              "unexpected D1 grader")
    for key in ("head", "tree"):
        v.fingerprint(identity[key], 40)
    return source, task


def prepare(project: Path, spec: dict) -> None:
    """Prepare grader-only inputs after workspace.prepare, outside the client image."""
    source, task = _source(spec)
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
            fetch._read([crane, kind, task["image"]], cache / f"{NAME}-{kind}.json")
    metadata, _ = images.catalog(cache, {NAME: task})
    v.require(metadata[NAME]["architecture"] == "amd64", "unexpected image architecture")


def _boot(raw, sectors):
    """Accept exactly one boot, measured disk and completion pair."""
    fields = (b"JOB ", b"ACCEL_REQUEST=", b"INITRD ", b"ARCH=", b"DISK=", b"VERIFIER_EXIT=", b"GUEST_EXIT=")
    job, accel, image, guest, disk, verifier, exit_code = [s for s in raw.splitlines() if s.startswith(fields)]
    v.require(job.startswith(b"JOB ") and accel == b"ACCEL_REQUEST=kvm"
              and re.fullmatch(rb"INITRD [a-f0-9]{64}", image)
              and re.fullmatch(rb"ARCH=x86_64 KERNEL=\S+ NET=lo", guest)
              and disk == f"DISK=/dev/vda RO=1 SECTORS={sectors}".encode()
              and verifier == b"VERIFIER_EXIT=0" and exit_code == b"GUEST_EXIT=0", "invalid D1 grading guest")
    return image.split()[1].decode()


def verify(project: Path, spec: dict, delivery: dict, bundle: bytes) -> dict:
    """Grade one collect.read result after client cleanup. Return only bounded receipt fields."""
    _source(spec)
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
              "unprivileged Linux x86_64 runner required")
    identity = spec["identity"]
    v.require(delivery["base"] == identity["head"] and delivery["tree"] != identity["tree"],
              "wrong commit baseline")
    disk, cache = project / "input.disk", project / "commit-grader"
    archive = cache / "archive.tar.gz"
    program = grade.job(cache, archive, NAME, "commit", delivery=delivery, bundle=bundle)
    workspace.check_disk(disk, spec["disk"])
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        script = Path(tmp) / "commit.job"
        script.write_bytes(program)
        start = time.monotonic_ns()
        try:
            raw = runner_grade.execute(project, "--job", script, "--disk", disk, timeout=1800)
            elapsed = (time.monotonic_ns() - start) // 1_000_000
        finally:
            workspace.check_disk(disk, spec["disk"])
    initrd = _boot(raw, spec["disk"]["bytes"] // 512)
    proof = grade.commit_receipt(raw, cache, archive, NAME, delivery, bundle, identity)
    expected = dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108)
    v.require(proof["accelerator"] == "kvm" and proof["job_sha256"] == v.sha(program)
              and proof["rewards"] == expected and proof["verifier_sha256"] == spec["verifier_sha256"]
              and 0 <= elapsed < 1_800_000, "unexpected D1 negative control")
    return dict(proof, arch="x86_64", cpu=2, memory_mib=8192, initrd_sha256=initrd, elapsed_ms=elapsed)
