"""Measure the explicitly selected local deployment, without starting a task or contacting a service."""
from dataclasses import dataclass
import os
from pathlib import Path

from verify_goal import fingerprint, object_digest, require, sha
from . import calibration, local_guest, local_inputs, prepare_hosted, trial_runner, verify_plan

ROOT = Path(__file__).resolve().parents[2]
GRANT = verify_plan.LOCAL_GRANT
BINARY = 'e82236300183a6eaba180b30dfea07b05e68647bd9820e783679089a497eb4a5'
FIRMWARE = 'dfcd9199b7cf25a4834db415aaa5e2d07eef55afa6139653f805687da4ea89bd'
LIBRARIES = '6590410ae66daf89e5fb7f6a3beea3a2323d6f624109cf8151d0750d29b1eed3'
CACHE = 'feb2dd79991e3aab3f589a8faba4d7de5c26e3c5cfdfd6e72f16eae253553625'
PLATFORM = 'macOS arm64, QEMU 11.2.0 TCG x86_64 Linux'
TOOLS = (*prepare_hosted.TOOLS, 'tests/guest/amd64/checked.py',
         'benchmarks/r67_r71/local_guest.py', 'benchmarks/r67_r71/local_inputs.py',
         'benchmarks/r67_r71/calibration.py')


def _inventory(folder, expected):
    require(object_digest({f.name: sha(f.read_bytes()) for f in folder.iterdir()}) == expected,
            'changed QEMU dependency')


def tools(root):
    require(sha(verify_plan.read(root/'local-consent.json')) == GRANT, 'missing local grant')
    base = Path.home()/'.mu-r67-private/qemu'
    require(not os.path.lexists(base/'run'), 'unreconciled local guest')
    qemu = base/'tool/qemu/11.2.0'
    local = local_guest.Local(qemu/'bin/qemu-system-x86_64', qemu/'share/qemu', BINARY,
                              libraries=base/'tool/lib')
    local.environment()
    _inventory(local.firmware, FIRMWARE)
    _inventory(local.libraries, LIBRARIES)
    client = base/'linux'
    require(local_inputs.verify(client)['cache_sha256'] == CACHE, 'different guest dependencies')
    return local, client


def _committed(paths):
    """Freeze implementation paths independently of later evidence-only commits."""
    git = prepare_hosted._git
    commit = git(ROOT, 'log', '-1', '--format=%H', '--', *paths).decode().strip()
    fingerprint(commit, 40)
    tree = prepare_hosted._tree(ROOT, commit, *paths)
    require(set(tree) == set(paths), 'missing tracked guest input')
    for name, (mode, oid) in tree.items():
        path = ROOT/name
        require(path.resolve(strict=True) == path and path.is_file()
                and bool(path.stat().st_mode & 0o111) == bool(mode & 0o111)
                and git(ROOT, 'hash-object', '--no-filters', name).strip() == oid, 'changed local executor')
    return commit, object_digest({p: [mode, oid.decode()] for p, (mode, oid) in tree.items()})


@dataclass(frozen=True)
class Deployment:
    local: local_guest.Local
    client: Path
    commit: str
    platform_sha256: str

    def screening(self):
        return dict(local=self.local, client=self.client, commit=self.commit,
                    platform_sha256=self.platform_sha256)

    def binding(self):
        return dict(commit=self.commit, platform_sha256=self.platform_sha256, grant_sha256=GRANT)


def measure(root):
    local, client = tools(root)
    commit, executor = _committed((*TOOLS, *calibration.SOURCES))
    pin = object_digest(dict(platform=PLATFORM, grant=GRANT, qemu=BINARY, firmware=FIRMWARE,
                             libraries=LIBRARIES, cache=CACHE, executor=executor, commit=commit))
    return Deployment(local, client, commit, pin)


def executor(deployment, *, product_commit=None):
    """Identify the serial executor and the bytes actually entering each guest."""
    commit, code = _committed(('benchmarks/r67_r71/trial_runner.py', 'benchmarks/r67_r71/local_build.py',
                               'benchmarks/r67_r71/local_products.py', 'benchmarks/r67_r71/trial_guest.py',
                               'benchmarks/r67_r71/product_snapshot.py', 'benchmarks/r67_r71/local_platform.py',
                               *trial_runner.GRADER))
    def digest(files):
        return object_digest(trial_runner.inventory(files))
    inputs = {path: (0o100644, (ROOT/path).read_bytes()) for path in calibration.SOURCES}
    selected = commit if product_commit is None else product_commit
    guest = dict(commit=commit, calibration=digest(inputs), grader=digest(trial_runner.sources(True)),
                 manifest_sha256=digest(trial_runner.sources(False, commit=selected)))
    guest['executor_sha256'] = object_digest([deployment.binding(), commit, code, guest])
    return guest


def client_manifest(deployment, version):
    """Verify the selected sources and executor before opening a case."""
    if version['entry'] == 'mu run':
        measured = executor(deployment, product_commit=version['commit'])
        require(measured['manifest_sha256'] == version['source_sha256']
                and measured['executor_sha256'] == version['executor_sha256'], 'different frozen product')
        return measured['manifest_sha256']
    from . import native_image
    native_image.verify(deployment.client/'cache', version['entry'], version)
    files = trial_runner.sources(False, version['entry'])
    manifest = object_digest(trial_runner.inventory(files))
    require(object_digest([manifest, version['adapter_sha256']]) == version['executor_sha256'],
            'different native executor')
    return manifest


def check_baseline(commit, expected, measured):
    """The local entry gains --installed. All other bytes must match the previous clean build."""
    name = 'benchmarks/r67_r71/trial_guest.py'
    files = trial_runner.sources(False)
    require(object_digest(trial_runner.inventory(files)) == measured['manifest_sha256'],
            'changed local trial input')
    files[name] = (0o100644, prepare_hosted._git(ROOT, 'show', commit+':'+name))
    require(object_digest(trial_runner.inventory(files)) == expected, 'different baseline inputs')
