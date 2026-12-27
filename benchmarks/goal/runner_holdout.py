"""Grade a single released assignment on the unprivileged disposable Linux runner."""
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


def provision(project, spec, *, prepared=None, client=None):
    grader.validate(spec)
    if prepared is None:
        v.require(client is None, 'missing shared tool inputs')
        inputs = project/'inputs'
        inputs.mkdir()
        fetch._alpine(inputs)
    else:
        from runner_cache import consume_tools
        consume_tools(prepared, project, client=client)
    workspace.prepare_disk(project, spec, dict(image=spec['image'], expected_image_sha256=spec['image_sha256']))
    cache = project/'commit-grader'
    archive = cache/'archive.tar.gz'
    fetch._download(fetch.ARCHIVE, archive, inventory.ARCHIVE)
    return cache, archive


def initrd(project, program, sectors):
    v.require(Path(boot.__file__).resolve() == runner_grade.BOOT, 'unexpected guest packer')
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        return boot.pack(Path(tmp), project/'inputs', program, sectors, False)


def launch_input(project, spec):
    """Only the instruction may be included as task text in the client image."""
    identity = grader.validate(spec)
    path = project/'project.json'
    v.require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024
              and v.parse(path.read_bytes()) == {k: identity[k] for k in ('head', 'tree', 'disk_sha256')},
              'different project identity')
    workspace.check_disk(project/'input.disk', spec['disk'])
    cache = project/'commit-grader'
    files, _ = grader.material(cache, cache/'archive.tar.gz', spec)
    prompt = files['instruction.md']
    v.require(0 < len(prompt) <= 16384 and b'\0' not in prompt, 'invalid prompt')
    prompt.decode('utf-8')
    return prompt, {k: spec[k] for k in v.TASK_DIGESTS}


def _grade(project, spec, cache, archive, mode, *, delivery=None, bundle=None):
    import runner_commit
    disk = project/'input.disk'
    workspace.check_disk(disk, spec['disk'])
    program = grader.job(cache, archive, spec, mode, delivery=delivery, bundle=bundle)
    expected = dict(job_sha256=v.sha(program),
                    initrd_sha256=initrd(project, program, spec['disk']['bytes']//512))
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        path = Path(tmp)/(mode+'.job')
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
    runner_commit._boot(raw, spec, program)
    row = grader.receipt(raw, spec, mode, expected, delivery=delivery)
    return dict(row, elapsed_ms=elapsed)


def measure(folder, spec, *, prepared=None):
    """Private calibration callback. Return only after workspace cleanup."""
    require_guest()
    grader.validate(spec)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        project = Path(tmp)
        cache, archive = provision(project, spec, prepared=prepared)
        rows = [_grade(project, spec, cache, archive, mode) for mode in ('nop', 'oracle')]
    return v.canonical(dict(rows=rows, disk=spec['disk'], identity=spec['identity'],
                            verifier_sha256=spec['verifier_sha256'])).encode()


def evaluate(project, spec, delivery, bundle):
    """Grade a confirmed commit or confirmed non-delivery once, following client teardown."""
    require_guest()
    v.require((delivery is None) == (bundle is None), 'incomplete delivery')
    mode = 'nop' if delivery is None else 'commit'
    cache = project/'commit-grader'
    row = _grade(project, spec, cache, cache/'archive.tar.gz', mode, delivery=delivery, bundle=bundle)
    fields = ('accelerator', 'cpu', 'memory_mib', 'initrd_sha256', 'job_sha256', 'log_sha256',
              'elapsed_ms', 'guest_exit', 'checksum', 'rewards')
    values = (dict(base=row['head'], tree=row['tree'], patch_sha256=row['patch_sha256'], delivery='none')
              if delivery is None else dict(delivery, ancestor=True, delivery='commit'))
    return dict(values, task=spec['slot'], arch='x86_64', input_sha256=spec['input_sha256'],
                verifier_sha256=spec['verifier_sha256'], **{k: row[k] for k in fields})
