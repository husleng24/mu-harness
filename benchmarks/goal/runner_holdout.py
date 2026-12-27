"""One private calibration on the unprivileged disposable Linux runner."""
import os
from pathlib import Path
import platform
import sys
import tempfile
import time

import heldout_grade as grader
import runner_workspace as workspace
from runner_workspace import fetch, inventory, runner_grade, v

sys.path.insert(0, str(runner_grade.BOOT.parent))
import boot


def require_guest():
    v.require(platform.system() == 'Linux' and platform.machine() == 'x86_64'
              and os.geteuid() != 0 and os.access('/dev/kvm', os.R_OK | os.W_OK),
              'private calibration requires the dedicated KVM runner')


def provision(project, spec, *, prepared=None):
    grader.validate(spec)
    if prepared is None:
        inputs = project/'inputs'
        inputs.mkdir()
        fetch._alpine(inputs)
    else:
        from runner_cache import consume_tools
        consume_tools(prepared, project)
    workspace.prepare_disk(project, spec, dict(image=spec['image'], expected_image_sha256=spec['image_sha256']))
    cache = project/'commit-grader'
    archive = cache/'archive.tar.gz'
    fetch._download(fetch.ARCHIVE, archive, inventory.ARCHIVE)
    return cache, archive


def initrd(project, program, sectors):
    v.require(Path(boot.__file__).resolve() == runner_grade.BOOT, 'unexpected guest packer')
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        return boot.pack(Path(tmp), project/'inputs', program, sectors, False)


def measure(folder, spec, *, prepared=None):
    """Private Calibration.measure callback. Never return private data before workspace cleanup."""
    require_guest()
    grader.validate(spec)
    rows = []
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        project = Path(tmp)
        cache, archive = provision(project, spec, prepared=prepared)
        disk = project/'input.disk'
        workspace.check_disk(disk, spec['disk'])
        for mode in ('nop', 'oracle'):
            program = grader.job(cache, archive, spec, mode)
            expected = dict(job_sha256=v.sha(program),
                            initrd_sha256=initrd(project, program, spec['disk']['bytes']//512))
            path = project/(mode+'.job')
            with path.open('xb') as out:
                out.write(program)
            start = time.monotonic_ns()
            try:
                raw = runner_grade.execute(project, '--job', path, '--disk', disk,
                                           '--expect-initrd', expected['initrd_sha256'], timeout=1800)
                elapsed = (time.monotonic_ns()-start)//1_000_000
            finally:
                workspace.check_disk(disk, spec['disk'])
            v.require(0 <= elapsed < 1_800_000, 'late grading guest')
            row = grader.receipt(raw, spec, mode, expected)
            rows.append(dict(row, elapsed_ms=elapsed))
    return v.canonical(dict(rows=rows, disk=spec['disk'], identity=spec['identity'],
                            verifier_sha256=spec['verifier_sha256'])).encode()
