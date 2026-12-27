"""Unprivileged checks of launch records and bounded terminal facts."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import guest
import pi_job
import pi_session
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import preflight
import cli_receipt


class PiJob(unittest.TestCase):
    def test_image_never_selects_a_different_client_or_empty_task(self):
        self.assertEqual(preflight.assignment(b'pi\nprompt', True), b'pi')
        self.assertEqual(preflight.assignment(b'codex\nprompt', True), b'codex')
        self.assertEqual(preflight.assignment(b'mu-b\nprompt', False), b'mu-b')
        for name, cli in ((b'mu-a', True), (b'pi', False), (b'unknown', True)):
            with self.assertRaises(ValueError):
                preflight.assignment(name+b'\nprompt', cli)
        for task in (b'pi', b'pi\n', b'pi\na\0b', b'pi\n\xff', b'pi\n'+b'x'*16385):
            with self.assertRaises(ValueError):
                preflight.assignment(task, True)
        with self.assertRaises(ValueError):
            preflight.run(None, None, None, 'x86_64-kvm', cli=True)
        self.assertTrue(all((preflight.HERE/name).is_file() for name in preflight.CLI_MODULES))
        self.assertEqual(len(set(preflight.CLI_MODULES)), len(preflight.CLI_MODULES))

    def settings(self, url, path, task=b'--flag', fd=7):
        with patch.object(guest.subprocess, 'check_output', return_value='1.12.0\n'):
            return pi_job.command(Path(path), url, task, fd, 393216)

    def test_normalized_config_binds_tools_and_extension_but_not_prompt_or_fd(self):
        with tempfile.TemporaryDirectory() as home:
            env, cmd, config = self.settings('http://127.0.0.1:2222', home)
            other = self.settings('http://127.0.0.1:3333', home, b'other', 12)
            self.assertEqual(config, other[-1])
            from goal import cli_identity
            self.assertEqual(config, cli_identity.CONFIG['Pi'])
            self.assertEqual(cmd[-2:], ['--', '--flag'])
            self.assertEqual(cmd[:5], ['/usr/bin/setpriv', '--nnp', '/job', 'launch', 'pi'])
            self.assertIn('--no-builtin-tools', cmd)
            self.assertIn('--no-extensions', cmd)
            self.assertEqual(cmd[cmd.index('--extension')+1], '/pi_extension.mjs')
            self.assertEqual(cmd[cmd.index('--tools')+1], 'read,write,edit,bash')
            self.assertEqual(env['MU_PI_FD'], '7')
            self.assertNotIn('MU_DEEPSEEK_API_KEY', env)
            provider = json.loads((Path(home)/'models.json').read_text())['providers']['fixture']
            self.assertEqual(provider['baseUrl'], 'http://127.0.0.1:3333/v1')
            self.assertEqual(provider['models'], [dict(id=guest.MODEL, reasoning=True,
                                                       contextWindow=1048576, maxTokens=393216)])

    def test_launch_fails_on_different_identity_or_ambiguous_task(self):
        with tempfile.TemporaryDirectory() as home:
            with patch.object(guest.subprocess, 'check_output', return_value='2.0\n'):
                with self.assertRaises(ValueError):
                    pi_job.command(Path(home), 'http://127.0.0.1:2222', b'a', 7, 393216)
            with self.assertRaises(ValueError):
                pi_job.command(Path(home), 'http://127.0.0.1:2222', b'a', 7, 4096)
            for task, fd in ((b'', 7), (b'a\0b', 7), (b'a', 2), (b'x'*16385, 7)):
                with self.assertRaises(ValueError):
                    self.settings('http://127.0.0.1:2222', home, task, fd)

    def test_missing_installation_or_incomplete_callbacks_cannot_close_cleanly(self):
        session = pi_session.Pi(Mock(), Mock())
        session.turn = 1
        for name, value in [('active', {}), ('ready', False), ('observed', {'k': 'f'*64})]:
            with patch.object(session, name, value), self.assertRaises(ValueError):
                pi_job.terminal(session, 1, 0, False)
        with self.assertRaises(ValueError):
            pi_job.terminal(session, 2, 0, False)
        with self.assertRaises(ValueError):
            pi_job.terminal(session, 1, 0, True)

    def test_full_command_receipts_fit_runner_envelope(self):
        console = Mock()
        console.vote.return_value = b'execute'
        project = Mock()
        project.run.return_value = (100, b'X'*131072)
        project.revision.return_value = 'a'*64
        session = pi_session.Pi(console, project)

        def send(**event):
            session.handle(json.dumps(event).encode())

        for turn in range(70):
            session.post(b'request')
            for i in range(8):
                k = f'{turn}-{i}'
                send(type='tool_call', toolCallId=k, toolName='bash', input={'command': 'true'})
                send(type='exec', id=k)
                send(type='observed', id=k, error=True, content=['failed'])
        end = pi_job.terminal(session, 70, 1, True)
        self.assertEqual(end['counts'], [70, 560, 0])
        self.assertEqual(len(end['actions']), 560)
        self.assertLess(len(guest.compact(end)), 245760)
        self.assertTrue(end['blocked'])
        self.assertFalse(cli_receipt.check('pi', end))
        for index, field, value in ((0, 8, 'b'*64), (1, 1, end['actions'][0][1]), (8, 0, 1)):
            altered = [row.copy() for row in end['actions']]
            altered[index][field] = value
            with self.assertRaises(ValueError):
                cli_receipt.check('pi', dict(end, actions=altered))


if __name__ == '__main__':
    unittest.main()
