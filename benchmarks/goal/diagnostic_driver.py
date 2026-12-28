"""Mac driver for one approved μ trial on an independently checked Actions job.

The operator supplies an independently reviewed service observation. No command
initializes or replaces a journal, edits the public registration, pushes a job
or reads the provider key implicitly. Keep the whole per-run directory private.
"""
import argparse
import base64
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent/"clients")]
from clients import native_link, linked_host
from goal import journal, native_admission, native_evidence, native_session, study_plan
from goal.journal import v

ROOT = HERE.parents[1]/'docs/acceptance/r34-r41'
START = date(2026, 12, 27)
DAYS = 21


def scope():
    """Freeze common authority, task resource limits and actual proposal rules, independent of slot."""
    rules = ('goal/native_scope.py', 'clients/native_shell.py', 'clients/native_project.py',
             'clients/joint_project.py', 'clients/workspace_view.py')
    return dict(grants=['open', 'read', 'search', 'evidence', 'log', 'write', 'execute', 'git'],
                subject='one clean public task, isolated disposable full checkout, no host or external execution',
                delivery='separate literal Git staging or commit on read-only candidate tree, no export or publication',
                ordinary='foreground worktree only, Git metadata read-only, cwd ., no background or stdin',
                approval='one reviewed proposal per decision, deny unrecognized, no human hints or retries',
                disclosure='approved task, client instructions and tools, public input, changes and observed feedback',
                grade='fresh disconnected KVM, registered grader, delivered commit or confirmed non-delivery',
                project=dict(cpu=2, memory_bytes=512*2**20, pids=64, swap=0, network='none',
                             command_ms=120000, merged_output_bytes=131072, bundle_bytes=8*2**20),
                implementation={k: v.sha((HERE.parent/k).read_bytes()) for k in rules})


def preview(private):
    """Read only the prior sealed preparation's redacted draft. Return a candidate without freezing it."""
    journal.database(private)
    draft = private/'preparation-30611a0/observation2/draft/manifest.json'
    assets = native_admission.assets(ROOT)
    rules = scope()
    manifest = v.parse((ROOT/'manifest.json').read_bytes())
    proposed = study_plan.candidate(manifest, v.parse(draft.read_bytes()), (ROOT/'approval.json').read_bytes(),
                                    scope=rules, assets=assets,
                                    service_days=[START+timedelta(days=n) for n in range(DAYS)])
    return proposed, dict(scope=rules, assets=assets, first_day=START.isoformat(), days=DAYS)


def save(folder, name, row):
    """Write once. No replacement of unreviewed records."""
    with (folder/name).open('xb') as output:
        output.write((v.canonical(row)+'\n').encode())
        output.flush()
        os.fsync(output.fileno())


def load(folder, name):
    return v.parse((folder/name).read_bytes())


def registered():
    plan, prior = v.reviewed_history(ROOT)
    record = load(ROOT, 'conditions.json')
    v.require(plan['policy'] and record['scope'] == scope() and record['assets'] == native_admission.assets(ROOT)
              and v.object_digest(record['scope']) == plan['policy']['scope_sha256']
              and study_plan.toolchain_sha256(plan['tasks'], record['assets']) == plan['policy']['toolchain_sha256'],
              'conditions changed')
    return plan, prior


def status(private):
    plan, history = registered()
    book = journal.Journal(private, plan)
    print(v.canonical(dict(balance=book.status(), closed=len(history), plan=book.plan)))
    v.require(book.closed_history() == history, 'unreviewed history')


def deployment(folder, position, plan, *, closed):
    _, slot, version = position.split('/')
    client = version.lower() if version in ('Pi', 'Codex') else v.MU_SLOT[version]
    return verified_endpoint(folder, slot, client, plan, closed=closed, version=version)


def verified_endpoint(folder, slot, client, plan, *, closed, version=None):
    """Recheck the public job, intended mode, desktop PEM and verified artifact copies."""
    from clients import hosted_job
    mode = 'calibration' if client == 'calibration' else 'trial'
    ready = load(folder, 'hosted-ready.json')
    cert, key = linked_host.endpoint.private(folder)
    v.require(ready['mode'] == mode and ready['tag'] == 'ready'
              and ready['payload_sha256'] == v.sha((folder/'ready.json').read_bytes())
              and key.exists() != closed, 'no verified endpoint')
    if slot.startswith('T'):
        version = v.final_product(plan)
    checked = hosted_job.verify(ready['head'], v.sha(cert.read_bytes()), slot, client, version=version)
    if not closed:
        return ready, checked
    report = load(folder, 'hosted-linked.json')
    v.require(all(report[k] == ready[k] for k in
                  ('head', 'run', 'job', 'mode', 'client_sha256', 'server_sha256'))
              and report['tag'] == 'linked' and report['tls'] == 'TLSv1.3' and report['cleanup'] is True
              and report['payload_sha256'] == v.sha((folder/'checked.json').read_bytes()),
              'unconfirmed endpoint closure')
    return dict(deployment=checked, ready=ready, linked=report)


def assignment(plan, prior, position, trial, paths):
    """Release only the calibrated next task to an admitted desktop. D already has public inputs."""
    v.require(position in v.ORDER, 'unexpected client or position')
    if position not in v.MU_TRIALS:
        from goal import cli_identity
        version = position.split('/')[-1]
        program = plan.get('versions', {}).get(version)
        v.require(type(program) is dict and program.get('origin') == 'official'
                  and program == cli_identity.expected(ROOT, plan, v.final_product(plan))[version],
                  'unregistered external client')
    if position in v.DIAGNOSTICS:
        v.require(paths is None, 'unexpected private inputs')
        return None
    from goal import catalog
    v.require(paths is not None and len(paths) == 3, 'missing sealed inputs')
    current, history, grader = v.next_position(ROOT, position, trial=trial)
    v.require(v.canonical(current) == v.canonical(plan) and history == prior, 'changed study')
    slot = position.split('/')[1]
    spec = catalog.grader_input(ROOT, *paths, slot)
    v.require(spec['slot'] == slot and all(v.canonical(spec[k]) == v.canonical(grader[k])
                                          for k in ('disk', 'identity')), 'different calibrated task')
    return spec


def run(private, folder, position, key, *, trial=1, inputs=None):
    """Single attempt, no provider call until every admission check and the durable reserve."""
    _, secret = linked_host.endpoint.private(folder)
    try:
        plan, prior = registered()
        ready, checked = deployment(folder, position, plan, closed=False)
        book = journal.Journal(private, plan)
        observed = load(folder, 'terms.json')
        v.require(book.closed_history() == prior, 'unreviewed trial')
        v.require(folder.parent.resolve() == private.resolve() and key and key.isascii()
                  and not book.events(position, trial=trial), 'unavailable attempt')
        spec = assignment(plan, prior, position, trial, inputs)
        save(folder, 'started.json', dict(run=ready['run'], position=position, trial=trial, plan=book.plan,
                                          launch_tree=checked['tree'], terms=v.object_digest(observed)))

        def admit(raw):
            nonlocal session
            boot, launch, _ = native_admission.launch(ROOT, position, plan, raw, scope=scope(), trial=trial)
            v.require(session is None, 'repeated launch')
            save(folder, 'boot.json', boot)
            def checkpoint(info):
                index = len(session.grants)+1
                save(folder, f'review-{index:02d}.json', info)
                print('Reviewed outbound request', index, flush=True)

            from goal import cli_session
            adapter = native_session if position in v.MU_TRIALS else cli_session
            session = adapter.Session(ROOT, private, ready['run'], position, plan, boot, launch, observed, key,
                                      grants=frozenset(scope()['grants']), checkpoint=checkpoint, trial=trial)
            print('Verified native admission', position, flush=True)
            return session

        session = None
        channel = linked_host.connection(folder, ready['run'])
        # Exercise the new desktop reader on the first cache-enabled deployment
        # before sending a guest permission, reserving money or starting the trial.
        from clients import hosted_job, native_desktop
        if checked['before'] == hosted_job.BEFORE_CACHE:
            save(folder, 'transport.json', native_desktop.interrupted_probe(channel))
        counts, raw, proof = native_link.conversation(channel, admit, assignment=spec)
        save(folder, 'checked.json', proof)
        # Preserve the authenticated grade even if later evidence review stops.
        save(folder, 'private.json', dict(counts=counts, receipt=base64.b64encode(raw).decode(),
                                          votes=session.scope.votes if position in v.MU_TRIALS else session.votes,
                                          confirmed=session.confirmed,
                                          ended=session.ended, grants=session.grants, commands=session.commands))
        save(folder, 'capture.json', session.finish(counts, raw))
        print('Authenticated private receipt', position, counts, v.canonical(book.status()), flush=True)
    finally:
        secret.unlink(missing_ok=True)


def check_reviews(folder, receipt, capture):
    """Bind each private command and its actual feedback to the pre-dispatch reviews.

    The last action batch may never have reached another model request.
    Do not infer a visible observation from the terminal report alone.
    """
    turns = capture['turns']
    paths = [f'review-{n+1:02d}.json' for n in range(len(turns))]
    v.require(sorted(p.name for p in folder.glob('review-*.json')) == paths, 'different disclosure count')
    outputs, previous, required = {}, 0, set()
    for name, grant, turn in zip(paths, receipt['grants'], turns, strict=True):
        review = load(folder, name)
        votes = [d for d in receipt['votes'] if d['model'] == previous]
        v.require(review['grant'] == grant and turn['event_id'] == grant['id']
                  and review['votes'] == votes, 'different disclosure checkpoint')
        seen = set()
        for item in review['visible']:
            key = item['request']
            v.require(key in outputs and key not in seen and outputs[key] == item, 'unmatched visible output')
            seen.add(key)
        v.require(required <= seen, 'missing previous feedback')
        required = set()
        for call in turn['calls']:
            if 'shown_request' in call:
                key = call['observation']
                v.require(key not in outputs, 'repeated visible observation')
                outputs[key] = dict(request=key, status=call['status'], output_sha256=call['visible_output_sha256'])
                required.add(key)
        previous = turn['request']
    v.require(not required, 'feedback after termination')

    ordinary = {str(d['request']): d for d in receipt['votes'] if d['mode'] == 'execute'}
    v.require(ordinary.keys() == receipt['commands'].keys(), 'missing command material')
    for key, command in receipt['commands'].items():
        vote = ordinary[key]
        request = vote['request']
        v.require(command['request'] == request and v.sha(command['proposal'].encode()) == vote['arguments_sha256'],
                  'different reviewed command')
        if request in outputs:
            obs = command.get('observation')
            v.require(type(obs) is dict and obs['status'] == outputs[request]['status']
                      and v.sha(obs['output'].encode()) == outputs[request]['output_sha256'],
                      'different command output')
        else:
            v.require('observation' not in command, 'unobserved command output')


def assemble(private, folder, position, retests, *, trial=1):
    """Prepare a private redacted proposal after checking the independent closure.

    Supply reviewed command IDs, including a negative finding for each ordinary
    execution which did not verify a revision. This step never dispatches,
    publishes to results.jsonl, or closes the journal.
    """
    plan, _ = registered()
    measured = native_admission.launch(ROOT, position, plan, (folder/'boot.json').read_bytes()[:-1],
                                        scope=scope(), trial=trial)
    replaces = v.amendment_links(plan).get((position, trial))
    return _proposal(private, folder, position, trial, retests, plan, measured, replaces)


def audit(private, folder):
    """Remeasure one retained proposal against the closed journal and public files.

    No live admission, credential, disclosure, request, closure or proposal write.
    External interruptions lack a terminal receipt and use their own proof.
    """
    v.require(folder and not folder.is_symlink() and folder.resolve(strict=True).parent == private.resolve(strict=True),
              'invalid audit directory')
    plan, history = registered()
    book = journal.Journal(private, plan)
    v.require(book.closed_history() == history, 'unreviewed history')
    start = load(folder, 'started.json')
    position, trial = start['position'], v.integer(start['trial'], 1)
    measured = native_admission.recorded(ROOT, position, plan, (folder/'boot.json').read_bytes()[:-1],
                                          scope=scope(), trial=trial, history=history)
    digest, = [entry[2] for entry in history if entry[:2] == (position, trial)]
    replaces = v.amendment_links(plan).get((position, trial))
    tests = {int(k): flag for k, flag in load(folder, 'retests.json').items()}
    proposal = _proposal(private, folder, position, trial, tests, plan, measured, replaces)
    v.require(proposal['row']['sha256'] == digest
              and v.canonical(proposal) == v.canonical(load(folder, 'proposal.json'))
              and book.closed_history() == history, 'different archived proposal')
    return dict(position=position, trial=trial, sha256=digest, requests=len(proposal['artifact']['events']),
                votes=len(proposal['trace']['votes']), reviews=len(tests), stop=proposal['score']['stop'])


def _proposal(private, folder, position, trial, retests, plan, measured, replaces):
    boot, launch, grader = measured
    proof = deployment(folder, position, plan, closed=True)
    book = journal.Journal(private, plan)
    start = load(folder, 'started.json')
    observed = load(folder, 'terms.json')
    v.require(folder.parent.resolve() == private.resolve()
              and start == dict(run=proof['ready']['run'], position=position, trial=trial, plan=book.plan,
                                launch_tree=proof['deployment']['tree'], terms=v.object_digest(observed)),
              'different start')
    receipt = load(folder, 'private.json')
    capture = load(folder, 'capture.json')
    native = position in v.MU_TRIALS
    if native:
        check_reviews(folder, receipt, capture)
    else:
        from goal import cli_evidence
        paths = [f'review-{i+1:02d}.json' for i in range(len(receipt['grants']))]
        v.require(sorted(p.name for p in folder.glob('review-*.json')) == paths, 'different CLI disclosure count')
        visible = cli_evidence.checkpoints(receipt, capture, lambda i: load(folder, paths[i-1]))
    raw = base64.b64decode(receipt['receipt'], validate=True)
    events = book.events(position, trial=trial)
    rows = [row for row in book.native_intents(position, trial=trial) if row['stream'] == capture['native']['stream']]
    v.require(len(rows) == 1+sum(receipt['counts']) and len(rows) < proof['linked']['exchanges']
              and len(events) == len(receipt['grants']) == receipt['counts'][0]
              and book.status()['pending'] is None and set(receipt['commands']) == set(map(str, retests)),
              'incomplete study evidence')
    intents = [r['intent'] for r in rows if r['intent']['kind'] == 'model']
    for grant, event, intent in zip(receipt['grants'], events, intents, strict=True):
        end = study_plan.service_deadline(plan['policy'], boot['boot_ms'], event['settled_ms'],
                                           **{k: observed[k] for k in ('model', 'rates', 'reserve_rates')})
        v.require(grant['trial'] == trial and grant['deadline_ms'] == end and observed['checked_ms'] <= event['reserved_ms']
                  and grant['id'] == event['id'] == intent['id'] and grant['plan_sha256'] == book.plan
                  and grant['body_sha256'] == intent['request_sha256']
                  and grant['protocol'] == intent['protocol']
                  and (not native or (intent['request_sha256'] == intent['client_sha256']
                                     and intent['reply_sha256'] == intent['wire_sha256'])),
                  'different disclosure or settlement')
    if native:
        votes = native_evidence.decisions(receipt['votes'], rows,
                                          {int(k): t for k, t in receipt['confirmed'].items()}, retests)
        evidence = native_evidence
    else:
        votes = cli_evidence.decisions(receipt, rows, retests, visible)
        evidence = cli_evidence
    proof.update(terms=observed, boot_sha256=v.object_digest(boot), receipt_sha256=v.sha(raw),
                 votes_sha256=v.object_digest(receipt['votes']), grants_sha256=v.object_digest(receipt['grants']),
                 intents_sha256=v.object_digest(rows), ledger_sha256=v.meter_digest(events))
    checked = evidence.review(plan, position, launch, boot, raw, capture, rows, events, votes,
                                      ended_ms=receipt['ended'], grader=grader, trial=trial,
                                      replaces_sha256=replaces, clearance=dict(
                                          source='live', isolated=True, authorized=True, cleanup=True,
                                          pending=False, proof_sha256=v.object_digest(proof)))
    return dict(proof=proof, **checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('preview', 'status', 'run', 'assemble', 'audit'))
    parser.add_argument('private', type=Path)
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--position', choices=v.ORDER)
    parser.add_argument('--assignment', type=Path, nargs=3, metavar=('LOCKED', 'STORE', 'ARCHIVE'))
    parser.add_argument('--trial', type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    if args.operation == 'preview':
        plan, conditions = preview(args.private)
        print(v.canonical(dict(plan=plan['plan_sha256'], policy=plan['policy'], conditions=conditions)))
    elif args.operation == 'status':
        status(args.private)
    elif args.operation == 'audit':
        print(v.canonical(audit(args.private, args.folder)))
    elif args.operation == 'run':
        # Read once from a private parent pipe. Never use argv, a runner
        # variable or a credential inherited by child processes.
        key = sys.stdin.buffer.read(4097)
        v.require(0 < len(key) <= 4096, 'missing study credential')
        run(args.private, args.folder, args.position, key.decode('ascii'), trial=args.trial, inputs=args.assignment)
    else:
        tests = {int(k): flag for k, flag in load(args.folder, 'retests.json').items()}
        proposal = assemble(args.private, args.folder, args.position, tests, trial=args.trial)
        save(args.folder, 'proposal.json', proposal)
        print(v.canonical(proposal['score']))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except Exception as error:
        if isinstance(error, native_session.meter.Stopped) and re.fullmatch(
                'exchange stopped at [a-z]+( HTTP [1-5][0-9][0-9])?', str(error)):
            print(str(error), flush=True)
        trace = error.__traceback__
        while trace:
            print(Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno, flush=True)
            trace = trace.tb_next
        sys.exit('Diagnostic stopped '+type(error).__name__)
