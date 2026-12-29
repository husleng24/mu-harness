"""Offline admission of one authenticated study launch. No journal or provider access."""
from pathlib import Path

from clients import check_build, native_desktop
from . import study_plan
from .attempt import PLATFORM
from .journal import v


_SHARED = ('benchmarks/clients/packages.json', 'benchmarks/clients/packages-x86_64.json',
           'tests/guest/init', 'tests/guest/worker.py')


def _inputs(root, manifest, version=None):
    # _review checked the build pins and their three independent observations.
    # Use their immutable inventory, not the incoming client's own claim.
    pin = manifest['native_builds']
    proof = v.artifact(root, pin['artifact'], pin['sha256'])
    prior = v.artifact(root, 'evidence/delivery-kvm.json', proof['observations']['delivery-kvm.json'])
    v.fingerprint(prior['installed_sha256'])
    measured = {}
    for name in check_build.INPUTS + _SHARED:
        path = Path(__file__).resolve().parents[2]/name
        v.require(path.is_file() and not path.is_symlink(), 'unavailable native input')
        measured[name] = v.sha(path.read_bytes())
    inputs = {k: measured[k] for k in check_build.INPUTS}
    for tag in 'AB':
        name = v.MU_SLOT[tag]
        actual = check_build.build_record(name, prior['sources'][name], inputs, prior['builds'][name])
        v.require(v.canonical(actual) == v.canonical(proof[tag]), 'different native build inputs')
    if version in ('F', 'Pi', 'Codex'):
        version = v.final_product(manifest)
    if version == 'C':
        build = v.check_candidate_build(manifest, proof)
        slot = v.MU_SLOT[version]
        prior['sources'][slot] = build['product']
        prior['builds'][slot] = build['binary_sha256']
    measured['installed_sha256'] = prior['installed_sha256']
    return measured, prior


def assets(root):
    """Measure the shared toolchain used by study_plan.candidate before freezing the plan.

    root is the acceptance directory. Hash the actual driver inputs and guest
    locks plus the pinned installed inventory. Per-boot nonces stay outside
    this shared identity.
    """
    root = Path(root)
    _, manifest, _, _, _ = v._review(root)
    return _inputs(root, manifest)[0]


def launch(root, position, manifest, raw, *, scope, trial=1):
    """Return the private boot, flat Attempt launch and reviewed grader for the next study trial.

    Supply authenticated native_receipt.launch bytes and the actual shared
    policy object. The caller verifies freshness against boot_ms and owns
    the transport, approvals, budget, service window and final receipt.
    """
    boot, flat, grader, history = _measurement(Path(root), position, manifest, raw, scope)
    # No historical review can grant access to a new trial.
    reviewed, prior_history = v.next_trial(root, position, flat, trial=trial)
    v.require(history == prior_history and v.canonical(reviewed) == v.canonical(manifest),
              'changed study during admission')
    return boot, flat, grader


def recorded(root, position, manifest, raw, *, scope, trial, history):
    """Check the retained boot of a closed valid trial, never grant a new launch."""
    v.require(any(item[:2] == (position, trial) and not item[3] for item in history), 'not a closed valid trial')
    boot, flat, grader, current = _measurement(Path(root), position, manifest, raw, scope)
    v.require(history == current, 'changed study during audit')
    return boot, flat, grader


def _measurement(root, position, manifest, raw, scope):
    v.require(position in v.ORDER and type(scope) is dict and scope
              and type(raw) is bytes and 0 < len(raw) <= 65536, 'invalid diagnostic admission')
    stage, slot, version = position.split('/')
    _, current, checks, _, history = v._review(root)
    v.require(current['plan_sha256'] and v.canonical(manifest) == v.canonical(current),
              'unfrozen or changed study')
    grader = v.before_trial(stage, slot, checks)
    if stage == 'R41':
        v.require(checks['R41/F/linux/defaults']['selected'] == v.final_product(current),
                  'final driver differs from the selected default')
    boot, flat = machine(root, current, raw, slot, version, grader, scope)
    return boot, flat, grader, history


def machine(root, current, raw, slot, version, grader, scope):
    """Match a measured machine, without granting a trial or accepting a control."""
    measured, prior = _inputs(root, current, version)
    boot = native_desktop.verify_launch(raw, slot, version, current, prior, grader['identity'])
    v.require(v.live(boot) and 10**12 <= v.integer(boot.get('boot_ms')) < 10**13
              and v.integer(boot['max_requests']) == current['policy']['max_requests']
              and v.integer(boot['cpu']) == 2 and v.integer(boot['memory_bytes']) == 8192*2**20
              and boot['network'] == 'no-network', 'unverified diagnostic machine')
    program = current['versions'][version]
    flat = dict(boot['facts'], arch=boot['arch'], binary_sha256=boot['binary_sha256'],
                entry=program['entry'], driver_build_sha256=program['driver_build_sha256'],
                version_sha256=v.object_digest(program), max_tokens=boot['max_tokens'],
                accelerator=boot['accelerator'], cpu=boot['cpu'], memory_bytes=boot['memory_bytes'],
                network=boot['network'], scope_sha256=v.object_digest(scope),
                toolchain_sha256=study_plan.toolchain_sha256(current['tasks'], measured))
    v.require(all(v.canonical(flat[k]) == v.canonical(current['policy'][k]) for k in PLATFORM),
              'different native deployment')
    return boot, flat
