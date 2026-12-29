"""One separately registered version observation. Never loop, retry or use a task prompt."""
from verify_goal import canonical, fingerprint, meter_digest, require, sha
from . import ledger, record, service, verify


def reconcile(book, position, commit, *, started_ms, identity):
    """Publish exactly one already settled probe or leave it open if its effects are unclear."""
    fingerprint(commit, 40)
    audit = verify._audit(book.root)
    audit.allow_protocol(position)
    status = book.status()
    require(status['open'] == (position, 1) and status['pending'] is None, 'unfinished protocol billing')
    events = book.events(position)
    event, = events
    endpoint = event['protocol']
    official = event['model_identity'] in ('mapped', 'version')
    body = service.probe(endpoint, audit.m['policy'])
    require(event['body_sha256'] == sha(body) and event['id'] == position+'-1-req1'
            and event['settled'] is True and event['dispatched'] is True,
            'not the fixed protocol control')
    if official:
        require(identity == dict(model=audit.m['policy']['model'], effort=audit.m['policy']['effort'],
                                 protocol=endpoint, service_request=event['id'],
                                 reply_sha256=event['reply_sha256'], model_identity=event['model_identity']),
                'missing independent confirmation')
    else:
        require(identity is None and event['model_identity'] in ('alias', 'mismatch'),
                'unrecognized service failure')
    log = canonical({k: event[k] for k in ('id', 'body_sha256', 'reply_sha256', 'protocol',
                                            'model_identity', 'charged', 'settled_ms')}).encode()
    row = dict(id=position, commit=commit, source='live', pending=[], platform='darwin',
               command='r67_r71.protocol.observe', log_sha256=sha(log), payload='synthetic', task_inputs=False,
               started_ms=started_ms, ended_ms=ledger._now(), meter=events, meter_sha256=meter_digest(events),
               units=event['charged'], plan_sha256=audit.m['plan_sha256'], exit=0 if official else 1,
               passed=['protocol'] if official else [], status='verified' if official else 'identity_unconfirmed')
    if audit.stage:
        row['phase_sha256'] = audit.m['revisions'][-1]['sha256']
    data = canonical(row).encode()
    record.append(book.root, dict(id=position, sha256=sha(data)), {position+'.json': data, position+'.log': log})
    book.close_reviewed()
    book.audit()
    return official


def observe(book, position, commit, *, key, observed, revoked, protocol):
    """One explicit request after registration, current terms and account review."""
    fingerprint(commit, 40)
    manifest = verify.next_protocol(book.root, position)
    require(manifest['revisions'], 'freeze the baseline before paid controls')
    body = service.probe(protocol, manifest['policy'])

    def approve(name, seq, candidate):
        require(name == position and seq == 1 and candidate == body, 'different probe')
        return sha(candidate)

    start = ledger._now()
    session = service.DeepSeek(book, position, key=key, observed=observed, started_ms=start,
                               approve_body=approve, revoked=revoked, protocol=protocol)
    session.account()
    try:
        session.exchange(1, body)
    except service.meter.Stopped:
        state = book.status()
        if (state['open'] == (position, 1) and state['pending'] is None
                and book.events(position)[0]['model_identity'] in ('alias', 'mismatch')):
            reconcile(book, position, commit, started_ms=start, identity=None)
        raise
    return reconcile(book, position, commit, started_ms=start, identity=session.identity)
