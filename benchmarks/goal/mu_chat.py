"""Bind one headless, text-only μ coding submission to the trusted Chat meter."""
from . import meter
from .journal import v

# Native Chat text and wire bounds, in bytes, excluding transport framing.
_REQUEST = 262144
_REPLY = 1048576
_FIELDS = {'model', 'max_tokens', 'stream', 'messages', 'reasoning_effort', 'tools', 'tool_choice'}


def _definition(tool):
    fn = tool['function']
    return (set(tool) == {'type', 'function'} and tool['type'] == 'function'
            and set(fn) == {'name', 'description', 'parameters'}
            and type(fn['name']) is str and fn['name'] and type(fn['description']) is str
            and fn['parameters']['type'] == 'object')


def _message(item):
    role = item['role']
    if role in ('system', 'user'):
        return set(item) == {'role', 'content'} and type(item['content']) is str
    if role == 'tool':
        return (set(item) == {'role', 'content', 'tool_call_id'} and type(item['content']) is str
                and type(item['tool_call_id']) is str and item['tool_call_id'])
    # Replay is owned by the native adapter. Never rebuild history or decode
    # the tool's nested arguments/output into a replacement protocol message.
    text = {'content', 'reasoning_content', 'encrypted_content', 'refusal'}
    if role != 'assistant' or not set(item) <= text | {'role', 'tool_calls'}:
        return False
    if any(item.get(k) is not None and type(item[k]) is not str for k in text):
        return False
    calls = item.get('tool_calls')
    if calls is None:
        return True
    return type(calls) is list and all(
        set(c) <= {'type', 'id', 'function', 'index'} and c['type'] == 'function'
        and v.integer(c.get('index', i)) == i and type(c['id']) is str and c['id']
        and set(c['function']) == {'name', 'arguments'} and c['function']['name']
        and all(type(value) is str for value in c['function'].values()) for i, c in enumerate(calls))


class MuChat:
    """Exclusive binding for a single attempt, with no outbound capability of its own.

    Supply a Chat Meter and the driver's explicit model and output grant. Exchange
    accepts the native post body (bytes without a line delimiter) and returns the
    reconciled, unmodified reply. Stop the attempt on any failure.
    """

    def __init__(self, gate, *, model, max_tokens):
        if not isinstance(gate, meter.Meter) or gate.protocol != 'chat' or gate.closed:
            raise ValueError('open Chat meter required')
        terms = meter.approval(gate.book.policy)
        v.require(gate.book.policy['service'] == 'DeepSeek' and model == terms['api_model'] == 'deepseek-flash'
                  and terms['effort'] == 'high' and v.integer(max_tokens, 1) <= terms['max_output'],
                  'incorrect native selection')
        self._gate, self._model, self._limit = gate, model, max_tokens

    def exchange(self, request_id, body_bytes):
        """Validate the exact caller bytes before preflight or reservation. Never repair missing fields."""
        gate, self._gate = self._gate, None
        if gate is None:
            raise meter.Stopped('native Chat binding closed')
        try:
            v.require(type(body_bytes) is bytes and 0 < len(body_bytes) <= _REQUEST, 'native request size')
            packet = v.parse(body_bytes.decode('utf-8'))
            tools, messages = packet['tools'], packet['messages']
            v.require(set(packet) == _FIELDS and packet['model'] == self._model and packet['stream'] is False
                      and packet['reasoning_effort'] == 'high' and v.integer(packet['max_tokens']) == self._limit
                      and packet['tool_choice'] == 'auto' and type(tools) is list and tools and all(map(_definition, tools))
                      and type(messages) is list and messages and all(map(_message, messages)), 'native Chat mode')
        except (ValueError, KeyError, TypeError, RecursionError):
            raise meter.Stopped('invalid native Chat request') from None
        raw = gate.exchange(request_id, body_bytes)
        if len(raw) > _REPLY:
            raise meter.Stopped('native reply capacity exceeded')
        self._gate = gate
        return raw
