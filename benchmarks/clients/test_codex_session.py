"""Correlate approved synthetic hooks and execution receipts without running any shell."""
import json
import unittest
from unittest.mock import Mock

import codex_session as cs


def event(key='one', command='ls', patch=False, output=None):
    value = dict(hook_event_name='PreToolUse', session_id='s', turn_id='t', cwd='/src',
                 model='deepseek-flash', tool_use_id=key, tool_input=dict(command=command),
                 tool_name='apply_patch' if patch else 'Bash', tool_target_is_remote=False)
    if output is not None:
        value.update(hook_event_name='PostToolUse', tool_response=output)
    return json.dumps(value).encode()


def body(*outputs):
    return json.dumps(dict(input=[dict(type='custom_tool_call_output' if patch else 'function_call_output',
                                      call_id=key, output=text) for key, text, patch in outputs])).encode()


class Session(unittest.TestCase):
    def setUp(self):
        self.console, self.project = Mock(), Mock()
        self.console.post.return_value = b'wire'
        self.console.vote.return_value = b'execute'
        self.project.revision.return_value = '0'*64
        self.project.run.return_value = 2, b'no'
        self.expect = Mock()
        self.client = cs.Codex(self.console, self.project, self.expect)
        self.client.post(body())

    def test_out_of_order_commands_join_by_original_id_and_literal_script(self):
        self.assertTrue(self.client.hook(event()))
        self.console.vote.return_value = b'git'
        other = dict(key='two', command='git add file')
        self.assertTrue(self.client.hook(event(**other)))
        self.assertEqual([x.args[0] for x in self.expect.call_args_list], ['ls', 'git add file'])
        self.assertEqual(self.client.shell('git add file'), (2, b'no'))
        self.project.run.assert_called_once_with('git add file', 120000, delivery=True)
        self.assertEqual(self.client.shell('ls'), (2, b'no'))
        self.project.run.assert_called_with('ls', 120000, delivery=False)
        self.client.hook(event(output='one'))
        self.client.hook(event(**other, output='two'))
        prefix = 'Wall time: 0.0001 seconds\nProcess exited with code 2\nOutput:\n'
        request = body(('one', prefix+'one', False), ('two', prefix+'two', False))
        self.client.post(request)
        self.assertEqual(set(self.console.post.call_args.args[1]), {'one', 'two'})
        self.assertEqual([row['order'] for row in self.client.actions], [2, 1])
        self.assertEqual(self.console.vote.call_count, 2)

    def test_wrong_script_stops_before_execution_and_correct_script_cannot_retry(self):
        self.client.hook(event())
        for script in ('ls x', 'ls'):
            with self.assertRaises(ValueError):
                self.client.shell(script)
        self.project.run.assert_not_called()

    def test_ambiguous_identical_pre_calls_have_no_dispatch(self):
        self.client.hook(event())
        with self.assertRaises(ValueError):
            self.client.hook(event(key='two'))
        self.project.run.assert_not_called()

    def test_denial_has_no_command_or_patch(self):
        self.console.vote.return_value = b'deny'
        self.assertFalse(self.client.hook(event()))
        self.client.post(body(('one', 'Command blocked by PreToolUse hook: permission denied', False)))
        self.assertEqual(self.project.mock_calls, [])
        self.expect.assert_not_called()
        with self.assertRaises(ValueError):
            self.client.shell('ls')

    def test_patch_has_separate_guard_and_explicit_terminal_callback(self):
        self.console.vote.return_value = b'write'
        self.client.hook(event(patch=True, command='patch'))
        self.project.begin_patch.assert_called_once_with('patch')
        self.client.hook(event(patch=True, command='patch', output='applied'))
        self.project.finish_patch.assert_called_once_with()
        self.project.run.assert_not_called()
        self.client.post(body(('one', 'applied', True)))
        self.assertEqual(self.client.actions[0]['after_sha256'], '0'*64)

    def test_receipt_unavailable_does_not_allow_the_action(self):
        self.expect.side_effect = OSError
        with self.assertRaises(OSError):
            self.client.hook(event())
        with self.assertRaises(ValueError):
            self.client.shell('ls')
        self.project.run.assert_not_called()

    def test_unfinished_patch_blocks_further_work(self):
        self.console.vote.return_value = b'write'
        self.client.hook(event(patch=True))
        with self.assertRaises(ValueError):
            self.client.hook(event(key='two'))
        with self.assertRaises(ValueError):
            self.client.post(body())
        self.assertEqual(self.console.post.call_count, 1)

    def test_no_post_callback_before_command_or_unknown_exit(self):
        self.client.hook(event())
        with self.assertRaises(ValueError):
            self.client.hook(event(output='ok'))
        self.project.run.assert_not_called()

    def test_lost_result_cannot_authorize_again(self):
        self.client.hook(event())
        self.project.run.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.client.shell('ls')
        with self.assertRaises(ValueError):
            self.client.shell('ls')
        self.project.run.assert_called_once()

    def test_next_model_request_requires_feedback(self):
        self.client.hook(event())
        self.client.shell('ls')
        with self.assertRaises(ValueError):
            self.client.post(body())
        self.assertEqual(self.console.post.call_count, 1)


if __name__ == '__main__':
    unittest.main()
