"""Restore client SSE only after a trusted Meter has released a complete reply."""
import json

from . import meter
from .journal import v

# HTTP body limit. A completed Responses item appears in up to three events.
_INPUT = 1048576
_STREAM = 4 * _INPUT


def _data(packet):
    raw = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    return b'data: ' + raw + b'\n\n'


def _arguments(fn):
    v.label(fn['name'])
    v.parse(v.label(fn['arguments']))  # Validate a complete object, preserve the original string.


def _chat(reply):
    v.require(reply['object'] == 'chat.completion' and type(reply['choices']) is list
              and reply.get('status', 'completed') == 'completed', 'chat envelope')
    if 'created' in reply:
        v.integer(reply['created'])
    choice, = reply.pop('choices')
    usage = reply.pop('usage')
    reply['object'] = 'chat.completion.chunk'
    message = choice.pop('message')
    stop = choice.pop('finish_reason')
    v.require(set(choice) <= {'index', 'logprobs'} and v.integer(choice['index']) == 0, 'choice')
    text = {'content', 'reasoning_content', 'encrypted_content'}
    v.require(set(message) <= text | {'role', 'refusal', 'tool_calls'} and message['role'] == 'assistant'
              and message.get('refusal') in (None, '')
              and all(message.get(k) is None or type(message[k]) is str for k in text), 'chat message')
    calls = message.get('tool_calls')
    if calls is None or calls == []:
        v.require(stop == 'stop' and v.label(message['content']), 'no text')
    else:
        v.require(stop == 'tool_calls' and type(calls) is list, 'finish mismatch')
        ids = set()
        for index, call in enumerate(calls):
            v.require(set(call) <= {'id', 'index', 'type', 'function'} and call['type'] == 'function'
                      and set(call['function']) == {'name', 'arguments'} and v.label(call['id']) not in ids
                      and v.integer(call.get('index', index)) == index, 'tool call')
            ids.add(call['id'])
            _arguments(call['function'])
            call['index'] = index
    first = dict(reply, choices=[dict(choice, delta=message, finish_reason=None)])
    last = dict(reply, choices=[dict(index=0, delta={}, finish_reason=stop)], usage=usage)
    return _data(first) + _data(last) + b'data: [DONE]\n\n'


def _parts(parts, kind):
    v.require(type(parts) is list, 'invalid parts')
    fields = {'type', 'text'}
    if kind == 'output_text':
        fields.update(('annotations', 'logprobs'))
    for part in parts:
        v.require(set(part) <= fields and part['type'] == kind and type(part['text']) is str
                  and type(part.get('annotations', [])) is list
                  and (part.get('logprobs') is None or type(part['logprobs']) is list), 'unsupported content')


def _check_output(reply):
    items = reply['output']
    v.require(reply['object'] == 'response' and reply['status'] == 'completed'
              and type(items) is list, 'incomplete response')
    ids, calls = set(), set()
    fields = {'type', 'id', 'status'}
    final = False
    for item in items:
        kind = item['type']
        v.require(v.label(item['id']) not in ids, 'duplicate output item')
        ids.add(item['id'])
        if kind == 'reasoning':
            v.require(set(item) <= fields | {'content', 'encrypted_content', 'summary'}
                      and item.get('status') in (None, 'completed')
                      and (item.get('encrypted_content') is None or type(item['encrypted_content']) is str), 'reasoning')
            _parts(item['summary'], 'summary_text')
            if item.get('content') is not None:
                _parts(item['content'], 'reasoning_text')
            continue
        v.require(item['status'] == 'completed', 'unfinished item')
        if kind == 'message':
            phase = item.get('phase')
            v.require(set(item) <= fields | {'role', 'phase', 'content'} and item['role'] == 'assistant'
                      and phase in (None, 'commentary', 'final_answer'), 'unsupported message')
            _parts(item['content'], 'output_text')
            if phase != 'commentary' and any(p['text'].strip() for p in item['content']):
                final = True
        else:
            v.require(kind in ('function_call', 'custom_tool_call') and v.label(item['call_id']) not in calls,
                      'unsupported or duplicate call')
            calls.add(item['call_id'])
            argument = 'arguments' if kind == 'function_call' else 'input'
            v.require(set(item) == fields | {'name', 'call_id', argument}, 'unsupported call fields')
            if kind == 'function_call':
                _arguments(item)
            else:
                v.label(item['name'])
                v.label(item['input'])
    v.require(final or calls, 'no visible outcome')


def _responses(reply):
    _check_output(reply)
    stream = bytearray()
    sequence = 0

    def send(kind, **fields):
        nonlocal sequence
        packet = dict(type=kind, sequence_number=sequence, **fields)
        event = b'event: ' + kind.encode() + b'\n' + _data(packet)
        v.require(len(stream) + len(event) <= _STREAM, 'stream capacity')
        stream.extend(event)
        sequence += 1

    send('response.created', response=dict(id=reply['id'], status='in_progress'))
    for index, item in enumerate(reply['output']):
        start = dict(item, status='in_progress')
        for key in ('content', 'arguments', 'input'):
            if start.get(key):
                start[key] = [] if key == 'content' else ''
        send('response.output_item.added', output_index=index, item=start)
        send('response.output_item.done', output_index=index, item=item)
    send('response.completed', response=reply)
    return bytes(stream)


def frames(protocol, raw_bytes):
    """Return an entire UTF-8 event stream or raise ValueError without releasing a prefix.

    The trusted driver must supply Meter.exchange output and stop on failure.
    This function cannot attest settlement or authorize actions.
    """
    try:
        v.require(protocol in ('chat', 'responses') and type(raw_bytes) is bytes
                  and 0 < len(raw_bytes) <= _INPUT, 'bad input')
        reply = v.parse(raw_bytes.decode('utf-8'))
        v.require(reply.get('error') is None and reply.get('incomplete_details') is None, 'failed reply')
        v.label(reply['id'])
        v.label(reply['model'])
        meter.usage(protocol, reply)
        stream = _chat(reply) if protocol == 'chat' else _responses(reply)
        v.require(len(stream) <= _STREAM, 'stream capacity')
        return stream
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ValueError('invalid client stream') from None
