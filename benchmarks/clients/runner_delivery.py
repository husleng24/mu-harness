"""Reconcile the synthetic Submission, read-only collection and clean D1 grader."""
import base64
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import edit_job as edit
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'goal'))
import collect
import runner_commit

v = collect.v


def facts(tag, observed, allow):
    for key in ('request_sha256', 'reply_sha256'):
        values = observed[key]
        v.require(type(values) is list and len(values) == len(set(values)) == 4, 'delivery exchanges')
        for value in values:
            v.fingerprint(value)
    tip = observed['tip']
    if allow:
        v.fingerprint(tip, 40)
    expected = dict(requests=4, allowed=2+int(allow), denied=int(not allow), write_status='ok', read_status='ok',
                    commit_status='ok' if allow else 'denied', tip=tip if allow else None,
                    request_sha256=observed['request_sha256'], reply_sha256=observed['reply_sha256'])
    v.require(v.canonical(observed) == v.canonical(expected), 'delivery observation mismatch')
    return dict(expected, case=tag)


def collection(project, identity, tip, record, data):
    """No raw worktree, patch, bundle or console text may enter the public report."""
    base = identity['head']
    v.require(0 < len(record) <= 1024 and len(data) <= 43692, 'delivery size')
    with tempfile.TemporaryDirectory(dir=project) as d:
        folder = Path(d)/'collection'
        folder.mkdir(mode=0o700)
        (folder/'receipt.json').write_bytes(record.encode())
        if data != '-':
            blob = base64.b64decode(data, validate=True)
            v.require(0 < len(blob) <= 32768, 'delivery bundle size')
            (folder/'candidate.bundle').write_bytes(blob)
        try:
            delivery, bundle = collect.read(base, 0, d)
        except collect.Unavailable as error:
            v.require(tip is None and str(error) == 'no_commit' and data == '-'
                      and v.parse(record)['tree'] == identity['tree'], 'delivery refusal')
            return None
        v.require(delivery['tip'] == tip and delivery['tree'] != identity['tree'], 'delivery tip')
        return delivery, bundle


def review(lines, project, spec):
    """Validate all closures and the final unmount before booting either independent grader."""
    sectors = spec['disk']['bytes']//512
    identity = spec['identity']
    observed = [s for s in lines if s.startswith(('JOINT_', 'DISK=', 'WORKSPACE', 'EDIT_', 'DELIVERY_', 'WORK_JOB_EXIT='))]
    expected = ['JOINT_DISKS=verified', f'DISK=/dev/vda RO=1 SECTORS={sectors}',
                'WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880']
    controls, prepared, baselines = [], [], set()
    for name, allow in edit.CASES:
        tag = edit.label(name, allow)
        expected.append(f'DELIVERY_VIEW {tag} view-client')
        if allow:
            expected.append('DELIVERY_APPROVED')
        line = observed[len(expected)]
        prefix = 'DELIVERY_CLOSED '+tag+' '
        v.require(line.startswith(prefix), 'delivery order')
        controls.append(facts(tag, v.parse(line[len(prefix):]), allow))
        expected.append(line)
    for row in controls:
        tag = row['case']
        frozen, _, collected = observed[len(expected):len(expected)+3]
        kind, case, count, stamp, digest = frozen.split()
        v.require(kind == 'DELIVERY_FROZEN' and case == tag and count.isdecimal() and int(count) > 0, 'delivery freeze')
        v.fingerprint(stamp)
        v.fingerprint(digest)
        baselines.add((int(count), stamp))
        row.update(note_sha256=digest)
        kind, case, record, data = collected.split()
        v.require(kind == 'DELIVERY_COLLECTED' and case == tag, 'delivery collection order')
        pair = collection(project, identity, row['tip'], record, data)
        row.update(collection='collected' if pair else 'no_commit', receipt_sha256=v.sha(record.encode()))
        if pair:
            prepared.append((row, pair))
        expected.extend((frozen, f'DELIVERY_VIEW {tag} view-collector', collected))
    expected += ['DELIVERY_DETACHED=1', 'WORK_JOB_EXIT=0', 'WORKSPACE_UNMOUNTED=1']
    v.require(observed == expected and len(baselines) == 1 and len(prepared) == 2
              and len({row['note_sha256'] for row in controls}) == 4
              and len({row['reply_sha256'][0] for row in controls}) == 4
              and len({row['tip'] for row, _ in prepared}) == 2, 'delivery controls or cleanup')
    print('Verified frozen deliveries and both denials', flush=True)
    for row, pair in prepared:
        row['independent'] = runner_commit.verify(project, spec, *pair)
        print('Verified independent negative control', row['case'], row['independent']['log_sha256'], flush=True)
    entries, stamp = baselines.pop()
    return dict(controls=controls, base_entries=entries, base_sha256=stamp, simulated_requests=16,
                kind='native_commit_control', unmounted=True, disk=spec['disk'], project_uid=1010, collector_uid=1011,
                identity={k: identity[k] for k in ('head', 'tree', 'disk_sha256')})
