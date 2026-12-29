"""No model, client, command or filesystem access."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import cli_scope, native_scope, streaming
from goal.journal import v
from goal.test_streaming import calls, result, encode
from goal.test_cli_request import pi, codex


def proposal(client, name, args, key='one'):
    text = args if type(args) is str else json.dumps(args)
    fn = dict(name=name, arguments=text)
    if client == 'pi':
        return dict(type='function', id=key, function=fn)
    if name == 'apply_patch':
        return dict(type='custom_tool_call', id='item_'+key, call_id=key, status='completed', name=name, input=text)
    return dict(type='function_call', id='item_'+key, call_id=key, status='completed', **fn)


def stream(client, items, *, patch=True):
    if client == 'pi':
        packet, protocol = calls(), 'chat'
        packet['choices'][0]['message']['tool_calls'] = items
    else:
        packet, protocol = result(), 'responses'
        packet['output'] = items
    wire = streaming.frames(protocol, encode(packet))
    request = pi() if client == 'pi' else codex()
    if client == 'codex' and patch:
        request['tools'].append(dict(type='custom', name='apply_patch', description='patch'))
    body = encode(request)
    return body, wire, dict(id='attempt-1', protocol=protocol, wire_sha256=v.sha(wire), client_sha256=v.sha(body))


class Scope(unittest.TestCase):
    def classify(self, client, name, args):
        batch = cli_scope.Batch(client, 'attempt-1', *stream(client, [proposal(client, name, args)]))
        raw = args.encode() if type(args) is str else v.canonical(args).encode()
        facts = batch.match('one', name, raw)
        self.assertEqual(facts['arguments_sha256'], v.sha(raw))
        self.assertNotIn('allowed', facts)
        self.assertTrue(batch.consumed)
        return facts['scope']

    def test_command_authority_is_shared_and_git_is_separate(self):
        for command in ('git status --short', 'go test ./...', 'python -m pytest tests',
                        'git add -- src/a src/b', 'git commit -m "Update parser"', 'git config --list',
                        'other test'):
            expected = native_scope.classify(b'bash', encode(dict(command=command, cwd='.')))
            self.assertEqual(self.classify('pi', 'bash', dict(command=command)), expected)
            self.assertEqual(self.classify('codex', 'exec_command', dict(cmd=command)), expected)
        self.assertEqual(self.classify('codex', 'exec_command', dict(cmd='git add -- x', workdir='/src')), 'git')
        for args in (dict(cmd='ls', workdir='/'), dict(cmd='ls', tty=True), dict(cmd='ls', shell='other'),
                     dict(cmd='ls', extra='ignored'), dict(cmd='ls', yield_time_ms=True)):
            self.assertEqual(self.classify('codex', 'exec_command', args), 'deny')
        self.assertEqual(self.classify('codex', 'write_stdin', dict(session_id=1, chars='x')), 'deny')
        self.assertEqual(self.classify('pi', 'bash', dict(command='ls', timeout=121)), 'deny')

    def test_file_scopes_do_not_reinterpret_line_offsets_as_byte_counts(self):
        for name, args in [('read', dict(offset=1, limit=2)), ('write', dict(content='hi')),
                           ('edit', dict(edits=[dict(oldText='old', newText='new')]))]:
            self.assertEqual(self.classify('pi', name, dict(path='src/x', **args)),
                             'read' if name == 'read' else 'write')
            for path in ('/src/x', '~/.config', '.git/index', 'a/../b', 'file:///src/x', '@x'):
                self.assertEqual(self.classify('pi', name, dict(path=path, **args)), 'deny')
        self.assertEqual(self.classify('pi', 'edit', dict(path='x', edits=[])), 'deny')
        self.assertEqual(self.classify('pi', 'read', dict(path='x', offset=True)), 'deny')

    def test_patch_requires_review_of_every_literal_target(self):
        start = '*** Begin Patch\n*** Add File: src/a\n+test\n'
        end = '*** End Patch\n'
        valid = start+'*** Update File: src/b\n@@\n-old\n+new\n'+end
        self.assertEqual(self.classify('codex', 'apply_patch', valid), 'write')
        for change in ('*** Add File: ../x', '*** Update File: .git/config',
                       '*** Move to: src/b', '*** Delete File: secret', '*** Add File: src/a'):
            self.assertEqual(self.classify('codex', 'apply_patch', start+change+'\n+x\n'+end), 'deny')
        with self.assertRaises(ValueError):
            self.classify('pi', 'apply_patch', '{}')
        with self.assertRaises(ValueError):
            cli_scope.Batch('codex', 'attempt-1',
                            *stream('codex', [proposal('codex', 'apply_patch', valid)], patch=False))

    def test_codex_hook_does_not_discard_constraints_missing_from_command_projection(self):
        def invoke(batch, **change):
            event = dict(hook_event_name='PreToolUse', cwd='/src', tool_name='Bash',
                         model='deepseek-flash', tool_use_id='one', tool_input={'command':'ls'})
            return batch.callback(encode(dict(event, **change)))

        def make():
            args = dict(cmd='ls', tty=True)
            return cli_scope.Batch('codex', 'attempt-1', *stream('codex', [proposal('codex', 'exec_command', args)]))

        key, name, raw, facts = invoke(make())
        self.assertEqual((key, name, v.parse(raw), facts['scope']), ('one', 'exec_command', dict(cmd='ls', tty=True), 'deny'))
        for altered in [dict(tool_use_id='other'),dict(tool_name='apply_patch'),dict(tool_input=dict(command='pwd')),
                        dict(model='other'), dict(hook_event_name='PostToolUse'), dict(cwd='/tmp'),
                        dict(parent_tool_use_id='outer'), dict(tool_target_is_remote=True), dict(review_only=True),
                        dict(agent_id='extra'), dict(tool_input=dict(command='ls', another=True))]:
            batch = make()
            with self.assertRaises(ValueError):
                invoke(batch, **altered)
            with self.assertRaises(ValueError):
                invoke(batch)

        text = '*** Begin Patch\n*** Add File: a\n+x\n*** End Patch'
        def patch():
            return cli_scope.Batch('codex', 'attempt-1',
                                   *stream('codex', [proposal('codex', 'apply_patch', text)]))

        options = dict(tool_name='apply_patch', tool_input=dict(command=text))
        with self.assertRaises(ValueError):
            invoke(patch(), **options)
        self.assertEqual(invoke(patch(), **options, tool_target_is_remote=False)[3]['scope'], 'write')
        with self.assertRaises(ValueError):
            invoke(patch(), tool_name='apply_patch', tool_input=dict(command=text+'\n'), tool_target_is_remote=False)

    def test_pi_event_requires_original_input_and_excludes_nested_calls(self):
        def make():
            return cli_scope.Batch('pi', 'attempt-1', *stream('pi', [proposal('pi', 'read', dict(path='a'))]))

        event = dict(type='tool_call', toolName='read', input=dict(path='a'), toolCallId='one')
        raw = encode(event)
        matched = make().callback(raw)
        self.assertEqual(matched[3]['callback_sha256'], v.sha(raw))
        for bad in [dict(type='tool_result'), dict(input=dict(path='b')), dict(parentToolCallId='caller')]:
            with self.assertRaises(ValueError):
                make().callback(encode(dict(event, **bad)))

    def test_feedback_must_follow_the_exact_action_and_consumption_is_final(self):
        for client, name, args in [('pi', 'read', dict(path='x')), ('codex', 'exec_command', dict(cmd='ls'))]:
            call = proposal(client, name, args)
            evidence = {'one': v.object_digest('value')}
            def pending():
                return cli_scope.Batch(client, 'attempt-1', *stream(client, [call]))

            if client == 'pi':
                items = [dict(role='assistant', content=None, tool_calls=[call]),
                         dict(role='tool', tool_call_id='one', content='value')]
                key = 'messages'
            else:
                items = [call, dict(type='function_call_output', call_id='one', output='value')]
                key = 'input'
            body = encode({key: items})
            batch = pending()
            with self.assertRaises(ValueError):
                batch.check_feedback(body, evidence)
            for rows, outputs in [(items, {}), (items, {'one': v.object_digest('altered')}),
                                  (items[:1], evidence), (items[::-1], evidence),
                                  (items+items[-1:], evidence), (items[-1:], evidence)]:
                batch = pending()
                batch.match('one', name, encode(args))
                with self.assertRaises(ValueError):
                    batch.check_feedback(encode({key: rows}), outputs)
                with self.assertRaises(ValueError):
                    batch.check_feedback(body, evidence)
            batch = pending()
            batch.match('one', name, encode(args))
            batch.check_feedback(body, evidence)
            with self.assertRaises(ValueError):
                batch.check_feedback(body, evidence)

    def test_only_one_matching_call_and_wrong_reply_or_action_closes_the_batch(self):
        for client, name, args in [('pi', 'bash', dict(command='ls')), ('codex', 'exec_command', dict(cmd='ls'))]:
            body, wire, receipt = stream(client, [proposal(client, name, args, k) for k in ('a', 'b')])
            for bad in (dict(id='other'), dict(client_sha256='0'*64), dict(wire_sha256='0'*64), dict(protocol='unknown')):
                with self.assertRaises(ValueError):
                    cli_scope.Batch(client, 'attempt-1', body, wire, dict(receipt, **bad))
            def fresh():
                return cli_scope.Batch(client, 'attempt-1', body, wire, receipt)

            batch = fresh()
            self.assertEqual(batch.match('b', name, encode(args))['action'], 2)
            self.assertFalse(batch.consumed)
            self.assertEqual(batch.match('a', name, encode(args))['action'], 1)
            self.assertTrue(batch.consumed)
            with self.assertRaises(ValueError):
                batch.match('a', name, encode(args))
            for wrong in (('a', name, b'{}'), ('a', name, b'{"a":1,"a":2}'),
                          ('x', name, encode(args)), ('b', 'other', encode(args))):
                batch = fresh()
                with self.assertRaises(ValueError):
                    batch.match(*wrong)
                with self.assertRaises(ValueError):
                    batch.match('a', name, encode(args))
                self.assertFalse(batch.consumed)


if __name__ == '__main__':
    unittest.main()
