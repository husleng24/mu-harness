"""Fixed public Responses shape check. No guest, tool execution or task data."""
from .journal import v

AUTH = 'evidence/authorization-protocol.json'
POSITION = 'R41/T1/Codex'


def body(policy):
    """Build the only permitted upstream bytes. The example tool has no implementation."""
    commands = ['git rev-parse HEAD', 'git rev-parse --short=12 HEAD', 'git status --short']
    params = dict(type='object', properties=dict(cmd=dict(type='string', enum=commands)),
                  required=['cmd'], additionalProperties=False)
    tool = dict(type='function', name='exec_command', description='Read-only example. No command is executed.',
                parameters=params)
    text = 'Protocol fixture only. Make three parallel calls to exec_command, one per allowed value. No other text.'
    return v.canonical(dict(model='deepseek-flash', reasoning=dict(effort='high'), store=False, stream=False,
                            max_output_tokens=policy['max_tokens'], tool_choice='auto', parallel_tool_calls=True,
                            tools=[tool], input=[dict(type='message', role='user', content=[
                                dict(type='input_text', text=text)])])).encode()


def authorization(plan, prior):
    v.require(prior and prior[-1][:2] == (POSITION, 2) and prior[-1][3], 'not after second interruption')
    return dict(position=v.PROTOCOL, plan_sha256=plan['plan_sha256'], approval_sha256=plan['approval']['sha256'],
                previous_sha256=prior[-1][2], total_units=3000000000, max_requests=2, protocol='responses',
                consent='授权协议检查及有条件的一次追加替代，全轮仍限 ¥30',
                body_sha256=v.sha(body(plan['policy'])), tools_executed=0)


def shape(raw):
    """Only project types and emptiness. Never serialize a provider value or argument."""
    from . import streaming
    reply = v.parse(raw)
    streaming._check_output(reply)
    def field(item, key):
        if key not in item:
            return 'absent'
        val = item[key]
        return 'null' if val is None else type(val).__name__+('+' if val else '0')

    return [dict(type=item['type'], status=field(item, 'status'), summary=field(item, 'summary'),
                 encrypted=field(item, 'encrypted_content'), content=field(item, 'content'),
                 parts=[part['type'] for part in item.get('content') or []]) for item in reply['output']]


# The first protocol reservation is a single reviewed historical fact.
# A generic transport error cannot be used to release any other reservation.
TLS = '51f9e53bb9c95b7a2d7534e33a326770d08f87db0e80c3a1494f0a28630ba926'


def released(settled_ms):
    return dict(kind='released_hold', dispatched=False, id='R41-Codex-protocol-1',
                reserved=524288000, max_input=1048576, max_output=393216, reserved_ms=1798469745808,
                charged=0, settled_ms=settled_ms, proof_sha256=TLS)


def account(events, policy, ledger):
    hold, sent = events
    v.require(v.canonical(hold) == v.canonical(released(hold['settled_ms']))
              and hold['reserved'] == v.reservation(policy, hold['max_input'], hold['max_output'])
              and hold['reserved_ms'] < hold['settled_ms'] <= sent['reserved_ms']
              and sent['id'] == 'R41-Codex-protocol-2', 'unverified protocol reservation')
    v.require(ledger.get('settled_ms', 0) <= hold['reserved_ms']
              and ledger['units']+hold['reserved'] <= policy['total_units']
              and sent['reserved_ms']-hold['reserved_ms'] < policy['max_ms'], 'out-of-order protocol check')
    v.check_time(policy, hold['reserved_ms'], sent['settled_ms'])
    v.account([sent], policy, ledger)


def verify(root, plan, prior, row, data):
    policy = plan['policy']
    auth = v.artifact(root, AUTH, data['authorization_sha256'])
    events, checks = data['events'], data['observations']
    evidence = v.artifact(root, 'evidence/protocol-tls.json', TLS)
    v.require(evidence['authority'] == data['authorization_sha256'] and evidence['model_dispatched'] is False
              and evidence['body_sha256'] == auth['body_sha256'], 'different protocol reservation')
    v.require(auth == authorization(plan, prior) and auth['total_units'] == policy['total_units']
              and row['trial'] == 1 and data['synthetic_input'] is True and data['tools_executed'] == 0
              and row['artifact'] == 'evidence/protocol.json' and data['ledger_sha256'] == v.object_digest(events)
              and len(events) == len(checks)+1 == auth['max_requests'], 'unapproved protocol check')
    for i, (event, check) in enumerate(zip(events[1:], checks), 2):
        terms = check['terms']
        v.require(event['id'] == f'R41-Codex-protocol-{i}' and check['body_sha256'] == auth['body_sha256']
                  and terms['checked_ms'] <= event['reserved_ms']
                  and all(terms[k] == policy[k] for k in ('rates', 'reserve_rates', 'model'))
                  and check['shape'], 'unmatched protocol observation')
        reason, *calls = check['shape']
        v.require(reason == dict(type='reasoning', status='str+', summary='list0', content='list+',
                                 encrypted='str+', parts=['reasoning_text'])
                  and calls == [dict(type='function_call', status='str+', content='absent', summary='absent',
                                     encrypted='absent', parts=[])]*3, 'different protocol fixture')
        v.fingerprint(check['reply_sha256'])
        v.check_time(policy, terms['checked_ms'], event['settled_ms'])
