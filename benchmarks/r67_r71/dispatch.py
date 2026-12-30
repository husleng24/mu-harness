"""One desktop dispatch. No loops over positions, retries, implicit grading or settlement."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from verify_goal import fingerprint, integer, parse, require, sha
from . import admission, cases, cases_screen, hosted, ledger, link, local_receipt, service, verify, verify_plan


def _path(attempts, position, trial):
    st = attempts.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o077,
            'expected a private attempt directory')
    require(position in cases.order() and integer(trial, 1) <= 2, 'unregistered position')
    return attempts/(position.replace('/', '-')+'-'+str(trial))


def _write(path, data, *, append=False):
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_APPEND if append else os.O_EXCL)
    with os.fdopen(os.open(path, flags, 0o600), 'ab' if append else 'wb') as f:
        require(f.write(data) == len(data), 'partial private record')
        f.flush()
        os.fsync(f.fileno())


def _current(book, review, revoked):
    require(revoked() is False and ledger._binding(verify._audit(book.root)) == ledger._binding(review),
            'dispatch authorization changed')


def run(book, position, trial, *, public, publish, vault, private_root, attempts,
        manifest, executor, key, observed, revoked, deployment=None):
    """Run an already reviewed position. Save the private originals before releasing any next step.

    The API credential must be removed from the process environment before invoking a job.
    A local plan requires the measured deployment and no publisher. A hosted plan
    requires the publisher bound to this version. A failure leaves the attempt folder
    intact. Never use this function to finish partial receipts.
    """
    out = _path(Path(attempts), position, trial)
    require('MU_DEEPSEEK_API_KEY' not in os.environ and revoked() is False, 'unavailable dispatch')
    book.audit()
    review = verify._audit(book.root)
    review.allow_dispatch(position, trial)
    local = local_receipt.select(review.m['policy'], deployment)
    require((local is None and public is not None and callable(publish)) or
            (local is not None and public is None and publish is None), 'ambiguous deployment')
    slot, arm = position.split('/')
    installed = product = None
    if local is not None:
        from . import local_platform, local_products
        expected_grader = verify_plan.local_scope(book.root, review.m['policy'])['grader']
        version = review.versions[arm]
        measured = local_platform.client_manifest(deployment, version)
        require(version['executor_sha256'] == executor and manifest in (None, measured), 'unregistered client')
        manifest = measured
        product = version
        if version['entry'] == 'mu run':
            installed = local_products.load(deployment, version)
    cal = review.checks['cal-'+slot]
    fingerprint(cal['bundle_sha256'])
    release, payload = cases_screen.client_input(book.root, vault, private_root, position, trial)
    require(all(release[k] == cal[k] for k in ('case_sha256', 'input_sha256', 'deps_sha256')),
            'uncalibrated task')
    job = admission.client_body(release, payload, review.m['policy'])
    del payload
    require(len(job) <= link.BUNDLE, 'client package too large')

    journal = sha256()

    def record(kind, data):
        line = cases._encode([kind, data])+b'\n'
        _write(out/'events.jsonl', line, append=True)
        journal.update(line)

    decisions = admission.Decisions(review, position, trial, job, manifest=manifest,
                                    executor=executor, record=record)
    start = ledger._now()
    session = service.DeepSeek(book, position, trial=trial, key=key, observed=observed,
                               started_ms=start, approve_body=decisions.approve_body, revoked=revoked,
                               protocol='responses' if arm == 'Codex' else 'chat',
                               task=decisions.job['task'].encode())

    def admit(raw):
        session._current()
        return decisions.admit(raw)

    def approve(item, digest):
        session._current()
        if decisions.entry == 'mu run':
            return session.authorize(item, digest, decisions.authorize)
        return decisions.authorize(item, digest)

    def export(diff):
        session._current()
        return decisions.export(diff)

    grading = {}

    def grader(raw):
        require(type(raw) is bytes and 0 < len(raw) <= link.RECEIPT, 'invalid client receipt')
        _write(out/'client.json', raw)
        decisions.confirm(raw)
        _current(book, review, revoked)
        _, control = cases_screen.trial_grader_input(book.root, vault, private_root, position, trial)
        require(0 < len(control) <= link.BUNDLE and sha(control) == cal['bundle_sha256'], 'grading bundle changed')
        grading.update(client_sha256=sha(raw), bundle_sha256=sha(control))
        _write(out/'grading.json', cases._encode(grading))
        _current(book, review, revoked)
        return control

    # A read-only account failure cannot have started a runner or used an
    # attempt. Claim the directory exclusively before the first publication.
    if os.path.lexists(out):
        raise FileExistsError('attempt already started')
    session.account()
    out.mkdir(mode=0o700)
    _write(out/'job.json', job)
    intent = dict(position=position, trial=trial, plan_sha256=book.plan,
                  job_sha256=sha(job), executor_sha256=executor, started_ms=start)
    _write(out/'intent.json', cases._encode(intent))

    if local is not None:
        from . import trial_runner
        runner = local_receipt.launch(intent, local)
        _write(out/'runner.json', cases._encode(runner))
        session._current()
        native = None if decisions.entry == 'mu run' else decisions.entry
        with local_receipt.Console(admit, session.exchange, approve, export) as console:
            result = trial_runner.trial(deployment.client, job, console, native=native,
                                        local=deployment.local, installed=installed, product=product)
        # Only the return from the first guest proves its poweroff and image
        # cleanup. The client never receives the second guest's materials.
        client_end = ledger._now()
        control = grader(cases._encode(result))
        grade = cases._encode(trial_runner.grade(deployment.client, control, result, local=deployment.local,
                                                expected_manifest=expected_grader))
        require(0 < len(grade) <= link.RECEIPT, 'invalid grader receipt')
        received = dict(ended_ms=ledger._now(), grade_sha256=sha(grade), identity=session.identity)
        received['desktop'] = local_receipt.proof(runner, client_end, grading, received, journal.hexdigest())
        _write(out/'grade.json', grade)
        _write(out/'received.json', cases._encode(received))
        confirm(book, attempts, out.name, deployment=deployment)
        return out.name

    def approved(pin, count):
        session._current()
        return publish(pin, count)

    with hosted.connect(public, 1, approved) as (folder, run_id, commit):
        _write(out/'runner.json', cases._encode(dict(run=run_id, commit=commit)))
        session._current()
        grade, proof = link.desktop(folder, run_id, 'trial', job, admit=admit,
                                   exchange=session.exchange, authorize=approve, export=export, grader=grader)
        _write(out/'grade.json', grade)
        received = dict(ended_ms=ledger._now(), grade_sha256=sha(grade), desktop=proof,
                        identity=session.identity)
        _write(out/'received.json', cases._encode(received))
    confirm(book, attempts, out.name)
    return out.name


def confirm(book, attempts, trial, *, deployment=None):
    """Reconcile an existing receipt only. Never execute a guest or replay a decision."""
    require(type(trial) is str and trial.count('-') == 2, 'invalid attempt name')
    slot, arm, index = trial.split('-')
    pos = slot+'/'+arm
    out = _path(Path(attempts), pos, int(index))
    st = out.lstat()
    require(out.name == trial and stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid()
            and not st.st_mode & 0o077 and not (out/'closure.json').exists(), 'unexpected trial directory')
    review = verify._audit(book.root)
    local = local_receipt.select(review.m['policy'], deployment)
    intent, runner, grading, receipt = [
        cases._read(out/(name+'.json'), cases.SEAL_LIMIT)
        for name in ('intent', 'runner', 'grading', 'received')]
    closure = dict(**intent, **receipt, **grading)
    require(closure['position'] == pos and closure['trial'] == int(index)
            and closure['plan_sha256'] == book.plan == review.m['plan_sha256']
            and runner.get('local') == local and runner['run'] == receipt['desktop']['run'],
            'unmatched attempt')
    for name, bound in [('job', link.BUNDLE), ('client', link.RECEIPT), ('grade', link.RECEIPT)]:
        raw = cases._read_bytes(out/(name+'.json'), bound)
        require(sha(raw) == closure[name+'_sha256'], 'changed receipt')
        if name == 'grade':
            require(parse(raw)['bundle_sha256'] == closure['bundle_sha256'], 'different grader')
    state = book.status()
    require(state['open'] == (pos, int(index)) and not state['reserved'] and state['pending'] is None,
            'unsettled requests')
    events = book.events(pos, int(index))
    require(events and events[-1]['reply_sha256'] == receipt['identity']['reply_sha256'],
            'unverified identity')
    raw = cases._read_bytes(out/'events.jsonl', (70*8+2)*link.BLOCK)
    require(raw.endswith(b'\n'), 'truncated journal')
    decisions = [json.loads(line, object_pairs_hook=cases._unique) for line in raw.splitlines()]
    require(len(decisions) <= 70*9+2 and len(events) == sum(k == 'model' for k, _ in decisions),
            'unconfirmed decisions')
    if local is None:
        fingerprint(runner['commit'], 40)
        hosted.confirm(runner['run'], runner['commit'], receipt['desktop'])
        runner = receipt['desktop']
    closed = dict(**closure, records=decisions, runner=runner, cleaned=True, pending=[])
    if local is not None:
        local_receipt.check(out, closed, journal_sha256=sha(raw))
    _write(out/'closure.json', cases._encode(closed))
