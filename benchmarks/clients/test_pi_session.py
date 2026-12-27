"""The Pi guest boundary in memory. No host program, project, account or connection."""
import hashlib
import json
import unittest
from unittest.mock import Mock
import pi_session as session


def raw(data):
    return json.dumps(data, separators=(',', ':')).encode()


class Operations(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.controller.post.return_value = b'sse'
        self.project = Mock()
        self.project.run.return_value = (2, b'out')
        self.project.revision.return_value = 'f'*64
        self.peer = session.Pi(self.controller, self.project)
        self.peer.post(b'body')

    def allow(self, name, mode, **args):
        self.controller.vote.return_value = mode
        event = raw(dict(type='tool_call', toolCallId='key', toolName=name, input=args))
        self.assertEqual(self.peer.handle(event), dict(mode=mode.decode()))
        self.controller.vote.assert_called_once_with(event)

    def invoke(self, op, **fields):
        return self.peer.handle(raw(dict(type=op, id='key', **fields)))

    def test_only_the_authorized_script_and_git_route_are_dispatched(self):
        self.allow('bash', b'git', command='git add README')
        self.assertEqual(self.invoke('exec'), dict(status=2, data='b3V0'))
        self.project.run.assert_called_once_with('git add README', 120000, delivery=True)
        with self.assertRaises(ValueError):
            self.invoke('exec')
        with self.assertRaises(ValueError):
            self.peer.post(b'bad')
        self.project.run.assert_called_once()
        self.controller.post.assert_called_once_with(b'body', {})

    def test_no_script_in_operation_and_no_repeat_on_uncertain_effect(self):
        self.allow('bash', b'execute', command='git status')
        with self.assertRaises(ValueError):
            self.invoke('exec', command='other')
        self.project.run.assert_not_called()

    def test_error_during_execution_is_terminal(self):
        self.allow('bash', b'execute', command='git status')
        self.project.run.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.invoke('exec')
        with self.assertRaises(ValueError):
            self.invoke('exec')
        self.project.run.assert_called_once()

    def test_denied_action_and_matching_text_feedback(self):
        self.allow('read', b'deny', path='a')
        self.invoke('observed', content=['permission denied'], error=True)
        self.assertEqual(self.peer.post(b'next'), b'sse')
        proof = hashlib.sha256(raw('permission denied')).hexdigest()
        self.controller.post.assert_called_with(b'next', {'key': proof})
        self.assertFalse(self.project.mock_calls)
        with self.assertRaises(ValueError):
            self.invoke('access')

    def test_unapproved_write_and_changed_text_cannot_reach_files(self):
        self.allow('write', b'write', path='one', content='intended')
        with self.assertRaises(ValueError):
            self.invoke('writeFile', content='changed')
        self.project.file.assert_not_called()

    def test_file_operations_are_bound_to_the_original_target(self):
        self.allow('edit', b'write', path='one', edits=[dict(oldText='abc', newText='ABC')])
        self.project.file.side_effect = [dict(ok=True), dict(data='YWJj'), dict(ok=True)]
        self.invoke('access')
        self.assertEqual(self.invoke('readFile'), dict(data='YWJj'))
        self.invoke('writeFile', content='ABC')
        self.project.file.assert_called_with('writeFile', 'one', 'ABC')
        self.invoke('observed', content=['changed'], error=False)
        self.assertEqual(self.project.revision.call_count, 2)
        self.peer.post(b'next')
        self.assertEqual(len(self.peer.actions), 1)
        with self.assertRaises(ValueError):
            self.invoke('writeFile', content='ABC')

    def test_unconfirmed_result_cannot_advance(self):
        self.allow('bash', b'execute', command='ls')
        with self.assertRaises(ValueError):
            self.peer.post(b'next')
        self.controller.post.assert_called_once()


if __name__ == '__main__':
    unittest.main()
