"""Write only the public calibration overlay. No network, Git changes or task material."""
import inspect
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import catalog
from goal.seal import v


def controls(base):
    m = v.parse((base / "manifest.json").read_bytes())
    v.registration(m, [])
    specs = {}
    for i, name in enumerate(v.D, 1):
        tag = "D" + str(i)
        key = "grade_" + tag
        pin = m["diagnostic_calibration"]["tasks"][key]
        original = v.artifact(base, pin["artifact"], pin["sha256"])["details"][key]
        task = m["tasks"][tag]
        v.require(task["id"] == name and task["input_sha256"] == original["disk"]["disk_sha256"],
                  "public baseline mismatch")
        specs[tag] = dict(id=name, disk=original["disk"], identity=original["identity"],
                          patches={r["agent"]: r["patch_sha256"] for r in original["rows"]},
                          jobs=pin["jobs"], verifier_sha256=task["verifier_sha256"])
    return specs


def subset(path, imports, *entries):
    # Keep the exact checked routines without exporting the study, bills or sealed inventory.
    with path.open("x") as out:
        out.write(imports)
        for entry in entries:
            out.write("\n\n" + inspect.getsource(entry))


def public_catalog(package):
    subset(package / "catalog.py", """import io
from pathlib import Path
import re
import sys
import tarfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harbor import smoke
from goal import inventory
from goal.seal import v
""", catalog.checksum, catalog.selected, catalog.repository, catalog.describe)


def validation(folder, version, *, reclaim=False):
    """Build a local, reviewable overlay on the pinned public C tree. No assignment or workflow."""
    from clients import hosted_job
    v.require(version in ('B', 'C'), 'unregistered validation build')
    package = folder/'benchmarks/goal'
    client = folder/'benchmarks/clients'
    package.mkdir(parents=True)
    client.mkdir(parents=True)
    public_catalog(package)
    for module in ('grade', 'heldout_grade', 'runner_holdout'):
        dest = package/(module+'.py')
        if not reclaim and module in ('grade', 'heldout_grade'):
            # Keep the sealed client and V/T2/T3 trees reproducible.
            dest.write_bytes(hosted_job._git('cat-file', 'blob',
                'fa32611d0a53ccb129d9ee507128a416f7691441:benchmarks/goal/'+dest.name))
        else:
            shutil.copyfile(HERE/dest.name, dest)
    # V and the already reviewed F workflow use the pre-CLI relay. Its
    # public bytes must remain reproducible as the desktop gains new clients.
    revision = '944df67fa84e8ece22020eb9c3fb4e8b89bbcc69'
    (client/'native_link.py').write_bytes(hosted_job._git(
        'cat-file', 'blob', revision+':benchmarks/clients/native_link.py'))
    for module in ('native_receipt.py', 'native_runner.py'):
        (client/module).write_bytes(hosted_job._git('cat-file', 'blob',
            '49225cd8c463d19a43ded490b63245b15dd1f6bc:benchmarks/clients/'+module))
    for module in ('heldout_link', 'runner_cache'):
        shutil.copyfile(HERE.parent/'clients'/(module+'.py'), client/(module+'.py'))
    # Both snapshots were already built on the public branch. Switch only
    # the three product files and their measured source inventory.
    build = hosted_job.C_BUILD if version == 'C' else hosted_job.BEFORE_C_BUILD
    for name in ('sources.json', 'sources/mu-b/app/coding/submission.c', 'sources/mu-b/app/coding/submission.h',
                 'sources/mu-b/app/options.c'):
        dest = client/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(hosted_job._git('cat-file', 'blob', build+':benchmarks/clients/'+name))


def clients(folder, version, *, reclaim=False, batch=False):
    """Overlay on the reviewed validation tree. No workflow, assignment, desktop or journal."""
    from clients import preflight
    validation(folder, version, reclaim=reclaim)
    target = folder/'benchmarks/clients'
    for name in (*preflight.CLI_MODULES, 'codex_hooks.json', 'cli_receipt.py', 'native_job.py',
                 'delivery_work.sh', 'native_link.py', 'native_receipt.py', 'native_runner.py'):
        source = HERE.parent/'clients'/name
        if name == 'codex_bridge.py' and not batch:
            from clients import hosted_job
            original = 'f1db4538e631cc77bcbecb67e6419cad7d027c08:benchmarks/clients/'+name
            (target/name).write_bytes(hosted_job._git('cat-file', 'blob', original))
            continue
        v.require(source.name == name and source.is_file() and not source.is_symlink(), 'unavailable client input')
        shutil.copyfile(source, target/name)
    # The runner has only the published snapshots. Keep the local build's
    # inventory checks, but never read the desktop manifest or Git history.
    script = inspect.getsource(preflight)
    local = inspect.getsource(preflight.revisions)
    v.require(script.count(local) == script.count('guest.snapshot(') == 1, 'changed source loader')
    public = 'sys.path.insert(0, str(HERE))\nfrom public_sources import revisions, snapshot\n'
    (target/'preflight.py').write_text(script.replace(local, public).replace('guest.snapshot(', 'snapshot('))


def matrix(folder, version):
    """Prepare the build tests alongside already published product files and historical controls."""
    from clients import preflight
    from clients import hosted_job
    from amd64 import matrix as suites
    validation(folder, version)
    client = folder/'benchmarks/clients'
    lock = v.parse((client/'sources.json').read_bytes())['mu-b']
    commit = lock['commit']
    published = preflight.guest.snapshot(hosted_job.AFTER_PROBE, 'clean')
    manifest = {}
    for name, (mode, data) in preflight.guest.snapshot(commit, 'clean').items():
        if not suites.selected(name):
            continue
        manifest[name] = [mode, len(data), v.sha(data)]
        if name.split('/')[0] in suites.PRODUCT or published.get(name) == (mode, data):
            continue
        v.require('/evidence/' not in name and not name.endswith(('.jsonl', '.zip', '.gz')),
                  'unexpected study artifact in matrix overlay')
        if name in ('tests/guest/verify.sh', 'tests/guest/supervisor.py'):
            target = folder/name
        else:
            target = client/'verification'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(mode & 0o777)
    product = {n: value for n, value in manifest.items() if n.split('/')[0] in suites.PRODUCT}
    v.require(len(product) == lock['count'] and v.sha(suites.canonical(product)) == lock['digest'],
              'different product in final release')
    (client/'matrix.json').write_bytes(suites.canonical(dict(commit=commit, source=manifest))+b'\n')
    guest = folder/'tests/guest'
    (guest/'amd64').mkdir(parents=True)
    for name in ('matrix.py', 'repository_setup.py'):
        shutil.copyfile(Path(suites.__file__).with_name(name), guest/'amd64'/name)


def probe(folder):
    """Only a diagnostic overlay, applied on top of the validation B tree."""
    package = folder/'benchmarks/goal'
    client = folder/'benchmarks/clients'
    package.mkdir(parents=True)
    client.mkdir(parents=True)
    for module in ('runner_probe.py', 'grade_signals.py'):
        shutil.copyfile(HERE/module, package/module)
    # This overlay never changes a scoring tree or recovers a failed guest.
    worker = (HERE/'runner_grade.py').read_bytes()
    stop = b'        raise ValueError("guest failed")'
    v.require(worker.count(stop) == 1, 'changed grading failure boundary')
    (package/'runner_grade.py').write_bytes(worker.replace(stop,
        b'        from runner_probe import failed\n        failed(raw)\n'+stop))
    source = (HERE.parent/'clients/heldout_link.py').read_bytes()
    v.require(source.count(b'import runner_holdout') == 1, 'changed calibration entry point')
    (client/'heldout_link.py').write_bytes(source.replace(b'import runner_holdout',
                                                        b'import runner_probe as runner_holdout'))


def export(folder):
    specs = controls(ROOT / "docs/acceptance/r34-r41")
    package = folder / "benchmarks/goal"
    guest = folder / "tests/guest/amd64"
    package.mkdir(parents=True)
    guest.mkdir(parents=True)
    for name in ("runner_fetch.py", "runner_grade.py", "grade.py", "images.py", "rootfs.py", "source.json"):
        shutil.copyfile(HERE / name, package / name)
    for name in ("alpine.lock", "init", "smoke.sh", "boot.py"):
        shutil.copyfile(ROOT / "tests/guest/amd64" / name, guest / name)
    shutil.copyfile(ROOT / "tests/guest/launch.py", guest.parent / "launch.py")
    public_catalog(package)
    (package / "inventory.py").write_text(f"ARCHIVE = {catalog.inventory.ARCHIVE!r}\n")
    (package / "seal.py").write_text("import verify_goal as v\n")
    subset(package.parent / "verify_goal.py", f"""import hashlib
import json
import re
from live import deep_swe

A = {v.A!r}
D = deep_swe.runner.DEEP_SWE
""", v.require, v.integer, v.label, v.fingerprint, v.sha, v.canonical, v.object_digest, v.parse, v.rewards)
    (package / "public.json").write_text(json.dumps(specs, indent=2) + "\n")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        export(Path(sys.argv[1]))
    elif len(sys.argv) == 4 and sys.argv[1] == 'validation':
        validation(Path(sys.argv[3]), sys.argv[2])
    elif sys.argv[1:2] in (['clients'], ['clients-t1']) and (len(sys.argv) == 4 or
                                                            len(sys.argv) == 5 and sys.argv[4] == '--batch'):
        clients(Path(sys.argv[3]), sys.argv[2], reclaim=sys.argv[1] == 'clients-t1', batch=len(sys.argv) == 5)
    elif len(sys.argv) == 4 and sys.argv[1] == 'matrix':
        matrix(Path(sys.argv[3]), sys.argv[2])
    else:
        sys.exit("expected OUTPUT or validation|clients|clients-t1|matrix B|C OUTPUT")
