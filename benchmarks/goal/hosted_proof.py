"""Recheck the redacted cross-links of an independently collected μ trial."""
import re
from .journal import v


def path(task, version, number):
    v.require(any(p.split('/')[1:] == [task, version] for p in v.ORDER), 'unexpected hosted task')
    return f'evidence/hosted-{task.lower()}-{version.lower()}-{v.integer(number, 1)}.json'


def _endpoint(proof, slot, client, mode, exchanges):
    ready, closed, deployment = (proof[k] for k in ('ready', 'linked', 'deployment'))
    for key in ('base', 'before', 'head', 'tree'):
        v.fingerprint(deployment[key], 40)
    for key in ('pin', 'workflow_sha256'):
        v.fingerprint(deployment[key])
    v.require(deployment['slot'] == slot and deployment['client'] == client
              and deployment['branch'] == 'bench/r34-controls-01' and deployment['head'] == ready['head']
              and deployment['head'] != deployment['before'], 'different hosted deployment')
    for tag, item in (('ready', ready), ('linked', closed)):
        for key in ('archive_sha256', 'payload_sha256', 'server_sha256', 'client_sha256'):
            v.fingerprint(item[key])
        v.integer(item['artifact'], 1)
        v.require(item['mode'] == mode and item['tag'] == tag and item['client_sha256'] != item['server_sha256'],
                  'different hosted mode or endpoint')
    v.integer(ready['job'], 1)
    v.fingerprint(closed['transcript_sha256'])
    v.require(all(ready[k] == closed[k] for k in ('run', 'job', 'head', 'server_sha256', 'client_sha256'))
              and re.fullmatch('[1-9][0-9]{10,13}', ready['run'])
              and closed['cleanup'] is True and closed['tls'] == 'TLSv1.3'
              and ready['artifact'] != closed['artifact'] and v.integer(closed['exchanges']) >= exchanges,
              'incomplete hosted closure')
    return ready['run']


def calibration(proof, slot, pair, *, selected=None):
    """Require calibration mode and the digest of this exact canonical private reply."""
    v.require(slot in v.TASKS[3:] and set(proof) == {'ready', 'linked', 'deployment', 'pair_sha256'}
              and proof['pair_sha256'] == v.object_digest(pair), 'unmatched calibration result')
    if slot.startswith('T'):
        v.require(selected in ('B', 'C') and proof['deployment'].get('product') == selected,
                  'different final calibration tree')
    return _endpoint(proof, slot, 'calibration', 'calibration', 1)


def check(proof, data, policy, *, selected=None):
    """Verify recorded facts, not possession of credentials or live ownership of a job."""
    v.require(v.object_digest(proof) == data['proof_sha256'], 'different hosted proof')
    terms = proof['terms']
    version = data['version']
    client = version.lower() if version in ('Pi', 'Codex') else v.MU_SLOT[version]
    run = _endpoint(proof, data['task'], client, 'trial', len(data['events'])+4)
    if data['task'][0] in 'VT':
        product = selected if version in ('F', 'Pi', 'Codex') else version
        v.require(product in ('B', 'C') and proof['deployment'].get('product') == product,
                  'different measured product')
    if version == 'Codex':
        from clients import hosted_job
        tree = hosted_job.T1_BATCH if data['task'] == 'T1' else hosted_job.BATCH
        trials = range(2, v.ADDITIONAL['R41/T1/Codex']+1) if data['task'] == 'T1' else (1,)
        v.require(v.integer(data['trial'], 1) in trials
                  and proof['deployment'].get('batch_tree_sha256') == tree.hex(),
                  'different Codex supervisor or grader')
    else:
        v.require('batch_tree_sha256' not in proof['deployment'], 'unexpected Codex supervisor')
    for key in ('intents_sha256', 'votes_sha256', 'grants_sha256'):
        v.fingerprint(proof[key])
    v.require(proof['boot_sha256'] == data['launch_sha256'] and proof['receipt_sha256'] == data['receipt_sha256']
              and proof['ledger_sha256'] == data['ledger_sha256'] and terms['checked_ms'] <= data['events'][0]['reserved_ms']
              and all(v.canonical(terms[k]) == v.canonical(policy[k]) for k in ('rates', 'reserve_rates', 'model')),
              'unmatched hosted review or service')
    v.check_time(policy, terms['checked_ms'], data['events'][-1]['settled_ms'])
    return run


def check_window_probe(root, trace, data, head):
    """Require a separate, uncharged challenge of the original condition on the same binary."""
    probe = v.artifact(root, 'evidence/transport-d1-c-2.json', trace['preflight_sha256'])
    control = v.artifact(root, 'evidence/feedback-window.json', trace['control_sha256'])
    run = _endpoint(probe, 'D1', 'mu-b', 'trial', 28)
    for key in ('review_sha256', 'desktop_sha256', 'result_sha256'):
        v.fingerprint(probe[key])
    v.require(probe['deployment']['before'] == head and probe['binary_sha256'] == data['binary_sha256']
              and probe['synthetic'] is True and v.integer(probe['model_requests']) == 0
              and probe['windows'] == trace['public_pages']['reviewed_windows']+[[15, 40]]
              and probe['counts'] == [8, 9, 7] and probe['state'] == 'completed' and probe['unmounted'] is True
              and probe['rewards'] == dict(reward=0, f2p_total=108, f2p_passed=0, p2p_total=1404, p2p_passed=1404)
              and control['synthetic'] is True and v.integer(control['model_requests']) == 0,
              'different external gate preflight')
    for version, last in [('B', [24, 40]), ('C', [15, 40])]:
        result = control['controls'][version]
        v.require(result['projected'] == dict(windows=probe['windows'][:-1]+[last], admitted=8,
                                              fixed_rejected=[8] if version == 'C' else [])
                  and result['ordinary'] == dict(windows=[None]*3+[None if version == 'C' else [4, 10]],
                                                 admitted=4, fixed_rejected=[4] if version == 'C' else []),
                  'missing fixed-window counterexample')
    return run


def _desktop_window(trace, data):
    """The one independently reconciled R40/D1/C supervisor stop, never a generic ValueError."""
    pages = trace['public_pages']
    v.fingerprint(pages['archive_sha256'])
    v.require((data['task'], data['version'], data['trial']) == ('D1', 'C', 1)
              and data['commit'] == '378b267ac89c349aa6c2123a788b9273a4949adf'
              and trace['gate_sha256'] == 'a9a43055c4b5b88696283dc4239064134ba79fbbad81e3e694c45b9917040f93'
              and trace['frames'] == ['attempt.py 133', 'native_feedback.py 128', 'Diagnostic stopped ValueError']
              and trace['headers'] == trace['bodies'] == trace['sent'] == 46
              and trace['intents'] == 24 and trace['settled'] == 7 and trace['visible'] == 13
              and trace['status'] == dict(ok=6, denied=6, error=1)
              and trace['votes'] == dict(open=1, approve=5, deny=6, execute=2)
              and trace['final_intents'] == [[21, 'bash', False], [22, 'read_file', True], [23, 'read_file', True]]
              and trace['last_intent'] == 'read_file' and trace['missing_packet'] is True
              and pages['head'] == 'b5addb64f0161ff6bfe94c124ef76f6a1fba5254'
              and pages['reviewed_windows'] == [None, None, None, [4, 10], [7, 15], [10, 24], [15, 33]]
              and pages['observed_bytes'] == [[4009, 4424, 4379, 4532], [247, 17, 17, 17]]
              and pages['public_uncut_estimate'] == [17, 25671, 8377] and pages['final_bytes'] is None
              and 8192 < sum(pages['observed_bytes'][0])
              and sum(map(sum, pages['observed_bytes'])) + sum(pages['public_uncut_estimate'])
                  == pages['intact_estimate'] <= 65536, 'unconfirmed desktop window fault')


def interrupted(proof, data, policy):
    """Check a desktop interruption and disposal, without asserting a native exit or a grade."""
    from datetime import datetime
    ready, job, deployment = proof['ready'], proof['job'], proof['deployment']
    events, terms = data['events'], proof['terms']
    v.require(data['stop'] == 'external_invalid' and data['activity'] == 'unavailable'
              and data['success'] is False and data['independent'] is False
              and not any(k in data for k in ('delivery', 'rewards', 'git_commit', 'diff_sha256', 'verified'))
              and v.object_digest(proof) == data['fault_proof_sha256']
              and v.object_digest(proof['trace']) == data['trace_sha256']
              and proof['ledger_sha256'] == data['ledger_sha256'] == v.meter_digest(events)
              and proof['boot_sha256'] == data['launch_sha256'], 'unmatched interruption')
    v.require(ready['mode'] == 'trial' and ready['tag'] == 'ready'
              and re.fullmatch('[1-9][0-9]{10,13}', ready['run'])
              and all(ready[k] == job[k] for k in ('job', 'run', 'head'))
              and job['labels'] == ['ubuntu-24.04'] and v.integer(job['attempt']) == 1
              and job['head'] == deployment['head'] != deployment['before']
              and deployment['branch'] == 'bench/r34-controls-01' and deployment['slot'] == data['task']
              and deployment['client'] == v.MU_SLOT[data['version']]
              and job['wait'] == job['result'] == 'cancelled' and job['ready'] == job['clean'] == 'success'
              and job['terminal'] == 'skipped' and proof['desktop_key_removed'] is True,
              'unconfirmed interruption cleanup')
    for key in ('archive_sha256', 'payload_sha256', 'server_sha256', 'client_sha256'):
        v.fingerprint(ready[key])
    trace = proof['trace']
    for key in ('log_sha256', 'intents_sha256', 'reviews_sha256'):
        v.fingerprint(trace[key])
    stop = trace['stopped_ms']
    if trace['phase'] == 'outer_feedback_window_rejected':
        _desktop_window(trace, data)
    elif trace['last_intent'] == 'bash':
        # A missing acknowledgement of a refusal grants no execution.
        v.require(trace.get('last_allowed') is False and trace.get('body_timeout_s') == 60
                  and 0 < v.integer(trace['partial_bytes']) <= 2**21
                  and stop - trace['last_intent_ms'] >= 60000, 'unconfirmed interrupted denial')
    else:
        v.require(trace['last_intent'] == 'read_file', 'unreviewed interrupted action')
    if trace['phase'] != 'outer_feedback_window_rejected':
        v.require(trace['phase'] == 'outer_https_response_body_timeout'
                  and trace['headers'] == v.integer(trace['bodies'], len(events))+1, 'unproven transport stop')
    v.require(trace['settled'] == len(events)
              and trace['last_observation'] is None and trace['git_approvals'] == 0
              and trace['terminal'] is None and events[-1]['settled_ms'] <= trace['last_intent_ms'] < stop
              and stop == data['elapsed_ms']+events[0]['reserved_ms']
              and job['completed'].endswith('Z')
              and stop <= datetime.fromisoformat(job['completed'].replace('Z', '+00:00')).timestamp()*1000
              and terms['checked_ms'] <= events[0]['reserved_ms']
              and all(terms[k] == policy[k] for k in ('rates', 'reserve_rates', 'model')),
              'unproven transport stop')
    v.check_time(policy, terms['checked_ms'], events[-1]['settled_ms'])
    return ready['run']

def amendment(root, plan, item):
    """Bind an approved replacement to its original evidence and a distinct synthetic preflight."""
    auth = v.artifact(root, item['authorization'], item['authorization_sha256'])
    v.require(all(auth[k] == item[k] for k in ('position', 'plan_sha256', 'original_sha256'))
              and auth['approval_sha256'] == plan['approval']['sha256']
              and auth['total_units'] == plan['policy']['total_units'] and v.integer(auth['trial']) == item.get('trial', 2)
              and v.label(auth['consent']), 'mismatched replacement approval')
    pre = v.artifact(root, auth['preflight'], auth['preflight_sha256'])
    ready, linked = pre['ready'], pre['linked']
    v.require(pre['synthetic'] is True and v.integer(pre['model_requests']) == 0
              and pre['state'] == 'completed' and pre['unmounted'] is True
              and ready['tag'] == 'ready' and linked['tag'] == 'linked'
              and ready['head'] == pre['deployment']['head']
              and all(ready[k] == linked[k] for k in ('run', 'head', 'job', 'client_sha256', 'server_sha256'))
              and linked['tls'] == 'TLSv1.3' and linked['cleanup'] is True,
              'incomplete transport preflight')
    for key in ('review_sha256', 'desktop_sha256', 'result_sha256'):
        v.fingerprint(pre[key])
    if item['position'] == 'R40/D1/C':
        original = v.parse(v.evidence_bytes(root, path('D1', 'C', 1)))
        v.require(auth['trial'] == 2 and auth['preflight_sha256'] == original['trace']['preflight_sha256']
                  and auth['preflight'] == 'evidence/transport-d1-c-2.json',
                  'unrelated replacement preflight')
    if item['position'] == 'R41/T1/Codex' and auth['trial'] == 2:
        fault = v.parse(v.evidence_bytes(root, path('T1', 'Codex', 1)))
        v.require(auth['trial'] == 2 and auth['preflight'] == 'evidence/transport-t1-codex-2.json'
                  and auth['preflight_sha256'] == fault['inputs']['transport-t1-codex-2'],
                  'different Codex batch preflight')
    if item['position'] == 'R41/T1/Codex' and auth['trial'] == 3:
        from . import batch_fault
        return batch_fault.format_preflight(root, item, auth, pre)
    if item['position'] == 'R41/T1/Codex' and auth['trial'] in (4, 5):
        from . import batch_fault
        return batch_fault.read_preflight(root, item, auth, pre)
    if auth['trial'] == 3:
        probe = pre['transport']
        v.require(auth['previous_sha256'] == item['previous_sha256'] and probe['synthetic'] is True
                  and probe['interrupted_after'] == 18711 and probe['plaintext_bytes'] == 262144
                  and v.integer(probe['response_parts']) == 33 and v.integer(probe['recovered_parts']) == 1
                  and probe['reply_sha256'] == v.sha(bytes(range(256))*1024), 'missing interrupted preflight')
    return linked['run']
