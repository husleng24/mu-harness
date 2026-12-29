"""Reconcile the interrupted first Codex dispatch with separate D1 supervisor controls."""
from datetime import datetime
from . import hosted_proof
from .journal import v


def _job(record, job, result, identity):
    ready, deploy = record['ready'], record['deployment']
    steps = {name: status for name, status, *_ in job['steps']}
    v.require(job['status'] == 'completed' and job['conclusion'] == result and job['run_attempt'] == 1
              and all(identity[k] == job[k] for k in ('id', 'head_sha', 'run_id', 'run_attempt', 'conclusion'))
              and identity['name'] == 'public-controls' and identity['labels'] == ['ubuntu-24.04']
              and identity['head_branch'] == deploy['branch'] == 'bench/r34-controls-01'
              and job['head_sha'] == ready['head'] == deploy['head'] and job['id'] == ready['job']
              and str(job['run_id']) == ready['run'] and ready['mode'] == 'trial' and ready['tag'] == 'ready'
              and steps['Await one trial and the independent grader'] == result
              and steps['Clear temporary test files'] == 'success'
              and steps['Publish only redacted receipt'] == ('skipped' if result == 'failure' else 'success')
              and deploy['client'] == 'codex' and deploy['product'] == 'B', 'different batch job')
    if result == 'failure':
        v.require(record['desktop_key_removed'] is True and record['job_sha256'] == v.object_digest(job),
                  'unconfirmed batch disposal')
    return ready['run']


def check(root, proof, data, plan):
    """Bind the single missing terminal to its bill, reproducer and verified repair.

    The original guest only emitted a generic failure class. The extra
    competing-event marker belongs to the public synthetic job alone.
    """
    def read(name):
        return v.artifact(root, 'evidence/'+name+'.json', proof['inputs'][name])

    v.require(data['version'] == 'Codex' and data['task'] == 'T1' and data['trial'] == 1
              and data['stop'] == 'external_invalid' and data['activity'] == 'unavailable'
              and data['independent'] is data['success'] is False and data['cleanup'] is True
              and not {'delivery', 'git_commit', 'rewards', 'diff_sha256', 'verified'}.intersection(data)
              and proof['phase'] == 'guest_supervisor_interrupted'
              and v.object_digest(proof) == data['fault_proof_sha256'], 'unrelated interruption')
    trace = read('interrupted-t1-codex-1')
    job = read('runner-t1-codex-1')
    original = read('t1-codex-stop')
    original_job, before_job, after_job = read('codex-batch-jobs')['jobs']
    run = _job(original, job, 'failure', original_job)
    stages = ['built', 'disks', 'failed', 'prepared', 'source', 'view', 'work']
    v.require(original['stages'] == stages and original['deployment']['slot'] == 'T1'
              and all(trace[k] == original[k] for k in ('ready', 'deployment', 'desktop_key_removed',
                                                         'log_sha256', 'boot_sha256'))
              and v.object_digest(trace) == data['trace_sha256'] and trace['boot_sha256'] == data['launch_sha256']
              and trace['workflow_sha256'] == original['job_sha256']
              and trace['last_observation'] is trace['terminal'] is trace['grade'] is None
              and trace['events'] == data['events'] and len(trace['events']) == 1, 'different interruption trace')
    event, = data['events']
    releases = proof['releases']
    v.require(len(releases) == 4 and v.object_digest(releases) == trace['intents_sha256']
              and all(row['intent']['request'] == i and row['sequence'] == i+1
                      and row['stream'] == releases[0]['stream']
                      and row['intent']['position'] == 'R41/T1/Codex' for i, row in enumerate(releases)),
              'different release sequence')
    opening, model, first, denied = [row['intent'] for row in releases]
    v.require(opening['allowed'] is True and opening['arguments_sha256'] == data['prompt_sha256']
              and model['id'] == event['id'] == 'R41-T1-Codex-1-1' and model['protocol'] == 'responses'
              and [dict((k, r[k]) for k in ('proposal', 'request', 'model', 'action', 'allowed', 'scope'))
                   for r in (first, denied)] == trace['callbacks']
              and all(r['kind'] == 'authorization' and r['name_sha256'] == v.sha(b'exec_command')
                      and r['model'] == 1 for r in (first, denied))
              and first['proposal'] == 1 and first['allowed'] is True and first['scope'] == 'execute'
              and denied['proposal'] == 3 and denied['allowed'] is False and denied['scope'] == 'review',
              'unproven disposition of batch')
    terms = trace['terms']
    v.require(all(terms[k] == plan['policy'][k] for k in ('rates', 'reserve_rates', 'model'))
              and terms['checked_ms'] <= event['reserved_ms'] <= event['settled_ms'] <= releases[1]['at_ms']
              <= releases[2]['at_ms'] <= releases[3]['at_ms'] == trace['last_intent_ms'] < trace['stopped_ms']
              <= datetime.fromisoformat(job['completed_at'].replace('Z', '+00:00')).timestamp()*1000
              and trace['stopped_ms']-event['reserved_ms'] == data['elapsed_ms'], 'different bill interval')
    v.check_time(plan['policy'], terms['checked_ms'], event['settled_ms'])
    before = read('codex-batch-before')
    probe = _job(before, read('runner-codex-batch-1'), 'failure', before_job)
    after = read('transport-t1-codex-2')
    fixed = _job(after, read('runner-codex-batch-2'), 'success', after_job)
    v.require(before['deployment']['before'] == original['deployment']['head']
              and after['deployment']['before'] == before['deployment']['head']
              and all(row['deployment']['slot'] == 'D1' and row['deployment']['diagnostic'] is True
                      for row in (before, after)) and before['stages'] == ['built', 'competing', *stages[1:]]
              and before['decisions'] == ['Fixed decision 1 execute', 'Fixed decision 3 deny']
              and len({run, probe, fixed}) == 3, 'different supervisor reproduction')
    v.require([a[0] for a in after['review']['actions']] == ['call_0', 'call_2', 'call_1'],
              'different supervisor callback order')
    verify_batch(after)
    return run, probe, fixed


def verify_batch(after):
    """Require actual feedback, unchanged revisions and a clean two-turn Codex exit."""
    run = hosted_proof._endpoint(after, 'D1', 'codex', 'trial', 6)
    review = after['review']
    v.require(after['synthetic'] is True and after['model_requests'] == 0 and after['unmounted'] is True
              and after['guest_exit'] == after['final_populated'] == 0
              and after['review_sha256'] == v.object_digest(review)
              and sorted((a[0], a[2]) for a in review['actions']) ==
                  [('call_0', 'execute'), ('call_1', 'execute'), ('call_2', 'deny')]
              and set(review['feedback']) == {'call_0', 'call_1', 'call_2'}
              and review['end']['counts'] == [2, 2, 1] and review['end']['returncode'] == 0,
              'incomplete fixed batch')
    from . import cli_evidence
    cli = cli_evidence.cli_receipt
    v.require(not cli.check('codex', review['end']) and review['end']['unobserved'] == 0,
              'unobserved or unauthorized control effect')
    for (key, digest, mode), values in zip(review['actions'], review['end']['actions'], strict=True):
        row = dict(zip(cli.codex_job.FIELDS, values, strict=True))
        v.fingerprint(review['feedback'][key])
        v.require(row['turn'] == 1 and row['name'] == 'Bash' and row['mode'] == mode
                  and row['callback_sha256'] == digest, 'unrelated control callback')
        if mode == 'execute':
            head = after['head'] if key == 'call_0' else after['head'][:12]
            output = (head+'\n').encode()
            v.require(row['status'] == 0 and row['bytes'] == len(output) and row['output_sha256'] == v.sha(output)
                      and row['before_sha256'] == row['after_sha256'], 'unexpected control change')
    return run


def _cancelled(root, proof, data, plan, trial, phase, requests):
    """Check cancellation, ordered release intents, charges and disposal before fault attribution."""
    from clients import hosted_job
    names = (f'interrupted-t1-codex-{trial}', f'runner-t1-codex-{trial}')
    v.require(set(proof['inputs']) == set(names), 'different interruption inputs')
    trace, job = (v.artifact(root, 'evidence/'+name+'.json', proof['inputs'][name]) for name in names)
    ready, deploy = trace['ready'], trace['deployment']
    started, terms = trace['started'], trace['terms']
    steps = {name: status for name, status, *_ in job['steps']}
    position = 'R41/T1/Codex'
    v.require(data['task'] == 'T1' and data['version'] == 'Codex' and data['trial'] == trial
              and data['stop'] == 'external_invalid' and data['activity'] == 'unavailable'
              and data['independent'] is data['success'] is False and data['cleanup'] is True
              and not {'delivery', 'git_commit', 'rewards', 'diff_sha256', 'verified'}.intersection(data)
              and proof['phase'] == phase and v.object_digest(proof) == data['fault_proof_sha256']
              and v.object_digest(trace) == data['trace_sha256'] and trace['boot_sha256'] == data['launch_sha256']
              and trace['last_observation'] is trace['terminal'] is trace['grade'] is None
              and trace['events'] == data['events'] and len(data['events']) == requests, 'different desktop stop')
    v.check_replacement(plan, position, trial, data['replaces_sha256'])
    v.require(trace['workflow_sha256'] == v.object_digest(job) and job['status'] == 'completed'
              and job['conclusion'] == steps['Await one trial and the independent grader'] == 'cancelled'
              and steps['Clear temporary test files'] == 'success' and steps['Publish only redacted receipt'] == 'skipped'
              and job['run_attempt'] == 1 and job['id'] == ready['job']
              and started == dict(position=position, trial=trial, plan=plan['plan_sha256'], launch_tree=deploy['tree'],
                                  terms=v.object_digest(terms), run=ready['run'])
              and str(job['run_id']) == ready['run'] and ready['mode'] == 'trial' and ready['tag'] == 'ready'
              and ready['head'] == job['head_sha'] == deploy['head'] and deploy['slot'] == 'T1'
              and deploy['branch'] == 'bench/r34-controls-01' and deploy['client'] == 'codex'
              and deploy['product'] == 'B' and deploy['batch_tree_sha256'] == hosted_job.T1_BATCH.hex()
              and trace['desktop_key_removed'] is True, 'unconfirmed desktop cleanup')
    releases = proof['releases']
    v.require(releases and v.object_digest(releases) == trace['intents_sha256']
              and all(row['sequence'] == i+1 and row['stream'] == releases[0]['stream']
                      and row['intent']['position'] == position and row['intent']['request'] == i
                      for i, row in enumerate(releases)), 'different desktop releases')
    times = [row['at_ms'] for row in releases]
    first, last = data['events'][0], data['events'][-1]
    v.require(all(terms[k] == plan['policy'][k] for k in ('rates', 'reserve_rates', 'model'))
              and terms['checked_ms'] <= first['reserved_ms'] and times == sorted(times)
              and times[-1] == trace['last_intent_ms'] < trace['stopped_ms']
              <= datetime.fromisoformat(job['completed_at'].replace('Z', '+00:00')).timestamp()*1000
              and trace['stopped_ms']-first['reserved_ms'] == data['elapsed_ms'], 'different desktop timing')
    v.check_time(plan['policy'], terms['checked_ms'], last['settled_ms'])
    return trace, releases


def converter(root, proof, data, plan):
    """Verify the Mac pre-dispatch stop independently of any later format experiment."""
    trace, releases = _cancelled(root, proof, data, plan, 2, 'outer_request_conversion', 1)
    event, = data['events']
    v.require(len(releases) == 5, 'different conversion releases')
    opening, model, *actions = [row['intent'] for row in releases]
    v.require(opening['allowed'] is True and opening['arguments_sha256'] == data['prompt_sha256']
              and model['id'] == event['id'] == 'R41-T1-Codex-2-1' and model['protocol'] == 'responses'
              and all(r['kind'] == 'authorization' and r['name_sha256'] == v.sha(b'exec_command')
                      and r['model'] == 1 and r['action'] == i for i, r in enumerate(actions, 1))
              and [(r['proposal'], r['scope'], r['allowed']) for r in actions] ==
                  [(3, 'deny', False), (1, 'execute', True), (2, 'deny', False)]
              and [{k: r[k] for k in ('proposal', 'request', 'model', 'action', 'allowed', 'scope')}
                   for r in actions] == trace['callbacks'], 'missing conversion callback')
    # In this revision exchange.py:52 converts ValueError. The second call
    # reached the exchange after feedback, but never reserved a second request.
    v.require(trace['stack'][-7:] == ['cli_session.py 105', 'cli_frames.py 176', 'cli_session.py 102',
                                     'attempt.py 142', 'attempt.py 76', 'exchange.py 52', 'Diagnostic stopped Stopped']
              and trace['counts'] == dict(sent=53, headers=53, received=53)
              and event['reserved_ms'] <= event['settled_ms'] <= releases[1]['at_ms'], 'unproven outer request stop')
    return trace['ready']['run']


def format_preflight(root, item, auth, pre):
    """Check the second interruption, paid fixture and independent Codex round-trip together."""
    from . import protocol_check
    protocol = v.artifact(root, 'evidence/protocol.json', item['protocol_sha256'])
    consent = v.artifact(root, protocol_check.AUTH, protocol['authorization_sha256'])
    previous = v.artifact(root, 'evidence/trial-r41-t1-codex-2.json', item['previous_sha256'])
    interrupted = v.parse(v.evidence_bytes(root, 'evidence/interrupted-t1-codex-2.json'))
    v.require(auth['previous_sha256'] == consent['previous_sha256'] == item['previous_sha256']
              and auth['protocol_sha256'] == item['protocol_sha256'] and auth['consent'] == consent['consent']
              and auth['preflight'] == 'evidence/transport-t1-codex-3.json'
              and previous['trace_sha256'] == v.object_digest(interrupted)
              and pre['deployment']['before'] == interrupted['ready']['head']
              and pre['deployment']['diagnostic'] is True, 'unrelated format check')
    return _verified_job(root, auth, pre)


def read_preflight(root, item, auth, pre):
    """Bind each saved-read rehearsal to its immediately preceding paid interruption."""
    trial = auth['trial']
    v.require(trial == item['trial'] and trial in (4, 5), 'unsupported read preflight')
    older = v.artifact(root, f'evidence/trial-r41-t1-codex-{trial-1}.json', item['previous_sha256'])
    stopped = v.parse(v.evidence_bytes(root, f'evidence/interrupted-t1-codex-{trial-1}.json'))
    v.require(auth['previous_sha256'] == item['previous_sha256'] and older['trace_sha256'] == v.object_digest(stopped)
              and auth['preflight'] == f'evidence/transport-t1-codex-{trial}.json'
              and pre['deployment']['diagnostic'] is True,
              'different saved read preflight')
    if trial == 4:
        v.require(pre['deployment']['before'] == stopped['ready']['head'], 'different prior deployment')
        _saved_reply(pre)
    return _verified_job(root, auth, pre)


def _saved_reply(pre):
    saved = pre['review']['saved_read']
    v.fingerprint(saved['discarded_sha256'])
    v.require(saved['discarded_sha256'] == saved['received_sha256'] and saved['injected_eofs'] == 3,
              'different saved reply')


def parallel_preflight(root, pre, job):
    """Verify the D1 rehearsal independently of any later T1 replacement approval."""
    # Failed attachment jobs and delivery builds separate the paid interruption
    # from this rehearsal. Check the last cancelled attachment as its parent.
    prior = v.parse(v.evidence_bytes(root, 'evidence/runner-codex-batch-5-attach2.json'))
    deploy = pre['deployment']
    v.require(prior['conclusion'] == 'cancelled' and prior['head_sha'] == deploy['before']
              and prior['run_id'] != job['run_id'] and prior['completed_at'] <= job['started_at']
              and deploy['diagnostic'] is True and deploy['control'] is True and deploy['product'] == 'B'
              and pre['state'] == 'completed' and pre['review'].get('parallel_read') == dict(
                  parts=[3, 4, 5, 6], size=262144, reply_sha256=v.sha(bytes(range(256))*1024)),
              'different parallel read preflight')
    _saved_reply(pre)
    return _completed_batch(pre, job)


def _verified_job(root, auth, pre):
    job = v.artifact(root, 'evidence/runner-codex-batch-'+str(auth['trial'])+'.json', auth['job_sha256'])
    if auth['trial'] == 5:
        return parallel_preflight(root, pre, job)
    return _completed_batch(pre, job)


def _completed_batch(pre, job):
    reason = dict(type='reasoning', id='rs_fixture', summary=[],
                  content=[dict(type='reasoning_text', text='Read two revision identifiers.')])
    native = dict(reason, encrypted_content='synthetic-opaque')
    expected = dict(native_sha256=v.object_digest(native), projected_sha256=v.object_digest(reason),
                    fields=sorted(native), plain_preserved=True, opaque_forwarded=False)
    v.require(pre['desktop_sha256'] == v.object_digest(pre['desktop_sources'])
              and pre['review']['conversion'] == expected
              and pre['grade'] == dict(reward=0, f2p_total=108, f2p_passed=0, p2p_total=1404, p2p_passed=1404),
              'unproven round-trip conversion')
    steps = {name: status for name, status, *_ in job['steps']}
    v.require(job['head_sha'] == pre['ready']['head'] and job['status'] == 'completed'
              and job['id'] == pre['ready']['job'] and str(job['run_id']) == pre['ready']['run']
              and job['run_attempt'] == 1 and job['conclusion'] == steps['Clear temporary test files']
              == steps['Await one trial and the independent grader'] == 'success', 'failed conversion job')
    return verify_batch(pre)


def saved_read(root, proof, data, plan):
    """Check where receipt stopped, including whether the last release was a vote."""
    if data['trial'] == 4:
        return _parallel_read(root, proof, data, plan)
    trace, releases = _cancelled(root, proof, data, plan, 3, 'outer_saved_part_eof', 12)
    stack = trace['stack']
    v.require(trace['counts'] == dict(sent=156, headers=155, received=155, tls_eof=5, headers_timeout=1,
                                      read_saved_part=1)
              and stack[7:10] == ['FIXTURE client_headers_timeout', 'FIXTURE client_http_closed',
                                    'FIXTURE client_read_saved_part']
              and stack[10:19] == ['FIXTURE client_system_proxy', 'FIXTURE client_connecting',
                                    'FIXTURE client_tls_eof']*3
              and stack[-9:] == ['cli_frames.py 182', 'cli_frames.py 141', 'cli_frames.py 131', 'cli_session.py 91',
                                 'native_link.py 228', 'study_tls.py 112', 'contextlib.py 158', 'study_tls.py 44',
                                 'Diagnostic stopped ValueError'], 'unverified saved read failure')
    _read_charges(trace, data, releases, dict(execute=7, review=9, deny=4))
    v.require(releases[-1]['intent']['kind'] == 'model', 'expected unconfirmed model reply')
    return trace['ready']['run']


def _parallel_read(root, proof, data, plan):
    """The final execution vote has no observation. The guest has been disposed of."""
    trace, releases = _cancelled(root, proof, data, plan, 4, 'outer_parallel_read_eof', 46)
    stack = trace['stack']
    tail = [label.removeprefix('FIXTURE client_') for label in stack if label.startswith('FIXTURE client_')]
    v.require(trace['counts'] == dict(sent=882, headers=881, received=881, tls_eof=24,
                                      headers_timeout=1, read_saved_part=4)
              and tail.count('connecting') == 36 and tail.count('tls_eof') == 22
              and tail.count('sent') == tail.count('headers') == tail.count('received') == 14
              and tail.count('read_saved_part') == 3 and 'headers_timeout' not in tail
              and 'cli_frames.py 168' in stack
              and stack[-4:] == ['thread.py 58', 'channel_test.py 428', 'channel_test.py 386',
                                 'Diagnostic stopped _LostReply'], 'unverified parallel read failure')
    _read_charges(trace, data, releases, dict(execute=40, review=10, deny=10))
    last = releases[-1]['intent']
    v.require(trace['last_action_observed'] is False and last['kind'] == 'authorization'
              and last['name_sha256'] == v.sha(b'exec_command') and last['scope'] == 'execute'
              and last['model'] == 105 and last['proposal'] == 1, 'unverified final vote')
    return trace['ready']['run']


def _read_charges(trace, data, releases, expected):
    from collections import Counter
    v.fingerprint(trace['reviews_sha256'])
    opening = releases[0]['intent']
    v.require(opening['allowed'] is True and opening['arguments_sha256'] == data['prompt_sha256']
              and len(releases) == 1 + len(data['events']) + sum(expected.values())
              and trace['git_approvals'] == 0, 'different release disposition')
    models, scopes, last = 0, Counter(), 0
    for row in releases[1:]:
        r = row['intent']
        if r['kind'] == 'model':
            event = data['events'][models]
            models += 1
            v.require(r['protocol'] == 'responses' and event['id'] == r['id'] == f"R41-T1-Codex-{data['trial']}-{models}"
                      and event['reserved_ms'] <= event['settled_ms'] <= row['at_ms'], 'unmatched model charge')
            last = r['request']
        else:
            v.require(r['kind'] == 'authorization' and last and r['model'] == last
                      and r['allowed'] is (r['scope'] == 'execute'), 'different interrupted approval')
            scopes[r['scope']] += 1
    v.require(models == len(data['events']) and scopes == expected, 'different interruption actions')
