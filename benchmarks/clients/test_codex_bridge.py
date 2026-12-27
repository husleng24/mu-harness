"""Ordinary socket pairs and simulated authenticated process facts only."""
from concurrent.futures import ThreadPoolExecutor
import socket
import time
import unittest
from unittest.mock import Mock, patch

import codex_bridge as link


class Bridge(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        left, right = socket.socketpair()
        self.end = time.monotonic_ns()+2_000_000_000
        self.peer = self.enterContext(left)
        self.client = link.cli_stream.Stream(self.enterContext(right), self.end)
        self.flags = ('-lc',)
        self.process = ('/bin/bash', *self.flags, 'git status')
        self.verify = self.enterContext(patch.object(link, '_verify', return_value=self.process))

    def send(self, msg):
        self.client.send(msg)
        self.client.peer.shutdown(socket.SHUT_WR)
        link.handle(self.peer, self.end, self.session, 888)
        return self.client.receive()

    def test_command_uses_only_authenticated_argv(self):
        self.session.shell.return_value = 3, b'a'*131072
        self.client.send(b'S')
        self.client.peer.shutdown(socket.SHUT_WR)
        with ThreadPoolExecutor(1) as pool:
            reading = pool.submit(self.client.receive)
            link.handle(self.peer, self.end, self.session, 888)
            self.assertEqual(reading.result(), b'\x03'+b'a'*131072)
        self.session.shell.assert_called_once_with('git status')
        self.session.hook.assert_not_called()

    def test_wrong_kind_cannot_act(self):
        with self.assertRaises(ValueError):
            self.send(b'H{}')
        self.assertEqual(self.session.mock_calls, [])

    def test_command_may_not_supply_its_own_text(self):
        with self.assertRaises(ValueError):
            self.send(b'Sgit status')
        self.session.shell.assert_not_called()

    def test_denial_is_not_an_exit_record(self):
        self.verify.return_value = ('/codex-hook',)
        self.session.hook.return_value = False
        self.assertEqual(self.send(b'H{}'), b'deny')
        self.session.hook.assert_called_once_with(b'{}')
        self.session.shell.assert_not_called()

    def test_extra_bytes_prevent_approval(self):
        self.client.send(b'S')
        with self.assertRaises(ValueError):
            self.send(b'next')
        self.session.shell.assert_not_called()

    def test_disconnected_before_review(self):
        self.client.send(b'S')
        self.client.peer.close()
        # The Linux guest additionally checks POLLHUP before starting work.
        with patch.object(link, '_live', return_value=False), self.assertRaises(ValueError):
            link.handle(self.peer, self.end, self.session, 888)
        self.session.shell.assert_not_called()

    def test_fixed_entry_points_only(self):
        for args in (('/codex-hook',), ('/usr/bin/bash', '-lc', link.HOOK)):
            self.assertTrue(link.is_hook(args))
        self.assertFalse(link.is_hook(self.process))
        for args in ((), ('/bin/sh', '-c', 'ls'), ('/codex-hook', 'extra'),
                     ('/bin/bash', '-ic', 'ls'), ('/bin/bash', '-c', ''), ('/bin/bash', '-c', 'x'*65537)):
            with self.assertRaises(ValueError):
                link.is_hook(args)

    def test_bad_identity_never_binds(self):
        with patch.object(link.native_project, '_guest', side_effect=ValueError), \
                patch.object(socket.socket, 'bind') as bind, self.assertRaises(ValueError):
            with link.listener():
                self.fail('outside a guest')
        bind.assert_not_called()


if __name__ == '__main__':
    unittest.main()
