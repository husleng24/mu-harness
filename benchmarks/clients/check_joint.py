"""Reconcile retained D1 client observations with prior independent records."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_receipts as check
import joint_project
import runner_fixture
from goal.journal import v


def review(root, data):
    def read(name):
        return v.parse((root / name).read_bytes())

    clients = read('clients-kvm.json')
    disk = read('a-d1-kvm-2.json')['details']['grade_D1']
    workspace = read('d1-kvm-workspace.json')
    v.require(data['kind'] == 'checked_file_read_control' and data['checks'] == 8
              and data['arch'] == 'x86_64' and data['accelerator'] == 'kvm'
              and data['unmounted'] is True and data['project_uid'] == 1010
              and data['isolated_namespaces'] == ['pid', 'mnt', 'net']
              and all(v.integer(data[k]) == 0 for k in ('model_requests', 'guest_exit', 'final_populated'))
              and v.integer(data['host_elapsed_ms'], 1) < 300000, 'invalid guest control')
    for key in ('entries', 'installed_files', 'installed_sha256', 'sources'):
        v.require(data[key] == clients[key], 'different client inputs')
    for key in ('disk_sha256', 'head', 'tree'):
        v.require(data['identity'][key] == workspace[key] == disk['identity'][key], 'different project')
    v.require(data['disk'] == disk['disk'], 'different disk')
    for key in ('log_sha256', 'initrd_sha256'):
        v.fingerprint(data[key])
        v.require(data[key] != clients[key], 'reused separate control')
    versions = check.preflight.revisions()
    v.require(set(data['builds']) == set(versions) and len(set(data['builds'].values())) == 2,
              'incomplete attempt builds')
    for client in versions:
        v.fingerprint(data['builds'][client])
        v.require(data['builds'][client] != clients['builds'][client], 'reused fixed probe')
    versions.update(pi='1.12.0', codex='codex-cli 0.180.0')
    expected = [(c, n) for c in check.guest.CLIENTS for n in (2, 1)]
    v.require(data['submission_checks'] == [f'SUBMISSION_CHECK {c} {n}' for c, n in expected[:4]],
              'missing submission checks')
    for row, old, (client, limit) in zip(data['controls'], clients['controls'], expected, strict=True):
        check._control(row, client, limit, versions)
        config = (old['config_sha256'] if client in check.guest.ENTRY else
                  v.object_digest([f'/tmp/build-{client}/attempt', str(limit), check.guest.MODEL,
                                   check.guest.PROMPT, '4096']))
        v.require(row['config_sha256'] == config, 'different client configuration')
    original = check.guest.COMMAND
    try:
        check.guest.COMMAND = joint_project.READ
        return check._ledger(data['offline_ledger'], terms=runner_fixture.terms())
    finally:
        check.guest.COMMAND = original


def review_edits(prior, data):
    """Check the same A/B programs and original disk without sharing model calls."""
    import runner_client
    v.require(data['kind'] == 'native_edit_control' and data['synthetic'] is True
              and data['unmounted'] is True and data['simulated_requests'] == 12
              and all(v.integer(data[k]) == 0 for k in ('model_requests', 'guest_exit', 'final_populated'))
              and v.integer(data['host_elapsed_ms'], 1) < 300000, 'incomplete edit preflight')
    for key in ('accelerator', 'arch', 'builds', 'sources', 'entries', 'installed_files', 'installed_sha256',
                'disk', 'identity'):
        v.require(data[key] == prior[key], 'changed client, project or runtime')
    for key in ('initrd_sha256', 'log_sha256'):
        v.fingerprint(data[key])
        v.require(data[key] != prior[key], 'reused read-only receipt')
    v.fingerprint(data['base_sha256'])
    v.integer(data['base_entries'], 1)
    cases = [('mu-a-no', False), ('mu-a-yes', True), ('mu-b-no', False), ('mu-b-yes', True)]
    reply_ids = set()
    for original, (tag, allowed) in zip(data['controls'], cases, strict=True):
        facts = original.copy()
        v.require(facts.pop('case') == tag and v.integer(facts.pop('created')) == int(allowed),
                  'wrong case or unexpected frozen change')
        runner_client.edit_facts(tag, facts, allowed)
        reply_ids.add(facts['reply_sha256'][0])
    v.require(len(reply_ids) == 4, 'reused synthetic write proposal')
    return len(cases)


if __name__ == '__main__':
    root = HERE.parents[1] / 'docs/acceptance/r34-r41/evidence'
    data = v.parse((root / 'joint-kvm.json').read_bytes())
    result = review(root, data)
    print(data['checks'], 'reads,', result['settled'], 'synthetic exchanges,', result['pending'], 'pending')
    edits = v.parse((root / 'edits-kvm.json').read_bytes())
    print(review_edits(data, edits), 'edit controls,', edits['simulated_requests'], 'synthetic exchanges')
