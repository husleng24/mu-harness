"""Validate a native Pi or Codex request before the trusted meter. No transport."""
import json

from . import meter
from .journal import v

_BODY_BYTES = 1048576  # Same native body bound as the isolated CLI endpoint.
_PI = {'read', 'write', 'edit', 'bash'}
_CODEX = {'exec_command', 'write_stdin'}


def _check(ok):
    if not ok:
        raise ValueError('invalid CLI request')


def _text(content, kind):
    if type(content) is str:
        return
    _check(type(content) is list and content)
    for part in content:
        if kind == 'output_text':
            _check(part.get('annotations') in (None, []) and part.get('logprobs') in (None, []))
            fields = {'type', 'text', 'annotations', 'logprobs'}
        else:
            fields = {'type', 'text'}
        _check(set(part) <= fields and part['type'] == kind and type(part['text']) is str)


def _function(fn, names):
    _check(set(fn) <= {'name', 'description', 'parameters', 'strict'} and fn['name'] in names
           and type(fn['description']) is str and fn['parameters']['type'] == 'object'
           and type(fn.get('strict', False)) is bool)
    return fn['name']


def _chat_message(item):
    role = item['role']
    if role == 'assistant':
        _check(set(item) <= {'role', 'content', 'reasoning_content', 'tool_calls'}
               and type(item.get('reasoning_content', '')) is str)
        if item.get('content') is not None:
            _text(item['content'], 'text')
        calls = item.get('tool_calls', [])
        _check(type(calls) is list and (calls or item.get('content')))
        for index, call in enumerate(calls):
            fn = call['function']
            _check(set(call) <= {'type', 'id', 'function', 'index'} and call['type'] == 'function'
                   and v.label(call['id']) and v.integer(call.get('index', index)) == index
                   and set(fn) == {'name', 'arguments'} and fn['name'] in _PI and type(fn['arguments']) is str)
        return
    if role == 'tool':
        _check(set(item) == {'role', 'content', 'tool_call_id'} and v.label(item['tool_call_id']))
    else:
        _check(role in ('system', 'user') and set(item) == {'role', 'content'})
    _text(item['content'], 'text')


def _chat(packet, limit):
    _check(set(packet) <= {'model', 'messages', 'tools', 'stream', 'stream_options', 'thinking',
                           'reasoning_effort', 'max_completion_tokens', 'parallel_tool_calls'}
           and v.integer(packet['max_completion_tokens'], 1) == limit and packet['reasoning_effort'] == 'high'
           and packet['thinking'] == {'type': 'enabled'})
    if 'stream_options' in packet:
        options = packet['stream_options']
        _check(set(options) == {'include_usage'} and options['include_usage'] is True)
    tools = packet['tools']
    _check(len(tools) == len(_PI) and all(set(t) == {'type', 'function'} and t['type'] == 'function' for t in tools)
           and {_function(t['function'], _PI) for t in tools} == _PI)
    for item in packet['messages']:
        _chat_message(item)
    return dict(messages=packet['messages'], tools=tools, max_tokens=limit, thinking=packet['thinking'],
                reasoning_effort='high')


def _tools(tools):
    selected = []
    namespace = patch = False
    functions = set()
    for tool in tools:
        kind = tool['type']
        if kind == 'namespace':
            _check(not namespace and tool['name'] == 'message_user'
                   and set(tool) <= {'type', 'name', 'description', 'tools'})
            namespace = True
            continue
        if kind == 'custom':
            _check(not patch and tool['name'] == 'apply_patch' and type(tool['description']) is str
                   and set(tool) <= {'type', 'name', 'description', 'format'})
            if 'format' in tool:
                fmt = tool['format']
                _check(set(fmt) == {'type', 'syntax', 'definition'} and fmt['type'] == 'grammar'
                       and fmt['syntax'] == 'lark' and v.label(fmt['definition']))
            patch = True
        else:
            _check(kind == 'function')
            name = _function({k: val for k, val in tool.items() if k != 'type'}, _CODEX)
            _check(name not in functions)
            functions.add(name)
        selected.append(tool)
    _check(functions == _CODEX)
    return selected, patch


def _response_item(item, patch):
    kind = item['type']
    fields = {'type', 'id', 'status'}
    _check(item.get('status') in (None, 'completed'))
    if item.get('id') is not None:
        v.label(item['id'])
    if kind == 'message':
        _check(set(item) <= fields | {'role', 'content', 'phase'}
               and item['role'] in ('developer', 'system', 'user', 'assistant')
               and item.get('phase') in (None, 'commentary', 'final_answer'))
        _text(item['content'], 'output_text' if item['role'] == 'assistant' else 'input_text')
    elif kind == 'reasoning':
        _check(set(item) <= fields | {'summary', 'content', 'encrypted_content'}
               and type(item['summary']) is list)
        if item['summary']:
            _text(item['summary'], 'summary_text')
        if item.get('content') is not None:
            _text(item['content'], 'reasoning_text')
        if item.get('encrypted_content') is not None:
            # DeepSeek may return both forms, but only accepts plaintext
            # reasoning on input. Never forward opaque bytes or lose the sole copy.
            _check(v.label(item['encrypted_content']) and not item['summary']
                   and type(item.get('content')) is list and any(p['text'].strip() for p in item['content']))
            del item['encrypted_content']
    else:
        v.label(item['call_id'])
        fields.add('call_id')
        if kind == 'function_call':
            _check(set(item) <= fields | {'name', 'arguments'} and item['name'] in _CODEX
                   and type(item['arguments']) is str)
        elif kind == 'custom_tool_call' and patch:
            _check(set(item) <= fields | {'name', 'input'} and item['name'] == 'apply_patch' and v.label(item['input']))
        else:
            _check((kind == 'function_call_output' or (kind == 'custom_tool_call_output' and patch))
                   and set(item) <= fields | {'output'})
            _text(item['output'], 'input_text')


def _responses(packet, limit):
    _check(set(packet) <= {'model', 'input', 'instructions', 'tools', 'stream', 'tool_choice', 'reasoning',
                           'parallel_tool_calls', 'store', 'client_metadata', 'prompt_cache_key', 'include'}
           and packet['tool_choice'] == 'auto' and packet.get('store', False) is False
           and packet.get('include', []) in ([], ['reasoning.encrypted_content'])
           and type(packet.get('client_metadata', {})) is dict and type(packet.get('prompt_cache_key', '')) is str
           and packet['reasoning'] in ({'effort': 'high'}, {'effort': 'high', 'summary': 'auto'}))
    tools, patch = _tools(packet['tools'])
    for item in packet['input']:
        _response_item(item, patch)
    request = dict(input=packet['input'], tools=tools, store=False, reasoning=dict(effort='high'),
                   max_output_tokens=limit)
    if 'instructions' in packet:
        _check(type(packet['instructions']) is str)
        request['instructions'] = packet['instructions']
    return request


def upstream(client, raw_bytes, *, max_tokens):
    """Return the complete non-streaming body or raise ValueError before dispatch.

    max_tokens is supplied by the trusted driver. The caller must submit these
    exact bytes to the matching Meter, which verifies authorization separately.
    """
    try:
        _check(client in ('pi', 'codex') and type(raw_bytes) is bytes and 0 < len(raw_bytes) <= _BODY_BYTES)
        v.integer(max_tokens, 1)
        packet = v.parse(raw_bytes.decode('utf-8'))
        _check(packet['model'] == 'deepseek-flash' and packet['stream'] is True and type(packet['tools']) is list)
        protocol, build = ('chat', _chat) if client == 'pi' else ('responses', _responses)
        request = build(packet, max_tokens)
        request.update(model=packet['model'], tool_choice='auto', stream=False)
        if 'parallel_tool_calls' in packet:
            _check(type(packet['parallel_tool_calls']) is bool)
            request['parallel_tool_calls'] = packet['parallel_tool_calls']
        body = json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
        _check(len(body) <= _BODY_BYTES)
        terms = v.parse(meter.APPROVAL.read_bytes())
        meter.request_limit(protocol, body, terms)
        return body
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError):
        raise ValueError('invalid CLI request') from None
