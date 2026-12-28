"""No real hooks, CLI, filesystem mounts or credentials."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_job as job
import guest

DEFINITION = Path(__file__).with_name('codex_hooks.json').read_bytes()


class Job(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.version = self.enterContext(patch.object(guest.subprocess, 'check_output',
                                                      return_value='codex-cli 0.180.0\n'))

    def command(self, port=1455, text=b'--help', definition=DEFINITION):
        return job.command(self.root, f'http://127.0.0.1:{port}', text, definition)

    def test_effective_config_and_unchanged_client(self):
        env, cmd, digest = self.command()
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        self.addCleanup(sys.path.pop, 0)
        from goal import cli_identity
        self.assertEqual(digest, cli_identity.CONFIG['Codex'])
        self.assertEqual(cmd[4:6], ['codex', '/clients/codex/bin/codex'])
        self.assertEqual(cmd[-2:], ['--', '--help'])
        self.assertEqual(cmd[cmd.index('--sandbox')+1], 'workspace-write')
        self.assertEqual(env['CODEX_HOME'], str(self.root))
        self.assertFalse(any('KEY' in name for name in env))
        settings = (self.root/'config.toml').read_text()
        for option in ('stream_max_retries = 0', 'request_max_retries = 0', 'model_reasoning_effort = "high"',
                       'http://127.0.0.1:1455', 'stream_idle_timeout_ms = 10800000'):
            self.assertIn(option, settings)
        import tomllib
        self.assertIs(tomllib.loads(settings)['features'].get('shell_snapshot'), False)
        self.assertEqual(self.command(2184, b'other')[-1], digest)

    def test_changed_hook_or_version_rejected(self):
        for token in (b'PreToolUse', b'PostToolUse', b'exec /codex-hook', b'Bash', b'600'):
            with self.assertRaises(ValueError):
                self.command(definition=DEFINITION.replace(token, token+b'x', 1))
        self.version.return_value = 'codex-cli preview'
        with self.assertRaises(ValueError):
            self.command()

    def test_missing_action_or_unobserved_result_blocks_success(self):
        state = Mock(ready=True, turn=2, actions=[], pending={}, patch=None, completed={})
        self.assertEqual(job.terminal(state, 2, 0, False, 70)['counts'], [2, 0, 0])
        for name, value in [('pending', {'missing': 1}), ('completed', {'n': 1}), ('turn', 3), ('patch', 'x')]:
            with patch.object(state, name, value), self.assertRaises(ValueError):
                job.terminal(state, 2, 0, False, 70)


if __name__ == '__main__':
    unittest.main()
