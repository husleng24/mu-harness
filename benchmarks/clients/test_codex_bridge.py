"""Ordinary socket pairs and simulated authenticated process facts only."""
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

    def test_hook_socket_never_accepts_shell_requests(self):
        with self.assertRaises(ValueError):
            self.send(b'S')
        self.session.shell.assert_not_called()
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

    def test_ready_hook_and_command_result_in_one_batch_are_serialized(self):
        http, server, reads = Mock(), Mock(), Mock()
        reads.fd = 12
        self.session.ready, self.session.pending, self.session.patch = True, {}, None
        steps = []
        server.accept.return_value = (self.peer, None)
        reads.handle.side_effect = lambda *_: steps.append('read')
        ready = [[server, reads.fd], [server], [11]]
        with patch.object(link.select, 'select', side_effect=[(group, [], []) for group in ready]), \
             patch.object(link, 'handle', side_effect=lambda *_: steps.append('hook')):
            link.pump(11, http, server, self.session, 888, reads)
        self.assertEqual(steps, ['read', 'hook'])
        http.handle.assert_not_called()

    def test_overlapping_exit_or_model_exchange_is_not_a_batch(self):
        http, server, reads = Mock(), Mock(), Mock()
        reads.fd = 12
        for ready in [[11, server], [11, reads.fd], [http.stream.peer, reads.fd],
                      [http.stream.peer, server], [http.stream.peer, reads.fd, server, 11]]:
            with patch.object(link.select, 'select', return_value=(ready, [], [])), \
                 self.assertRaisesRegex(ValueError, 'overlapping CLI requests'):
                link.pump(11, http, server, self.session, 888, reads)
        reads.handle.assert_not_called()
        server.accept.assert_not_called()
        http.handle.assert_not_called()

    def test_fixed_entry_points_only(self):
        for args in (('/codex-hook',), ('/usr/bin/bash', '-lc', link.HOOK)):
            self.assertTrue(link.is_hook(args))
        self.assertFalse(link.is_hook(self.process))
        for args in ((), ('/bin/sh', '-c', 'ls'), ('/codex-hook', 'extra'),
                     ('/bin/bash', '-ic', 'ls'), ('/bin/bash', '-c', ''), ('/bin/bash', '-c', 'x'*65537)):
            with self.assertRaises(ValueError):
                link.is_hook(args)

    def test_reader_must_descend_from_client_with_measured_identity(self):
        uid = (str(link.UID).encode()+b'\t')*4
        facts = {b'PPid': b'12', b'Uid': uid, b'Gid': uid, b'NoNewPrivs': b'1',
                 b'CapEff': b'0', b'Groups': b''}
        def read(path):
            return {'cgroup': b'0::/suite\n',
                    'cmdline': b'/usr/bin/python3\0-IB\0/bin/bash\0-lc\0git status\0'}[path.name]
        ancestry = {13: facts, 12: {b'PPid': b'11'}, 11: {b'PPid': b'1'}}
        with patch.object(link, '_status', side_effect=ancestry.__getitem__), \
                patch.object(link.Path, 'read_bytes', read), patch.object(link.os.path, 'samefile', return_value=True):
            self.assertEqual(link._process(13, 11, nested=True), self.process)
            with self.assertRaises(ValueError):
                link._process(13, 11, nested=False)
            with self.assertRaises(ValueError):
                link._process(13, 10, nested=True)
            for field in (b'Uid', b'Gid', b'NoNewPrivs'):
                with patch.dict(facts, {field: b'0'}), self.assertRaises(ValueError):
                    link._process(13, 11, nested=True)
            with patch.dict(ancestry[12], {b'PPid': b'13'}), self.assertRaises(ValueError):
                link._process(13, 11, nested=True)

    def test_bad_identity_never_binds(self):
        with patch.object(link.native_project, '_guest', side_effect=ValueError), \
                patch.object(socket.socket, 'bind') as bind, self.assertRaises(ValueError):
            with link.listener():
                self.fail('outside a guest')
        bind.assert_not_called()


if __name__ == '__main__':
    unittest.main()
