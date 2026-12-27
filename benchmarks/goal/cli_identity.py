"""Match the released CLI packages with their measured study entries, independent of settings."""
from pathlib import Path
from . import study_plan
from .journal import v


# Public release tags observed separately from npm. Neither tarball claims a gitHead.
_RELEASES = {
    'Pi': ('@earendil-works/pi-coding-agent', '1.12.0', '145f6b3a1f9239e82e587ad60a17290227ae1b55',
           'clients/pi/dist/bundle/cli.js'),
    'Codex': ('@openai/codex', '0.180.0', 'cc8ab2ea5654c15673ca3095fee461c88429a0c3',
              'clients/codex/bin/codex'),
}


def common_entries(observations, installed):
    entries = observations[0]['entries']
    v.require(len(observations) == 3 and all(row['arch'] == 'x86_64' and row['accelerator'] == 'kvm'
              and row['entries'] == entries and row['installed_sha256'] == installed for row in observations),
              'different CLI packages or guest entry points')
    for path in ('clients/bin/node', *(source[3] for source in _RELEASES.values())):
        v.fingerprint(entries[path])
    return entries


def measured(root, plan):
    """Reconstruct only the source and binary portion. Fresh runtime measurements remain mandatory."""
    assets = v.parse((root/'conditions.json').read_bytes())['assets']
    v.require(study_plan.toolchain_sha256(plan['tasks'], assets) == plan['policy']['toolchain_sha256'],
              'different CLI toolchain')
    pins = {}
    for lock in ('packages.json', 'packages-x86_64.json'):
        name = 'benchmarks/clients/'+lock
        raw = (Path(__file__).resolve().parents[2]/name).read_bytes()
        v.require(v.sha(raw) == assets[name], 'changed package lock')
        pins.update(v.parse(raw))
    receipt = plan['native_builds']
    proof = v.artifact(root, receipt['artifact'], receipt['sha256'])
    v.check_native_builds(plan, proof)
    observations = {k: v.artifact(root, 'evidence/'+k, digest) for k, digest in proof['observations'].items()}
    entries = common_entries(list(observations.values()), assets['installed_sha256'])
    result = {}
    for version, (name, release, commit, path) in _RELEASES.items():
        client = version.lower()
        pkg = pins[name]
        reports = [c['version'] for c in observations['joint-kvm.json']['controls'] if c['client'] == client]
        expected = release if client == 'pi' else 'codex-cli '+release
        v.require(reports == [expected, expected] and pkg['version'] ==
                  (release if client == 'pi' else release+'-linux-x64'), 'different package version')
        source = dict(commit=commit, package=pkg, installed_sha256=assets['installed_sha256'])
        if client == 'pi':
            source.update(node=pins['node-linux-x64'], node_sha256=entries['clients/bin/node'])
        result[version] = dict(origin='official', entry=client, release=release, commit=commit, arch='x86_64',
                               source_sha256=v.object_digest(source), binary_sha256=entries[path])
    return result


# Expected from the reviewed guest entry arguments and normalized provider
# settings. An actual launch measurement is required independently.
CONFIG = {
    'Pi': '6734023279773a35a01f1fd80f50ddf301b9f0444f118f479b566c652533c6dc',
    'Codex': 'df0ab60f43847a066a2a0397d1d48efbff79e56d6e13fc1a33e1e53a8ec0856e',
}


def expected(root, plan, selected):
    """Describe both CLI entries in the chosen runner tree, without launching or registering them."""
    from clients import hosted_job as h
    v.require(selected in h.FINAL, 'unknown final runner')
    entries = measured(root, plan)
    for version, identity in entries.items():
        binding = dict(tree_sha256=h.FINAL[selected].hex(), client=identity['entry'], mode='--cli-study')
        identity.update(driver_build_sha256=v.object_digest(binding), config_sha256=CONFIG[version])
    return entries


def check(root, plan):
    entries = (expected(root, plan, v.final_product(plan)) if plan['versions']['F'] is not None
               else measured(root, plan))
    for version, fields in entries.items():
        identity = plan['versions'][version]
        if identity is not None:
            v.require(all(identity.get(key) == value for key, value in fields.items()),
                      'different official client identity')
