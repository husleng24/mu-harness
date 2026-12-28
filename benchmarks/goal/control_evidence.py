"""Replay only unscored two-turn controls, never bill their synthetic replies to the study."""
import base64
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'clients'))
from clients import native_result, transport_control, transport_session
from . import hosted_proof, meter, native_evidence, streaming
from .attempt import PLATFORM
from .journal import v


def measurement(client, policy, book):
    events, exchanges = book['events'], book['exchanges']
    v.require(book['synthetic'] is True and book['external_inference'] is False
              and book['excess_refused'] is True and v.integer(book['pending']) == 0
              and len(events) == len(exchanges) == v.integer(book['requests']) == 2
              and book['meter_sha256'] == v.meter_digest(events), 'different synthetic control')
    # Synthetic time is bound to the control's own five-minute window.
    # Service-day restrictions apply to actual external calls only.
    terms = meter.approval(policy)
    start = v.integer(events[0]['reserved_ms'], 1)
    duration = transport_control.ledger.CONTROL_SECONDS*1000
    local = dict(policy, max_requests=2, max_ms=duration, window=dict(start_ms=start, end_ms=start+duration))
    total = v.account(events, local, dict(units=0, requests=set(), approval=terms))
    v.require(total == v.integer(book['simulated_units']), 'unsettled control')
    protocol = transport_control.protocol_for(client)
    prefix = 'R41-'+transport_control.VERSIONS[client]+'-linux-transport-1-'
    for i, (event, record) in enumerate(zip(events, exchanges, strict=True), 1):
        raw = transport_control._reply(client, i == 1)
        wire = raw if client == 'mu' else streaming.frames(protocol, raw)
        v.require(event['id'] == record['id'] == prefix+str(i) and record['protocol'] == protocol
                  and record['reply_sha256'] == v.sha(raw) and record['wire_sha256'] == v.sha(wire)
                  and (event['input'], event['hit'], event['output']) == (10, 2, 5),
                  'different synthetic exchange')
        for field in ('client_sha256', 'request_sha256'):
            v.fingerprint(record[field])
    v.require(exchanges[0]['client_sha256'] != exchanges[1]['client_sha256']
              and exchanges[0]['request_sha256'] != exchanges[1]['request_sha256'], 'repeated control request')


def mu(review, exchanges, task, extended):
    end, rows = review['end'], review['records']
    raw = base64.b64decode(end['stderr'], validate=True)
    result = native_result.check(raw, end['returncode'], (2, 1, 1), rows, position='R41/F/linux/transport',
                                 stream=1, requests=70, task_sha256=task, extended=extended)
    v.require(result == review['result']['native'] and result['state'] == 'completed'
              and result['observations'] == dict(ok=1, error=0, denied=1)
              and end['commands'] == {'2': dict(mode='execute', status=0, bytes=41)}
              and set(end['changes']) == {'2'}, 'different μ control outcome')
    before = end['changes']['2']['before_sha256']
    v.fingerprint(before)
    v.require(end['changes']['2']['after_sha256'] == before, 'unexpected μ change')
    for i, call in enumerate(transport_control._calls('mu')):
        record = rows[2+i]['intent']
        v.require(record['name_sha256'] == v.sha(b'bash') and record['allowed'] is (i == 0)
                  and record['arguments_sha256'] == v.sha(call['function']['arguments'].encode())
                  and record['action'] == i+1, 'different μ vote')
    for i, record in zip((1, 4), exchanges, strict=True):
        v.require(all(rows[i]['intent'][k] == value for k, value in record.items()), 'different μ exchange')


def check(plan, version, data, grader):
    item, facts = data['details']['transport'], data['control']
    selected = v.final_product(plan)
    client = 'mu' if version == 'F' else version.lower()
    name = 'mu-b' if client == 'mu' else client
    job = data['hosted']['deployment']
    run = hosted_proof._endpoint(data['hosted'], 'D1', name, 'trial', 5)
    v.require(job.get('control') is True and not job.get('diagnostic') and job['product'] == selected
              and 'events' not in data and data['checks'] == {'transport': True}, 'misplaced control')
    boot, guest, review = facts['machine'], facts['guest'], facts['review']
    end = review['end']
    v.check_launch(plan, version, item)
    v.fingerprint(facts['launch_sha256'])
    v.fingerprint(boot['initrd_sha256'])
    receipt = dict(launch_sha256=facts['launch_sha256'], log_sha256=item['log_sha256'], guest=guest,
                   unmounted=facts['unmounted'], end=end, collection=facts['collection'],
                   independent=facts['independent'])
    v.require(v.object_digest(receipt) == facts['receipt_sha256'] and facts['unmounted'] is True
              and boot['name'] == name and boot['task'] == 'D1' and 'prompt' not in boot
              and boot['task_sha256'] == plan['tasks']['D1']['prompt_sha256']
              and boot['facts'] == {k: plan['tasks']['D1'][k] for k in v.TASK_DIGESTS}
              and all(item[k] == val for k, val in boot['facts'].items())
              and all(item[k] == plan['policy'][k] for k in PLATFORM)
              and all(boot[k] == plan['policy'][k] for k in ('accelerator', 'max_tokens', 'max_requests',
                                                            'cpu', 'network', 'memory_bytes'))
              and boot['binary_sha256'] == item['binary_sha256'] and boot['arch'] == guest['arch'] == 'x86_64'
              and guest['accelerator'] == 'kvm' and guest['builds'] == boot['builds']
              and guest['guest_exit'] == guest['final_populated'] == 0 and boot['head'] == grader['identity']['head']
              and boot['tree'] == grader['identity']['tree'] and facts['collection']['status'] == 'no_commit'
              and facts['independent']['rewards'] == grader['rows'][0]['rewards']
              and end['counts'] == [2, 1, 1] and end['returncode'] == 0, 'different control machine or outcome')
    native_evidence._delivery(plan, 'D1', facts['collection'], facts['independent'], {}, grader)
    measurement(client, plan['policy'], facts['meter'])
    if client == 'mu':
        v.require(boot['builds']['mu-b'] == boot['binary_sha256'], 'different μ binary')
        mu(review, facts['meter']['exchanges'], boot['task_sha256'], selected == 'C')
    else:
        path = 'clients/pi/dist/bundle/cli.js' if client == 'pi' else 'clients/codex/bin/codex'
        v.require(boot['entries'][path] == boot['binary_sha256']
                  and boot['config_sha256'] == plan['versions'][version]['config_sha256'], 'different CLI settings')
        transport_session.check_cli(client, boot['head'], review['actions'], review['feedback'], end)
    return run
