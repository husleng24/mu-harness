"""Reconcile one saved, closed trial on the trusted desktop. No execution or service calls."""
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile

from verify_goal import canonical, fingerprint, integer, parse, sha
from . import (admission, cases, cases_assets, grading_guest, ledger, link, local_receipt, native_record,
               record, trace_review, trial_record, verify, verify_plan)


_CLOSURE = {'position', 'trial', 'started_ms', 'ended_ms', 'plan_sha256', 'job_sha256',
            'client_sha256', 'grade_sha256', 'bundle_sha256', 'executor_sha256', 'identity',
            'records', 'desktop', 'runner', 'cleaned', 'pending'}
_FAILURES = (ValueError, KeyError, AttributeError, TypeError, IndexError, RecursionError,
             OverflowError, OSError, sqlite3.Error)


def _check(ok):
    if not ok:
        raise ValueError('unconfirmed trial')


def _load(vault, trial):
    _check(type(trial) is str and re.fullmatch(r'[DVT][0-9]{2}-(B|C|F|Pi|Codex)-[12]', trial))
    folder = Path(vault)/trial
    for path in (folder.parent, folder):
        st = path.lstat()
        _check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o077)
    # A vote is bounded by link.BLOCK, with at most eight votes per exchange.
    saved = {}
    for name, limit in (('closure', (70*8+2)*link.BLOCK), ('job', link.BUNDLE),
                        ('client', link.RECEIPT), ('grade', grading_guest.REPORT_LIMIT+128)):
        raw = cases._read_bytes(folder/(name+'.json'), limit)
        if name != 'closure':
            _check(sha(raw) == saved['closure'][name+'_sha256'])
        obj = parse(raw)
        _check(cases._encode(obj) == raw)
        saved[name] = obj
    c = saved['closure']
    _check(set(c) == _CLOSURE and c['cleaned'] is True and c['pending'] == []
           and c['position'] in cases.order()
           and c['position'].replace('/', '-')+'-'+str(integer(c['trial'], 1)) == trial)
    if 'local' in c['runner']:
        local_receipt.check(folder, c)
        return saved
    proof = c['desktop']
    _check(set(proof) == {'run', 'tls', 'exchanges', 'client_sha256', 'server_sha256', 'transcript_sha256'}
           and canonical(proof) == canonical(c['runner']) and proof['tls'] == 'TLSv1.3'
           and re.fullmatch('[1-9][0-9]{0,19}', proof['run']) and integer(proof['exchanges'], 1)
           and proof['client_sha256'] != proof['server_sha256'])
    for k in ('client_sha256', 'server_sha256', 'transcript_sha256'):
        fingerprint(proof[k])
    return saved


def observations(vault, trial):
    """Return only reviewable private observations from a closed receipt. Never log this result."""
    try:
        saved = _load(vault, trial)
        api = native_record if saved['closure']['position'].endswith(('/Pi', '/Codex')) else trace_review
        return api.observations(saved['client'])
    except _FAILURES:
        raise ValueError('invalid or incomplete private receipts') from None


def _actions(result, records, events, native):
    """Compare the existing desktop journal to the guest. Never cast a new vote."""
    raw, launch, delivery = result['trace'], result['launch'], result['delivery']
    _check(type(records) is list and canonical(records[0]) == canonical(['launch', launch]))
    actions = []
    previous = 0
    model = 0
    exported = False
    for kind, data in records[1:]:
        _check(not exported)
        if kind == 'model':
            _check(canonical(data) == canonical(dict(seq=model+1, body_sha256=events[model]['body_sha256'])))
            model += 1
        elif kind == 'action':
            _check(model and set(data) == {'item', 'revision_sha256', 'allowed'})
            item = data['item']
            link._vote(dict(item=item, digest=data['revision_sha256']), previous)
            turn = raw['models'][model-1]['request'] if native else raw['turns'][model-1]['model']
            _check(item['model'] == turn and type(data['allowed']) is bool)
            previous = item['request']
            actions.append(data)
        else:
            _check(kind == 'export' and model and delivery['patch_sha256'] is not None
                   and canonical(data) == canonical(dict(diff_sha256=delivery['patch_sha256'],
                                                        allowed=delivery['patch'] is not None)))
            exported = True
    _check(model == len(events) and exported == (delivery['patch_sha256'] is not None))
    expected = admission.check_votes(result, actions, launch['config']['entry'])
    if delivery['patch'] is not None:
        paths = admission._diff_paths(grading_guest._bytes(delivery['patch']))
        _check(paths and set(paths) <= set().union(*expected.values()))


def _project(audit, saved, events, relevance, terminal, interventions):
    c, job, result, judged = (saved[k] for k in ('closure', 'job', 'client', 'grade'))
    position, trial = c['position'], c['trial']
    audit.allow_dispatch(position, trial)
    slot, arm = position.split('/')
    cal = audit.checks['cal-'+slot]
    native = arm in ('Pi', 'Codex')
    launch = result['launch']
    _check(set(job) == {'case_sha256', 'input_sha256', 'deps_sha256', 'task', 'payload', 'max_tokens', 'requests'}
           and all(job[k] == cal[k] == launch[k] for k in ('case_sha256', 'input_sha256', 'deps_sha256'))
           and c['plan_sha256'] == audit.m['plan_sha256']
           and c['runner'].get('local') == audit.m['policy'].get('local')
           and cal['bundle_sha256'] == c['bundle_sha256'] == judged['bundle_sha256']
           and type(job['task']) is str and 0 < len(job['task'].encode()) <= 16384 and '\0' not in job['task']
           and all(integer(job[k], 1) == launch['config'][k] for k in ('max_tokens', 'requests')))
    _actions(result, c['records'], events, native)
    # Recompute content addresses from the authorized client package in memory.
    # Only the independent guest rebuilds the patch or runs project code.
    initial, _ = cases_assets.unpack_client(grading_guest._bytes(job['payload']), job['input_sha256'], job['deps_sha256'])
    final = initial
    for final in grading_guest._revisions(initial, result['changes']):
        pass
    _check(cases_assets.digest(final) == judged['final_sha256']
           and sum(final.get(k) != initial.get(k) for k in final.keys() | initial.keys()) == judged['changed_files'])
    proof = dict(confirmed=True, closure_sha256=cases._digest(c), launch_sha256=cases._digest(launch),
                 prompt_sha256=sha(job['task'].encode()), product_sha256=launch['product_sha256'],
                 terminal=terminal, interventions=interventions,
                 **{k: c[k] for k in ('started_ms', 'ended_ms', 'bundle_sha256', 'executor_sha256', 'identity')})
    api = native_record if native else trial_record
    return api.build(audit, position, trial, events=events, result=result, judged=judged,
                     relevance=relevance, proof=proof)


def _prior(root, current, trial):
    """Recover only a last-row interruption between public index and private closure."""
    if not current.prefix or current.prefix[-1]['id'] != trial:
        return current, None
    line = canonical(current.prefix[-1]).encode()+b'\n'
    _check(current.records.endswith(line))
    # Verify both indexes using the ordinary replay. A stale summary may be
    # replaced only when it exactly describes the immediately preceding prefix.
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)/'stage'
        shutil.copytree(root, stage, symlinks=True, ignore=shutil.ignore_patterns('summary.json'))
        latest = verify.verify(stage)['summary']
        record._replace(stage/'results.jsonl', current.records[:-len(line)])
        before = verify._audit(stage)
        old = before.report()['summary']
        _check(before.manifest_hash == current.manifest_hash and before.prefix == current.prefix[:-1])
        return before, (old, latest)


def _publish(root, before, current, summaries, pin, files):
    missing = {}
    for name, raw in files.items():
        dest = root/'evidence'/name
        try:
            _check(verify_plan.read(dest) == raw)
        except FileNotFoundError:
            missing[name] = raw
    if summaries is not None:
        _check(not missing and pin == current.prefix[-1])
        with record._locked(root):
            _check(current.records == verify_plan.read(root/'results.jsonl')
                   and current.manifest_hash == sha(verify_plan.read(root/'manifest.json')))
            old, latest = summaries
            path = root/'summary.json'
            summary = parse(verify_plan.read(path)) if path.exists() else None
            if canonical(summary) != canonical(latest):
                _check(summary is None or canonical(summary) == canonical(old))
                record._replace(path, record._json(latest))
            verify.verify(root)
    elif len(missing) == len(files):
        record.append(root, pin, files)
    else:
        _check(before.records.endswith(b'\n'))
        record._publish(root, before, 'results.jsonl', before.records+canonical(pin).encode()+b'\n', missing)


def close(root, vault, trial, *, relevance, terminal, interventions, book=None):
    """Publish and reconcile one saved attempt, or verify an identical latest closure.

    trial is a public id such as D01-B-1. Caller confirms that dispatch has stopped,
    provides independently reviewed labels, terminal reason and intervention count.
    An absent receipt, inconsistent history or unsettled request stops reconciliation.
    After interruption repeat only this call with the same inputs. Never retry dispatch.
    """
    step = 'private receipts'
    try:
        root = Path(root)
        _check(not Path(vault).resolve().is_relative_to(root.resolve()))
        saved = _load(vault, trial)
        c = saved['closure']
        step = 'registration'
        book = ledger.Ledger(root) if book is None else book
        _check(book.root.resolve() == root.resolve() and book.plan == c['plan_sha256'])
        current = verify._audit(root)
        before, summaries = _prior(root, current, trial)
        book._check_plan(before)
        step = 'ledger preflight'
        with book._transaction() as db:
            state = book._storage._balance(db)
            _check(state['pending'] is None and state['reserved'] == 0)
            active = db.execute('SELECT position,trial,started_ms,binding FROM attempts WHERE artifact IS NULL').fetchall()
            expected = (c['position'], c['trial'], c['started_ms'], ledger._opening(before, before.prefix))
            _check(active == [expected] or (not active and summaries is not None))
            _check(book._reviewed(db) == (before.history if active else current.history))
            events = book._events(db, c['position'], c['trial'])
            total = db.execute('SELECT COUNT(*) FROM requests').fetchone()[0]
            _check(total == len(before.book['requests'])+len(events)
                   and state['charged'] == before.book['units']+sum(e['charged'] for e in events))
            step = 'trial review'
            pin, files = _project(before, saved, events, relevance, terminal, interventions)
            step = 'public evidence'
            _publish(root, before, current, summaries, pin, files)
        step = 'ledger closure'
        if active:
            book.close_reviewed()
        state = book.audit()
        attempt = verify.verify(root)['summary']['attempts'][-1]
        _check((attempt['position'], attempt['trial']) == (c['position'], c['trial']))
        return dict(pin=pin, attempt=attempt, ledger=state)
    except _FAILURES:
        raise ValueError('trial not reconciled at '+step) from None
