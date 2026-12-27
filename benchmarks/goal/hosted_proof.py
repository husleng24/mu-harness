"""Recheck the redacted cross-links of an independently collected A/B trial."""
import re
from .journal import v


def path(task, version, number):
    v.require(task in v.TASKS[:3] and version in ('A', 'B'), 'unexpected hosted task')
    return f'evidence/hosted-{task.lower()}-{version.lower()}-{v.integer(number, 1)}.json'


def check(proof, data, policy):
    """Verify recorded facts, not possession of credentials or live ownership of a job."""
    v.require(v.object_digest(proof) == data['proof_sha256'], 'different hosted proof')
    ready, closed, deployment, terms = (proof[k] for k in ('ready', 'linked', 'deployment', 'terms'))
    for key in ('base', 'before', 'head', 'tree'):
        v.fingerprint(deployment[key], 40)
    for key in ('pin', 'workflow_sha256'):
        v.fingerprint(deployment[key])
    v.require(deployment['slot'] == data['task'] and deployment['client'] == 'mu-'+data['version'].lower()
              and deployment['branch'] == 'bench/r34-controls-01' and deployment['head'] == ready['head']
              and deployment['head'] != deployment['before'], 'different hosted deployment')
    for tag, item in (('ready', ready), ('linked', closed)):
        for key in ('archive_sha256', 'payload_sha256', 'server_sha256', 'client_sha256'):
            v.fingerprint(item[key])
        v.integer(item['artifact'], 1)
        v.require(item['mode'] == 'trial' and item['tag'] == tag and item['client_sha256'] != item['server_sha256'],
                  'not a formal trial endpoint')
    v.integer(ready['job'], 1)
    v.fingerprint(closed['transcript_sha256'])
    v.require(all(ready[k] == closed[k] for k in ('run', 'job', 'head', 'server_sha256', 'client_sha256'))
              and re.fullmatch('[1-9][0-9]{10,13}', ready['run'])
              and closed['cleanup'] is True and closed['tls'] == 'TLSv1.3'
              and ready['artifact'] != closed['artifact'] and v.integer(closed['exchanges']) >= len(data['events'])+4,
              'incomplete hosted trial closure')
    for key in ('intents_sha256', 'votes_sha256', 'grants_sha256'):
        v.fingerprint(proof[key])
    v.require(proof['boot_sha256'] == data['launch_sha256'] and proof['receipt_sha256'] == data['receipt_sha256']
              and proof['ledger_sha256'] == data['ledger_sha256'] and terms['checked_ms'] <= data['events'][0]['reserved_ms']
              and all(v.canonical(terms[k]) == v.canonical(policy[k]) for k in ('rates', 'reserve_rates', 'model')),
              'unmatched hosted review or service')
    v.check_time(policy, terms['checked_ms'], data['events'][-1]['settled_ms'])
    return ready['run']
