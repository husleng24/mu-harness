"""Only simulated files and credentials. Never invoke a shell."""
from io import BytesIO, StringIO
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import joint_shell as bridge


COMMAND = 'read approved observation'
TOKEN = b'0123456789abcdef' * 2 + b'\n'
MU = ['--noprofile', '--norc', '-o', 'pipefail', '-c', '--']


class JointShell(unittest.TestCase):
    def setUp(self):
        self.uid = 1000
        self.command = COMMAND.encode()
        self.status = b'Name:\tpython3\nNoNewPrivs:\t1\n'
        self.info = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o444)
        self.stdout = BytesIO()
        self.stderr = StringIO()
        self.start(patch.object(bridge.sys, 'stderr', self.stderr))
        self.start(patch.object(bridge.sys, 'stdout', SimpleNamespace(buffer=self.stdout)))
        self.start(patch('builtins.open', side_effect=self.open))
        self.start(patch.object(bridge.os, 'fstat', return_value=self.info))
        self.start(patch.object(bridge.os, 'getuid', side_effect=lambda: self.uid))
        self.euid = self.start(patch.object(bridge.os, 'geteuid', side_effect=lambda: self.uid))
        self.cwd = self.start(patch.object(bridge.os, 'getcwd', return_value='/src'))
        self.observation = Mock()
        self.read_info = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o440, st_gid=self.uid, st_size=33)
        bridge.os.fstat.side_effect = lambda fd: self.info if fd == 7 else self.read_info

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def open(self, path, mode, **kwargs):
        self.assertEqual(mode, 'rb')
        if path == '/proc/self/status':
            return BytesIO(self.status)
        if path == '/run/project-observation':
            stream = self.observation()
            stream.fileno = lambda: 8
            return stream
        self.assertEqual(path, '/joint-command')
        stream = BytesIO(self.command)
        stream.fileno = lambda: 7
        return stream

    def test_clients_read_only_their_own_checked_observation(self):
        for uid, flags in [(1000, MU), (1005, MU), (1003, ['-c']), (1004, ['-lc'])]:
            with self.subTest(uid=uid):
                self.uid = uid
                self.read_info.st_gid = uid
                self.observation.return_value = BytesIO(TOKEN)
                self.assertEqual(bridge.main(flags + [COMMAND]), 0)
                self.assertEqual(self.stdout.getvalue(), TOKEN)
                self.stdout.seek(0)
                self.stdout.truncate()

    def test_only_the_complete_approved_command_is_accepted(self):
        for args in [[], ['-c'], [COMMAND], ['-x', '-c', COMMAND], ['-c', COMMAND, 'extra'],
                     ['-lc', 'prefix '+COMMAND], MU+[COMMAND+' '], MU+[COMMAND+'\n'],
                     MU+[COMMAND+'; echo extra'], ['-c', 'wrong', COMMAND]]:
            with self.subTest(args=args):
                self.assertNotEqual(bridge.main(args), 0)
        for command in ['', COMMAND+'\n', COMMAND+'\r', COMMAND+'\nother']:
            self.command = command.encode()
            self.assertNotEqual(bridge.main(['-c', command]), 0)
        self.observation.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), b'')

    def test_identity_location_and_command_file_are_required(self):
        args = MU + [COMMAND]
        for uid in (0, 1001, 1002, 65534):
            self.uid = uid
            self.assertNotEqual(bridge.main(args), 0)
        self.uid = 1004
        self.euid.side_effect = lambda: 0
        self.assertNotEqual(bridge.main(args), 0)
        self.euid.side_effect = lambda: self.uid
        self.cwd.return_value = '/src/other'
        self.assertNotEqual(bridge.main(args), 0)
        self.cwd.return_value = '/src'
        for self.info.st_uid, self.info.st_mode in [(1004, stat.S_IFREG | 0o444), (0, stat.S_IFREG | 0o644),
                                                     (0, stat.S_IFIFO | 0o444)]:
            self.assertNotEqual(bridge.main(args), 0)
        self.info.st_mode = stat.S_IFREG | 0o444
        for status in [b'', b'NoNewPrivs:\t0\n', b'NoNewPrivs:\t11\n']:
            self.status = status
            self.assertNotEqual(bridge.main(args), 0)
        self.observation.assert_not_called()

    def test_namespaced_owner_does_not_change_the_exact_command(self):
        self.uid = 1004
        self.info.st_uid = 65534
        self.assertFalse(bridge.admitted(['-lc', COMMAND+' ']))
        self.assertTrue(bridge.admitted(['-lc', COMMAND]))
        self.observation.assert_not_called()

    def test_never_release_a_partial_invalid_or_extra_reply(self):
        for raw in [b'', TOKEN[:-1], TOKEN.upper(), b'g'+TOKEN[1:], TOKEN+b'x', TOKEN+b'\n']:
            with self.subTest(raw=raw):
                self.observation.return_value = BytesIO(raw)
                self.assertNotEqual(bridge.main(MU+[COMMAND]), 0)
                self.assertEqual(self.stdout.getvalue(), b'')

    def test_wrong_owner_group_size_or_mode_fails_before_read(self):
        for key, value in [('st_gid', 1004), ('st_uid', 1000), ('st_size', 34), ('st_mode', 0o100444),
                           ('st_mode', 0o100640), ('st_mode', stat.S_IFIFO | 0o440)]:
            with self.subTest(key=key), patch.object(self.read_info, key, value):
                self.observation.return_value = BytesIO(TOKEN)
                self.assertNotEqual(bridge.main(MU+[COMMAND]), 0)
                self.assertEqual(self.stdout.getvalue(), b'')

    def test_diagnostics_never_print_request_or_exception(self):
        for args, expected in [(['-x', 'arbitrary'], 'flags'), (['-lc', 'arbitrary'], 'command')]:
            self.stderr.seek(0)
            self.stderr.truncate()
            self.assertEqual(bridge.main(args), 1)
            self.assertEqual(self.stderr.getvalue(), 'proof_'+expected+'\n')
        self.observation.assert_not_called()

    def test_denied_read_never_runs_a_fallback(self):
        self.observation.side_effect = PermissionError('arbitrary')
        self.assertNotEqual(bridge.main(['-lc', COMMAND]), 0)
        self.assertEqual(self.stderr.getvalue(), 'proof_read_denied\n')
        self.observation.assert_called_once()
        self.assertEqual(self.stdout.getvalue(), b'')


if __name__ == '__main__':
    unittest.main()
