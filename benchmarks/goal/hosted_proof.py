"""Recheck the redacted cross-links of an independently collected μ trial."""
import re
from .journal import v


def path(task, version, number):
    v.require(any(p.split('/')[1:] == [task, version] for p in v.MU_TRIALS), 'unexpected hosted task')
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


def calibration(proof, slot, pair):
    """Require calibration mode and the digest of this exact canonical private reply."""
    v.require(slot in v.TASKS[3:] and set(proof) == {'ready', 'linked', 'deployment', 'pair_sha256'}
              and proof['pair_sha256'] == v.object_digest(pair), 'unmatched calibration result')
    return _endpoint(proof, slot, 'calibration', 'calibration', 1)


def check(proof, data, policy):
    """Verify recorded facts, not possession of credentials or live ownership of a job."""
    v.require(v.object_digest(proof) == data['proof_sha256'], 'different hosted proof')
    terms = proof['terms']
    run = _endpoint(proof, data['task'], v.MU_SLOT[data['version']], 'trial', len(data['events'])+4)
    for key in ('intents_sha256', 'votes_sha256', 'grants_sha256'):
        v.fingerprint(proof[key])
    v.require(proof['boot_sha256'] == data['launch_sha256'] and proof['receipt_sha256'] == data['receipt_sha256']
              and proof['ledger_sha256'] == data['ledger_sha256'] and terms['checked_ms'] <= data['events'][0]['reserved_ms']
              and all(v.canonical(terms[k]) == v.canonical(policy[k]) for k in ('rates', 'reserve_rates', 'model')),
              'unmatched hosted review or service')
    v.check_time(policy, terms['checked_ms'], data['events'][-1]['settled_ms'])
    return run


def interrupted(proof, data, policy):
    """Check a desktop body timeout and disposal, without asserting a native exit or a grade."""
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
    if trace['last_intent'] == 'bash':
        # A missing acknowledgement of a refusal grants no execution.
        v.require(trace.get('last_allowed') is False and trace.get('body_timeout_s') == 60
                  and 0 < v.integer(trace['partial_bytes']) <= 2**21
                  and stop - trace['last_intent_ms'] >= 60000, 'unconfirmed interrupted denial')
    else:
        v.require(trace['last_intent'] == 'read_file', 'unreviewed interrupted action')
    v.require(trace['phase'] == 'outer_https_response_body_timeout'
              and trace['headers'] == v.integer(trace['bodies'], len(events))+1
              and trace['settled'] == len(events)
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
    if auth['trial'] == 3:
        probe = pre['transport']
        v.require(auth['previous_sha256'] == item['previous_sha256'] and probe['synthetic'] is True
                  and probe['interrupted_after'] == 18711 and probe['plaintext_bytes'] == 262144
                  and v.integer(probe['response_parts']) == 33 and v.integer(probe['recovered_parts']) == 1
                  and probe['reply_sha256'] == v.sha(bytes(range(256))*1024), 'missing interrupted preflight')
    return linked['run']
