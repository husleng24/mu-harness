"""Reconcile retained D1 client observations with prior independent records."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_receipts as check
import joint_project
import runner_fixture
from goal.journal import v


def review(root, data, *, product=None):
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
    if product is not None:
        clients['sources']['mu-b'] = product
    for key in ('entries', 'installed_files', 'installed_sha256', 'sources'):
        v.require(data[key] == clients[key], 'different client inputs')
    for key in ('disk_sha256', 'head', 'tree'):
        v.require(data['identity'][key] == workspace[key] == disk['identity'][key], 'different project')
    v.require(data['disk'] == disk['disk'], 'different disk')
    for key in ('log_sha256', 'initrd_sha256'):
        v.fingerprint(data[key])
        v.require(data[key] != clients[key], 'reused separate control')
    versions = check.preflight.revisions()
    if product is not None:
        versions["mu-b"] = product["commit"]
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


def review_delivery(root, prior, data):
    """Bind both graded tips to the original D1 inputs and earlier native builds."""
    import runner_delivery
    v.require(set(data) == set(prior) | {'project_uid', 'collector_uid'}
              and data['kind'] == 'native_commit_control' and data['synthetic'] is True and data['unmounted'] is True
              and v.integer(data['simulated_requests']) == 16
              and data['project_uid'] == 1010 and data['collector_uid'] == 1011
              and v.integer(data['host_elapsed_ms'], 1) < 300000, 'delivery identity')
    for key in ('arch', 'accelerator', 'builds', 'sources', 'entries', 'installed_files', 'installed_sha256',
                'disk', 'identity', 'base_entries', 'base_sha256', 'model_requests', 'guest_exit', 'final_populated'):
        v.require(v.canonical(data[key]) == v.canonical(prior[key]), 'delivery baseline drift')
    for key in ('memory_peak_bytes', 'cpu_usage_usec', 'pids_peak'):
        v.integer(data[key], 1)
    for key in ('log_sha256', 'initrd_sha256'):
        v.fingerprint(data[key])
        v.require(data[key] != prior[key], 'reused guest')
    baseline = v.parse((root / 'a-d1-kvm-2.json').read_bytes())['details']['grade_D1']
    cases = [('mu-a-no', False), ('mu-a-yes', True), ('mu-b-no', False), ('mu-b-yes', True)]
    identities, independent = data['identity'], []
    for original, (tag, allow) in zip(data['controls'], cases, strict=True):
        row = original.copy()
        v.require(row.pop('case') == tag and row.pop('collection') == ('collected' if allow else 'no_commit'),
                  'wrong collection status')
        v.fingerprint(row.pop('note_sha256'))
        receipt_digest = row.pop('receipt_sha256')
        v.fingerprint(receipt_digest)
        delivery = dict(status=original['collection'], base=identities['head'], tip=identities['head'],
                        tree=identities['tree'], patch_sha256='', bundle_sha256='')
        if allow:
            proof = row.pop('independent')
            v.require(proof['tip'] == row['tip'] != identities['head'] and proof['tree'] != identities['tree'],
                      'different delivered objects')
            for key in ('tip', 'tree', 'bundle_sha256', 'patch_sha256'):
                v.fingerprint(proof[key], 40 if key in ('tip', 'tree') else 64)
                delivery[key] = proof[key]
            for key in ('log_sha256', 'initrd_sha256', 'job_sha256'):
                v.fingerprint(proof[key])
            v.require(v.integer(proof['elapsed_ms'], 1) < 1800000, 'grader deadline')
            scores = dict(reward=0, p2p_passed=1404, p2p_total=1404, f2p_passed=0, f2p_total=108)
            expected = dict(tip=row['tip'], tree=proof['tree'], bundle_sha256=proof['bundle_sha256'],
                            patch_sha256=proof['patch_sha256'], log_sha256=proof['log_sha256'],
                            initrd_sha256=proof['initrd_sha256'], job_sha256=proof['job_sha256'],
                            elapsed_ms=proof['elapsed_ms'], arch='x86_64', accelerator='kvm', cpu=2, memory_mib=8192,
                            ancestor=True, guest_exit=0, input_sha256=identities['disk_sha256'],
                            base=identities['head'], verifier_sha256=baseline['verifier_sha256'], rewards=scores)
            v.require(v.canonical(proof) == v.canonical(expected), 'independent grade mismatch')
            independent.append(proof)
        # collect.script fixes both field order and separators, excluding the final LF.
        record = json.dumps(delivery, separators=(',', ':')).encode()
        v.require(v.sha(record) == receipt_digest, 'collection digest mismatch')
        runner_delivery.facts(tag, row, allow)
    for key in ('tip', 'tree', 'log_sha256', 'initrd_sha256', 'job_sha256', 'bundle_sha256', 'patch_sha256'):
        v.require(len({proof[key] for proof in independent}) == 2, 'reused delivery or grade')
    v.require(len({r['note_sha256'] for r in data['controls']}) == 4
              and len({r['reply_sha256'][0] for r in data['controls']}) == 4, 'reused synthetic data')
    return len(cases), len(independent)


def review_linked(root, raw, receipt):
    """Match the two peers' common receipt with a fresh linked four-case report."""
    previous = v.parse((root / 'connection-receipt.json').read_bytes())
    for key in ('client_sha256', 'server_sha256', 'transcript_sha256'):
        v.fingerprint(receipt[key])
        v.require(receipt[key] != previous[key], 'reused TLS identity or conversation')
    v.require(receipt['synthetic'] is True and receipt['tls'] == 'TLSv1.3'
              and receipt['client_sha256'] != receipt['server_sha256']
              and receipt['run'] == '52064604938' and v.integer(receipt['frames']) == 32
              and 33 <= v.integer(receipt['exchanges']) <= 254
              and receipt['result_sha256'] == v.sha(raw), 'incorrect linked receipt')
    original = v.parse((root / 'delivery-kvm.json').read_bytes())
    data = v.parse(raw)
    v.require(data['log_sha256'] != original['log_sha256'] and data['initrd_sha256'] != original['initrd_sha256']
              and not {c['note_sha256'] for c in data['controls']} &
                      {c['note_sha256'] for c in original['controls']}, 'reused offline case')
    edits = v.parse((root / 'edits-kvm.json').read_bytes())
    return review_delivery(root, edits, data)


if __name__ == '__main__':
    root = HERE.parents[1] / 'docs/acceptance/r34-r41/evidence'
    data = v.parse((root / 'joint-kvm.json').read_bytes())
    result = review(root, data)
    print(data['checks'], 'reads,', result['settled'], 'synthetic exchanges,', result['pending'], 'pending')
    edits = v.parse((root / 'edits-kvm.json').read_bytes())
    print(review_edits(data, edits), 'edit controls,', edits['simulated_requests'], 'synthetic exchanges')
    delivery = v.parse((root / 'delivery-kvm.json').read_bytes())
    tested, graded = review_delivery(root, edits, delivery)
    print(tested, 'commit decisions,', graded, 'independent grades,', delivery['simulated_requests'], 'synthetic exchanges')
    linked = v.parse((root / 'linked-receipt.json').read_bytes())
    tested, graded = review_linked(root, (root / 'linked-kvm.json').read_bytes(), linked)
    print(linked['frames'], 'linked frames,', tested, 'decisions,', graded, 'independent grades')
