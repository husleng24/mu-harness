"""One non-streaming, pre-authorized exchange. No network client or credential access."""
from pathlib import Path
import time

from .journal import v

APPROVAL = Path(__file__).resolve().parents[2] / 'docs/acceptance/r34-r41/approval.json'


class Stopped(RuntimeError):
    """No response is available for model or tool processing. Inspect the journal first."""


def usage(protocol, reply):
    """Project only unambiguous native usage. Reasoning is already included in output."""
    data = reply.get('usage')
    v.require(type(data) is dict, 'missing usage')
    if protocol == 'chat':
        total_in = v.integer(data.get('prompt_tokens'))
        out = v.integer(data.get('completion_tokens'))
        hit = v.integer(data.get('prompt_cache_hit_tokens'))
        miss = v.integer(data.get('prompt_cache_miss_tokens'))
    else:
        v.require(protocol == 'responses', 'invalid protocol')
        total_in = v.integer(data.get('input_tokens'))
        out = v.integer(data.get('output_tokens'))
        details = data.get('input_tokens_details')
        v.require(type(details) is dict, 'missing cache split')
        hit = v.integer(details.get('cached_tokens'))
        miss = v.integer(total_in-hit)
    v.require(total_in == hit+miss and v.integer(data.get('total_tokens', total_in+out)) == total_in+out,
              'inconsistent usage')
    return dict(input=total_in, output=out, hit=hit, miss=miss)


def approval(policy):
    return v.approved_terms(policy, APPROVAL.read_bytes())


def request_limit(protocol, body, terms):
    v.require(type(body) is bytes, 'immutable request required')
    packet = v.parse(body)
    common = {'model', 'tools', 'tool_choice', 'stream', 'parallel_tool_calls'}
    if protocol == 'chat':
        allowed = common | {'messages', 'reasoning_effort', 'max_tokens', 'n', 'thinking'}
        v.require(packet['reasoning_effort'] == terms['effort'] and v.integer(packet.get('n', 1)) == 1
                  and packet.get('thinking', {'type': 'enabled'}) == {'type': 'enabled'}, 'unexpected Chat mode')
        items, limit = packet['messages'], packet['max_tokens']
    else:
        allowed = common | {'instructions', 'input', 'reasoning', 'max_output_tokens', 'store'}
        v.require(protocol == 'responses' and packet['reasoning']['effort'] == terms['effort']
                  and packet.get('store', False) is False, 'unexpected Responses mode')
        items, limit = packet['input'], packet['max_output_tokens']
    v.require(set(packet) <= allowed and packet['model'] == terms['api_model']
              and packet['stream'] is False and type(items) is list and items
              and v.integer(limit, 1) <= terms['max_output'], 'invalid upstream request')
    return limit


class Meter:
    """Use one instance per attempt. Both callbacks belong to the trusted driver.

    preflight(position, protocol, request_id, body) reviews the immutable, final
    outbound bytes and returns a grant bound to their SHA-256. It must not send
    the body. Only send receives a permit after a durable reservation. A
    replacement requires the same explicit trial number both here and in each preflight grant.
    """

    def __init__(self, book, position, protocol, preflight, send, *, trial=1, revoked=None):
        v.require(v.integer(trial, 1) <= 2 or (trial in v.TRIALS and (position, trial) in book.revisions),
                  'invalid attempt')
        self.trial = trial
        self.book = book
        self.position = position
        self.protocol = protocol
        self.preflight = preflight
        self.send = send
        self.revoked = revoked
        self.closed = False

    def exchange(self, request_id, body):
        """Return unchanged bytes only after reconciliation. No automatic fallback or retry."""
        if self.closed:
            raise Stopped('meter closed')
        self.closed = True
        stage = 'preflight'
        status = None
        try:
            policy = self.book.policy
            terms = approval(policy)
            maximum = request_limit(self.protocol, body, terms)
            if 'max_tokens' in policy:
                v.require(maximum == policy['max_tokens'], 'different frozen output limit')
            stamp = v.sha(body)
            proof = self.preflight(self.position, self.protocol, request_id, body)
            deadline = v.integer(proof['deadline_ms'], 1)
            now = time.time_ns() // 1_000_000
            end_ms = v.check_time(policy, now, now)
            v.require(proof['plan_sha256'] == self.book.plan and proof['body_sha256'] == stamp
                      and v.integer(proof.get('trial', 1), 1) == self.trial
                      and proof['position'] == self.position and proof['id'] == request_id
                      and proof['protocol'] == self.protocol
                      and all(proof[k] == policy[k] for k in ('model', 'effort', 'service'))
                      and all(proof[k] is True for k in ('authorized', 'isolated', 'grader_ready', 'price_current'))
                      and v.integer(proof['input_bound'], 1) <= terms['max_input']
                      and now < deadline <= min(now + policy['max_ms'], end_ms),
                      'incomplete preflight')

            v.require(self.revoked is None or self.revoked() is False, 'revoked after preflight')
            stage = 'reservation'
            self.book.reserve(self.position, request_id, terms['max_input'], terms['max_output'],
                              trial=self.trial, deadline_ms=deadline)
            v.require(now <= time.time_ns() // 1_000_000 < deadline, 'expired after reservation')
            # Even a late revocation stops the send. Keep the durable hold
            # until reconciliation, just as for other post-reservation stops.
            v.require(self.revoked is None or self.revoked() is False, 'revoked after reservation')
            stage = 'transport'
            status, raw = self.send(self.protocol, body, deadline)
            v.require(status == 200 and type(raw) is bytes, 'unconfirmed response')
            stage = 'usage'
            reply = v.parse(raw.decode('utf-8'))
            v.require(reply['model'] in (terms['api_model'], terms['model']), 'unexpected model')
            measured = usage(self.protocol, reply)
            charged = sum(measured[k]*policy['rates'][k] for k in v.RATES)
            stage = 'reconciliation'
            self.book.reconcile(request_id, model=terms['model'], charged=charged, **measured)

            # A well-metered incomplete reply is billable but cannot drive an action.
            stage = 'release'
            v.require(now <= time.time_ns() // 1_000_000 < deadline and reply.get('error') is None
                      and measured['input'] <= proof['input_bound'] and measured['output'] <= maximum,
                      'invalid completion')
            if self.protocol == 'chat':
                choice, = reply['choices']
                v.require(choice['finish_reason'] in ('stop', 'tool_calls')
                          and choice['message']['role'] == 'assistant', 'incomplete Chat reply')
            else:
                v.require(reply['status'] == 'completed' and reply.get('incomplete_details') is None
                          and type(reply['output']) is list
                          and reply['output'], 'incomplete Responses reply')
        except Exception:
            # Do not forward a callback exception, response body or request to the client.
            http = f' HTTP {status}' if type(status) is int and 100 <= status <= 599 else ''
            raise Stopped('exchange stopped at '+stage+http) from None
        self.closed = False
        return raw
