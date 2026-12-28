"""Offline CLI request fixtures only. No client, account, or model is started."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import meter
from goal.cli_request import upstream


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()


def fn(name):
    return dict(name=name, description='Synthetic description', strict=False,
                parameters=dict(type='object', properties={'line': dict(type='string')}))


def pi():
    messages = [dict(role='system', content='instructions'),
                dict(role='user', content=[dict(type='text', text='测试')])]
    return dict(model='deepseek-flash', reasoning_effort='high', thinking=dict(type='enabled'),
                max_completion_tokens=4096, stream=True, stream_options=dict(include_usage=True),
                messages=messages, tools=[dict(type='function', function=fn(t))
                                          for t in ('write', 'read', 'edit', 'bash')])


def codex():
    return dict(model='deepseek-flash', reasoning=dict(effort='high', summary='auto'), store=False,
                parallel_tool_calls=True, tool_choice='auto', stream=True, include=['reasoning.encrypted_content'],
                client_metadata=dict(origin='local-only'), prompt_cache_key='local-only-key',
                input=[dict(type='message', role=role, id=None, content=[dict(type='input_text', text=role)])
                       for role in ('developer', 'user')],
                tools=[dict(type='function', **fn(t)) for t in ('exec_command', 'write_stdin')] +
                      [dict(type='namespace', name='message_user', description='local-only', tools=[])])


class Request(unittest.TestCase):
    def accepted(self, client, packet, limit=4096):
        result = upstream(client, wire(packet), max_tokens=limit)
        terms = meter.v.parse(meter.APPROVAL.read_bytes())
        proto = 'chat' if client == 'pi' else 'responses'
        self.assertEqual(meter.request_limit(proto, result, terms), limit)
        self.assertNotIn(b'local-only', result)
        self.assertNotIn(b'message_user', result)
        return json.loads(result)

    def rejected(self, client, packet, limit=4096):
        raw = wire(packet) if type(packet) is dict else packet
        with self.assertRaisesRegex(ValueError, '^invalid CLI request$'):
            upstream(client, raw, max_tokens=limit)

    def test_pi_preserves_native_chat(self):
        packet = pi()
        expected = dict(model='deepseek-flash', messages=packet['messages'], tools=packet['tools'],
                        stream=False, reasoning_effort='high', max_tokens=4096,
                        thinking=dict(type='enabled'), tool_choice='auto')
        self.assertEqual(self.accepted('pi', packet), expected)
        call = dict(id='c', type='function', function=dict(name='bash', arguments='{ "line": "a" }'))
        packet['messages'].extend([dict(role='assistant', content=None, reasoning_content='记忆', tool_calls=[call]),
                                   dict(role='tool', tool_call_id='c', content='raw\n{"ok":true}')])
        self.assertEqual(self.accepted('pi', packet), expected)
        packet.update(max_completion_tokens=128, parallel_tool_calls=False)
        self.assertIs(self.accepted('pi', packet, 128)['parallel_tool_calls'], False)

    def test_codex_preserves_history_and_only_selected_fields(self):
        packet = codex()
        first = self.accepted('codex', packet)
        self.assertEqual(first, dict(model='deepseek-flash', input=packet['input'], tools=packet['tools'][:2],
                                     stream=False, tool_choice='auto', store=False, reasoning=dict(effort='high'),
                                     max_output_tokens=4096, parallel_tool_calls=True))
        packet['instructions'] = 'preserve exactly\n'
        packet['input'].extend([
            dict(type='reasoning', id='r', summary=[dict(type='summary_text', text='note')],
                 content=[dict(type='reasoning_text', text='prior')]),
            dict(type='message', role='assistant', id='m', phase='commentary',
                 content=[dict(type='output_text', text='checking', annotations=[])]),
            dict(type='function_call', status='completed', id='a', call_id='c', name='exec_command', arguments='{}'),
            dict(type='function_call_output', id='b', call_id='c', output=[dict(type='input_text', text='ok\n')])])
        body = self.accepted('codex', packet)
        self.assertEqual(body['instructions'], packet['instructions'])
        self.assertEqual(body['input'], packet['input'])

    def test_custom_apply_patch_only_if_advertised(self):
        packet = codex()
        packet['input'] += [dict(type='custom_tool_call', call_id='c', name='apply_patch', input='patch\n'),
                            dict(type='custom_tool_call_output', call_id='c', output='ok')]
        self.rejected('codex', packet)
        packet['tools'].insert(0, dict(type='custom', name='apply_patch', description='test',
                                       format=dict(type='grammar', syntax='lark', definition='test')))
        result = self.accepted('codex', packet)
        self.assertEqual(result['tools'], packet['tools'][:-1])
        self.assertEqual(result['input'], packet['input'])

    def test_explicit_grant_is_not_the_fixture_default(self):
        excess = meter.v.parse(meter.APPROVAL.read_bytes())['max_output'] + 1
        for client, packet in [('pi', dict(pi(), max_completion_tokens=8192)), ('codex', codex())]:
            self.accepted(client, packet, 8192)
        self.rejected('pi', dict(pi(), max_completion_tokens=excess), excess)
        self.rejected('codex', codex(), excess)

    def test_fixed_policies_and_bounds(self):
        for client, packet in [('pi', pi()), ('codex', codex())]:
            for change in (dict(model='other'), dict(stream=1), dict(stream=False), dict(temperature=0),
                           dict(max_tokens=4000), dict(parallel_tool_calls=1), dict(tool_choice='none')):
                self.rejected(client, dict(packet, **change))
            for limit in (0, True, 1.0):
                self.rejected(client, packet, limit)
            for tools in [[], packet['tools'][1:], packet['tools'] + [packet['tools'][0]],
                          packet['tools'] + [dict(type='web_search')]]:
                self.rejected(client, dict(packet, tools=tools))
        for change in (dict(max_completion_tokens=True), dict(max_completion_tokens=2048),
                       dict(reasoning_effort='max'), dict(thinking=dict(type='disabled')),
                       dict(stream_options=dict(include_usage=1)), dict(stream_options=dict(include_usage=True, x=1))):
            self.rejected('pi', dict(pi(), **change))
        for change in (dict(store=0), dict(instructions=[]), dict(include=['other']),
                       dict(reasoning=dict(effort='max')), dict(reasoning=dict(effort='high', summary='detailed')),
                       dict(previous_response_id='local-only'), dict(max_output_tokens=4096)):
            self.rejected('codex', dict(codex(), **change))

    def test_reject_non_text_or_misplaced_fields(self):
        for client, packet, history, content_type in [('pi', pi(), 'messages', 'text'),
                                                       ('codex', codex(), 'input', 'input_text')]:
            message = packet[history][1]
            for bad in ([], [dict(message, content=[dict(type='input_image', image_url='local-only')])],
                        [dict(message, content=[dict(type=content_type, text=42)])],
                        [dict(message, content=[dict(type=content_type, text='t', metadata={})])],
                        [dict(message, client_metadata={})], [dict(message, role='operator')]):
                self.rejected(client, dict(packet, **{history: bad}))
            packet['tools'][0]['unexpected'] = True
            self.rejected(client, packet)
        for item in (dict(type='reasoning', summary=[], encrypted_content='local-only'),
                     dict(type='function_call', call_id='c', name='message_user', arguments='{}'),
                     dict(type='function_call_output', call_id='c', output=[dict(type='file', file_id='x')])):
            self.rejected('codex', dict(codex(), input=[item]))
        pi_call = dict(type='function', id='c', function=dict(name='other', arguments='{}'))
        self.rejected('pi', dict(pi(), messages=[dict(role='assistant', content=None, tool_calls=[pi_call])]))

    def test_codex_dual_reasoning_only_returns_supported_plaintext(self):
        packet = codex()
        item = dict(type='reasoning', summary=[], encrypted_content='local-only',
                    content=[dict(type='reasoning_text', text='plain fixture')])
        packet['input'].append(item)
        expected = dict(item)
        del expected['encrypted_content']
        self.assertEqual(self.accepted('codex', packet)['input'][-1], expected)
        for change in (dict(content=None), dict(content=[]), dict(content=[dict(type='reasoning_text', text='')]),
                       dict(content='untyped'), dict(encrypted_content=[]), dict(encrypted_content=''),
                       dict(summary=[dict(type='summary_text', text='extra')]), dict(other=True)):
            self.rejected('codex', dict(packet, input=[dict(item, **change)]))

    def test_tool_definitions_are_closed(self):
        for change in (dict(strict=1), dict(parameters=[]), dict(description=None), dict(client_metadata={})):
            for client, packet in [('pi', pi()), ('codex', codex())]:
                tool = packet['tools'][0]
                tool.get('function', tool).update(change)
                self.rejected(client, packet)
        for change in (dict(name='bash'), dict(name='read')):
            packet = pi()
            packet['tools'][0]['function'].update(change)
            self.rejected('pi', packet)
        for extra in (dict(type='function', **fn('apply_patch')), dict(type='namespace', name='other'),
                      dict(type='custom', name='exec_command'), codex()['tools'][-1]):
            packet = codex()
            packet['tools'].append(extra)
            self.rejected('codex', packet)

    def test_transformed_body_cannot_exceed_wire_limit(self):
        packet = pi()
        packet.pop('stream_options')
        packet['messages'][0]['content'] += 'a' * (1048576 - len(wire(packet)))
        self.assertEqual(len(wire(packet)), 1048576)
        self.rejected('pi', packet)

    def test_raw_envelope(self):
        packet = wire(pi())
        for raw in (None, bytearray(packet), b'\xff', b'[]', b'{', b'[' * 5000,
                    b'{"model":"local-only",' + packet[1:], b'{"temperature":NaN}'):
            self.rejected('pi', raw)
        self.rejected('other', packet)
        self.rejected('pi', wire(codex()))
        full = packet.ljust(1048576)
        self.assertTrue(upstream('pi', full, max_tokens=4096))
        self.rejected('pi', full + b' ')


if __name__ == '__main__':
    unittest.main()
