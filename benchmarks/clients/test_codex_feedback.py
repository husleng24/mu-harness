"""Synthetic client receipts only. No project shell, provider, or client account."""
import hashlib
import json
import unittest

import codex_feedback as cf


def body(data):
    return json.dumps(data, separators=(',', ':')).encode()


class Completed(unittest.TestCase):
    def setUp(self):
        common = dict(cwd='/src', model='deepseek-flash', tool_use_id='n', tool_name='Bash',
                      tool_input={'command': 'fake-test'}, session_id='s', turn_id='t')
        self.pre = dict(common, hook_event_name='PreToolUse')
        self.post = dict(common, hook_event_name='PostToolUse', tool_response='μ\n')
        self.text = ('Chunk ID: 1a730d\nWall time: 0.1234 seconds\nProcess exited with code 2\n'
                     'Original token count: 2\nOutput:\nμ\n')

    def item(self, status=2):
        return cf.completed(self.pre, body(self.post), status)

    def test_denial_is_not_a_shell_exit_or_patch_success(self):
        message = 'Command blocked by PreToolUse hook: permission denied'
        for tool, kind in [('Bash', 'function_call_output'), ('apply_patch', 'custom_tool_call_output')]:
            event = dict(self.pre, tool_name=tool, tool_target_is_remote=False)
            effect = cf.denied(event)
            result = dict(type=kind, call_id='n', output=message)
            observed = cf.observations(body({'input': [result]}), [effect])
            self.assertEqual(observed, {'n': hashlib.sha256(body(message)).hexdigest()})
            for changed in [dict(result, output=self.text), dict(result, output=message+'.'),
                            dict(result, call_id='other'), dict(result, type='custom_tool_call_output'
                            if kind == 'function_call_output' else 'function_call_output')]:
                with self.assertRaises(ValueError):
                    cf.observations(body({'input': [changed]}), [effect])
        for bad in (self.post, dict(self.pre, tool_target_is_remote=True), dict(self.pre, review_only=True),
                    dict(self.pre, parent_tool_use_id='x'), dict(self.pre, tool_name='apply_patch'),
                    dict(self.pre, session_id=''), dict(self.pre, tool_input={'script': 'x'})):
            with self.assertRaises(ValueError):
                cf.denied(bad)

    def test_native_headers_not_required_in_the_hook(self):
        self.assertEqual(self.item().digest(self.text), hashlib.sha256(body(self.text)).hexdigest())
        bare = 'Wall time: 0.0000 seconds\nProcess exited with code 2\nOutput:\nμ\n'
        self.assertEqual(self.item().digest(bare), hashlib.sha256(body(bare)).hexdigest())

    def test_patch_requires_exact_content(self):
        for event in (self.pre, self.post):
            event.update(tool_name='apply_patch', tool_target_is_remote=False)
        self.assertEqual(self.item(None).digest('μ\n'), hashlib.sha256(body('μ\n')).hexdigest())
        with self.assertRaises(ValueError):
            self.item(None).digest(self.text)

    def test_wrong_status_header_or_output_cannot_be_confirmed(self):
        for old, new in [('code 2', 'code 0'), ('μ\n', 'μ'), ('μ', 'other'), ('0.1234', '-1'),
                         ('Process exited with code 2', 'Process running with session ID 123'),
                         ('Output:', 'Output:\nextra'), ('Chunk ID:', 'unverified')]:
            with self.subTest(field=old), self.assertRaises(ValueError):
                self.item().digest(self.text.replace(old, new))

    def test_reconcile_only_one_occurrence_with_the_right_output_kind(self):
        entry = dict(type='function_call_output', call_id='n', output=self.text)
        prior = dict(entry, call_id='prior')
        self.assertEqual(cf.observations(body(dict(input=[prior, entry])), [self.item()]),
                         {'n': self.item().digest(self.text)})
        for entries in ([prior], [entry, entry], [dict(entry, type='custom_tool_call_output')],
                        [dict(entry, output='truncated')]):
            with self.assertRaises(ValueError):
                cf.observations(body(dict(input=entries)), [self.item()])
        with self.assertRaises(ValueError):
            cf.observations(body(dict(input=[entry])), [self.item(), self.item()])

    def test_no_identity_drift_or_nested_effects(self):
        for key, value in [('tool_use_id', 'other'), ('tool_name', 'apply_patch'), ('turn_id', 'b'),
                           ('session_id', 'b'), ('tool_input', {'command': 'changed'}),
                           ('cwd', '/other'), ('tool_target_is_remote', True),
                           ('parent_tool_use_id', 'nested'), ('hook_event_name', 'PreToolUse')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                cf.completed(self.pre, body(dict(self.post, **{key:value})), 2)
        with self.assertRaises(ValueError):
            self.item(None)
        with self.assertRaises(ValueError):
            self.item(False)


if __name__ == '__main__':
    unittest.main()
