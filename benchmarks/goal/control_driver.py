"""One local, unscored two-turn D1 control with an authenticated, disconnected guest."""
import argparse
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d, hosted_proof, native_admission, native_evidence
from clients import transport_control, transport_session

v = d.v
CLIENT = {'F': 'mu-b', 'Pi': 'pi', 'Codex': 'codex'}


def admit(private, folder, version):
    v.require(version in CLIENT and not folder.is_symlink() and folder.resolve(strict=True).parent ==
              private.resolve(strict=True), 'invalid control folder')
    report, plan, checks, attempts, prior = v._review(d.ROOT)
    v.control_order('transport', attempts, checks)
    selected = v.final_product(plan)
    v.require(report['summary']['selected'] == checks['R41/F/linux/defaults']['selected'] == selected
              and 'R41/'+version+'/linux/transport' not in checks
              and all(plan['versions'][client] for client in CLIENT)
              and not any(k.startswith('R41/') for k in attempts), 'wrong control phase')
    registered, history = d.registered()
    v.require(plan == registered and history == prior and d.journal.Journal(private, plan).closed_history() == prior,
              'unreviewed trial activity')
    return plan, checks['R34/A/linux/grade_D1'], selected


def endpoint(private, folder, version, *, closed):
    plan, grader, selected = admit(private, folder, version)
    evidence = d.verified_endpoint(folder, 'D1', CLIENT[version], plan, closed=closed, version=selected)
    job = evidence['deployment'] if closed else evidence[1]
    v.require(job.get('control') is True and job['product'] == selected, 'not a final transport control')
    return plan, grader, selected, evidence


def check(plan, grader, version, launch, boot, receipt):
    native_evidence._launch(plan, 'D1', version, launch, boot, receipt, grader)
    v.require(receipt['collection']['status'] == 'no_commit'
              and receipt['independent']['rewards'] == grader['rows'][0]['rewards']
              and receipt['end']['counts'] == [2, 1, 1] and receipt['end']['returncode'] == 0,
              'unexpected control effect')
    native_evidence._delivery(plan, 'D1', receipt['collection'], receipt['independent'], {}, grader)


def run(private, folder, version):
    _, key = d.linked_host.endpoint.private(folder)
    try:
        plan, grader, selected, (ready, job) = endpoint(private, folder, version, closed=False)
        d.save(folder, 'started.json', dict(version=version, head=job['head'], run=ready['run'],
                                            selected=selected, plan=plan['plan_sha256'], synthetic=True))
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            session = boot = flat = None

            def attach(raw):
                nonlocal session, boot, flat
                v.require(session is None, 'duplicate control launch')
                boot, flat = native_admission.machine(d.ROOT, plan, raw, 'D1', version, grader, d.scope())
                d.save(folder, 'boot.json', boot)
                name = 'mu' if version == 'F' else CLIENT[version]
                control = transport_control.Control(Path(tmp), name, boot['head'])
                task = boot['prompt'].encode()
                session = (transport_session.Mu(control, task, selected == 'C') if name == 'mu'
                           else transport_session.Cli(control, task))
                return session

            channel = d.linked_host.connection(folder, ready['run'])
            counts, raw, tls = d.native_link.conversation(channel, attach)
            d.save(folder, 'checked.json', tls)
            receipt = v.parse(raw)
            d.save(folder, 'private.json', receipt)
            v.require(counts == (2, 1, 1) and v.canonical(receipt).encode() == raw, 'incomplete control')
            check(plan, grader, version, flat, boot, receipt)
            review = session.finish(receipt['end'])
            d.save(folder, 'control.json', dict(meter=session.control.finish(), review=review))
    finally:
        key.unlink(missing_ok=True)


def review(private, folder, version):
    plan, grader, selected, proof = endpoint(private, folder, version, closed=True)
    v.require(not proof['deployment'].get('diagnostic'), 'diagnostic cannot certify transport')
    run = hosted_proof._endpoint(proof, 'D1', CLIENT[version], 'trial', 5)
    v.require(d.load(folder, 'started.json') == dict(version=version, head=proof['deployment']['head'], run=run,
              selected=selected, plan=plan['plan_sha256'], synthetic=True), 'different control')
    raw = v.canonical(d.load(folder, 'boot.json')).encode()
    boot, flat = native_admission.machine(d.ROOT, plan, raw, 'D1', version, grader, d.scope())
    receipt = d.load(folder, 'private.json')
    check(plan, grader, version, flat, boot, receipt)
    saved = d.load(folder, 'control.json')
    v.require(saved['review']['end'] == receipt['end'], 'changed terminal report')
    item = dict(flat, exit=0, rounds=2, passed=v.CASES['transport'], model=plan['policy']['model'],
                log_sha256=receipt['log_sha256'])
    v.check_control(plan, 'R41/'+version+'/linux', 'transport', item)
    # Only digest references to the public prompt and the plaintext receipt.
    facts = dict(launch_sha256=v.object_digest(boot), receipt_sha256=v.object_digest(receipt),
                 machine={k: value for k, value in boot.items() if k != 'prompt'},
                 guest=receipt['guest'], unmounted=receipt['unmounted'], collection=receipt['collection'],
                 independent=receipt['independent'], **saved)
    v.require('prompt' not in facts['machine'], 'unredacted control')
    return dict(platform='linux', commit=plan['versions'][version]['commit'],
                checks=dict(transport=True), details=dict(transport=item), hosted=proof, control=facts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('run', 'review'))
    parser.add_argument('client', choices=CLIENT)
    parser.add_argument('private', type=Path)
    parser.add_argument('folder', type=Path)
    options = parser.parse_args()
    if options.action == 'run':
        run(options.private, options.folder, options.client)
    else:
        proposed = review(options.private, options.folder, options.client)
        d.save(options.folder, 'proposal.json', proposed)
        print(v.canonical(dict(version=options.client, control=True, inference=False,
                               sha256=v.sha((options.folder/'proposal.json').read_bytes()))))
