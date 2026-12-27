"""Only simulated files, credentials and socket operations. Never invoke a shell."""
from io import BytesIO, StringIO
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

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
        self.clock = self.start(patch.object(bridge.time, 'monotonic', return_value=0))
        self.socket = self.start(patch.object(bridge.socket, 'socket'))
        self.peer = self.socket.return_value.__enter__.return_value

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def open(self, path, mode, **kwargs):
        self.assertEqual(mode, 'rb')
        if path == '/proc/self/status':
            return BytesIO(self.status)
        self.assertEqual(path, '/joint-command')
        stream = BytesIO(self.command)
        stream.fileno = lambda: 7
        return stream

    def test_clients_send_one_byte_and_wait_for_eof(self):
        for uid, flags in [(1000, MU), (1005, MU), (1003, ['-c']), (1004, ['-lc'])]:
            with self.subTest(uid=uid):
                self.uid = uid
                self.socket.reset_mock()
                self.peer.recv.side_effect = [TOKEN[:8], TOKEN[8:], b'']
                self.assertEqual(bridge.main(flags + [COMMAND]), 0)
                self.socket.assert_called_once_with(bridge.socket.AF_UNIX, bridge.socket.SOCK_STREAM)
                operations = [c for c in self.peer.method_calls if c[0] != 'settimeout']
                self.assertEqual(operations, [call.connect('/run/proof.sock'), call.sendall(b'P'),
                                 call.shutdown(bridge.socket.SHUT_WR), call.recv(34), call.recv(26), call.recv(1)])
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
        self.socket.assert_not_called()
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
        self.socket.assert_not_called()

    def test_namespaced_owner_does_not_change_the_exact_command(self):
        self.uid = 1004
        self.info.st_uid = 65534
        self.assertFalse(bridge.admitted(['-lc', COMMAND+' ']))
        self.assertTrue(bridge.admitted(['-lc', COMMAND]))
        self.socket.assert_not_called()

    def test_never_release_a_partial_invalid_or_extra_reply(self):
        for chunks in [[b''], [TOKEN[:-1], b''], [TOKEN.upper(), b''], [b'g'+TOKEN[1:], b''],
                       [TOKEN, b'x'], [TOKEN+b'\n'], [TOKEN, TimeoutError()], [ConnectionResetError()]]:
            with self.subTest(chunks=chunks):
                self.peer.recv.side_effect = chunks
                self.assertNotEqual(bridge.main(MU+[COMMAND]), 0)
                self.assertEqual(self.stdout.getvalue(), b'')

    def test_fragments_do_not_reset_the_deadline(self):
        def receive(size):
            self.clock.return_value += 6
            return b'a'
        self.peer.recv.side_effect = receive
        self.assertNotEqual(bridge.main(MU+[COMMAND]), 0)
        self.assertEqual(self.peer.recv.call_count, 3)
        self.assertEqual(self.peer.settimeout.call_args_list[-3:], [call(15), call(9), call(3)])
        self.assertEqual(self.stdout.getvalue(), b'')

    def test_diagnostics_never_print_request_or_exception(self):
        for args, expected in [(['-x', 'arbitrary'], 'flags'), (['-lc', 'arbitrary'], 'command')]:
            self.stderr.seek(0)
            self.stderr.truncate()
            self.assertEqual(bridge.main(args), 1)
            self.assertEqual(self.stderr.getvalue(), 'proof_'+expected+'\n')
        self.socket.assert_not_called()

    def test_denied_socket_never_runs_a_fallback(self):
        self.peer.connect.side_effect = PermissionError('arbitrary')
        self.assertNotEqual(bridge.main(['-lc', COMMAND]), 0)
        self.assertEqual(self.stderr.getvalue(), 'proof_connect_denied\n')
        self.peer.sendall.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), b'')


if __name__ == '__main__':
    unittest.main()
