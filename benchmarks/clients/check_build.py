"""Reconstruct A/B driver identities from Git and three retained KVM controls, without running a guest."""
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_joint
from check_joint import v
from public_control import Sources, preflight

ROOT = HERE.parents[1] / 'docs/acceptance/r34-r41'
# These build inputs are identical in the three public snapshots. Keep a local
# history reference so the audit survives removal of the temporary branch.
HARNESS = '3009fa7b3371aee2dbe26abb8c9b9184927d2f83'
INPUTS = ('benchmarks/clients/guest.py', 'benchmarks/clients/CMakeLists.txt',
          'benchmarks/clients/attempt.c', 'benchmarks/clients/submission.c',
          'tests/guest/launch.py', 'tests/guest/amd64/boot.py',
          'tests/guest/amd64/debian.lock', 'tests/guest/amd64/alpine.lock')


def build_record(name, product, inputs, binary):
    """Canonicalize the measured guest.build recipe, excluding test prompts and synthetic limits."""
    folder = '/tmp/build-' + name
    run = ['/usr/bin/setpriv', '--nnp', 'cmake']
    return dict(product=product, inputs=inputs, arch='x86_64', entry='mu_submission_open/run',
                uid=1002, gid=1002, groups=[], env=dict(PATH='/usr/bin:/bin', LC_ALL='C.UTF-8', HOME=folder),
                argv=[run + ['-S', '/control', '-B', folder, '-DMU_SOURCE=/source/' + name,
                             '-DMU_BUILD_DEEPSEEK=ON', '-DMU_BUILD_TESTS=OFF', '-DMU_BUILD_EXAMPLE=OFF',
                             '-DCMAKE_BUILD_TYPE=Release'],
                      run + ['--build', folder, '-j4', '--target', 'attempt']],
                executable=folder + '/attempt', binary_sha256=binary)


def measured_candidate(root, data, product, proof):
    """Bind a separately exported product to the same read-only controls and B build recipe."""
    check_joint.review(root/'evidence', data, product=product)
    v.require(data['builds']['mu-a'] == proof['A']['binary_sha256']
              and data['builds']['mu-b'] != proof['B']['binary_sha256']
              and all(product[k] != proof[tag]['product'][k] for k in ('digest', 'commit') for tag in 'AB'),
              'unexpected build reuse or baseline drift')
    return build_record('mu-b', product, proof['B']['inputs'], data['builds']['mu-b'])


def reconstruct():
    root = ROOT / 'evidence'
    proof = {'observations': {}}

    def observed(name):
        raw = (root / name).read_bytes()
        proof['observations'][name] = v.sha(raw)
        return v.parse(raw)

    reads = observed('joint-kvm.json')
    edits = observed('edits-kvm.json')
    delivery = observed('delivery-kvm.json')
    check_joint.review(root, reads)
    check_joint.review_edits(reads, edits)
    check_joint.review_delivery(root, edits, delivery)
    with tempfile.TemporaryDirectory() as folder:
        Sources(Path(folder)).write()
        sources = v.parse((Path(folder) / 'sources.json').read_bytes())
    v.require(v.canonical(sources) == v.canonical(reads['sources']), 'changed source snapshot')
    git = preflight.guest.git
    inputs = {path: v.sha(git('cat-file', 'blob', HARNESS + ':' + path)) for path in INPUTS}
    for tag in 'AB':
        name = 'mu-' + tag.lower()
        proof[tag] = build_record(name, sources[name], inputs, reads['builds'][name])
    return proof


if __name__ == '__main__':
    m = v.parse((ROOT / 'manifest.json').read_bytes())
    pin = m['native_builds']
    measured = reconstruct()
    v.require(v.canonical(measured) == v.canonical(v.artifact(ROOT, pin['artifact'], pin['sha256'])),
              'different measured native build')
    v.check_native_builds(m, measured)
    for tag in 'AB':
        print(tag, 'x86_64 mu_submission_open/run', measured[tag]['binary_sha256'],
              'build', v.object_digest(measured[tag]))
