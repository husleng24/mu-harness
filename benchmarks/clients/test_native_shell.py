"""Synthetic native approvals, process facts and bounded records. No project or listener."""
import io
import json
import os
import select
import socket
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import native_shell as shell


SOCKET, POLL = socket.socket, select.poll
COMMAND = '-one\nµ "two"\n'
ARGS = json.dumps({'command': COMMAND, 'cwd': '.'}).encode()
ARGV = ['--noprofile', '--norc', '-o', 'pipefail', '-c', '--', COMMAND]
DEADLINE = 2_000_000_000


class NativeShell(unittest.TestCase):
    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def setUp(self):
        self.now = self.start(patch.object(shell.time, 'monotonic_ns', return_value=1_000_000_000))
        self.start(patch.object(shell, '_guest'))
        self.start(patch.object(shell.os, 'chown'))
        self.start(patch.object(shell.os, 'chmod'))
        self.unlink = self.start(patch.object(shell.os, 'unlink'))
        self.poll = self.start(patch.object(shell.select, 'poll')).return_value
        self.poll.poll.return_value = []
        self.server = self.start(patch.object(shell.socket, 'socket')).return_value
        self.peer = self.server.accept.return_value[0]
        self.server.accept.return_value = self.peer, ''
        self.peer.__enter__.return_value = self.peer
        self.creds = self.start(patch.object(shell, '_credentials', return_value=(128, 1000, 1000)))
        self.peer.recv.side_effect = [b'1', b'']
        self.run = Mock(return_value=(12, b'bytes\x00\xff'))
        self.same = self.start(patch.object(os.path, 'samefile', return_value=True))
        self.proc = {'status': b'NoNewPrivs:\t1\nCapEff:\t0000000000000000\nPPid:\t42\nGroups:\t \n',
                     'cgroup': b'0::/suite\n',
                     'cmdline': b'/usr/bin/python3\0-IB\0/bin/bash\0' +
                                b''.join(s.encode()+b'\0' for s in ARGV)}
        self.start(patch.object(Path, 'read_bytes', autospec=True, side_effect=lambda p: self.proc[p.name]))

    def approval(self, **changes):
        params = dict(uid=1000, client_pid=42, args=ARGS, vote=True, deadline_ns=DEADLINE)
        params.update(changes)
        return shell.Approval(**params)

    def test_one_match_consumes_the_vote_and_preserves_every_byte(self):
        with self.approval() as approved:
            self.server.bind.assert_called_once_with('/run/mu-shell.sock')
            self.assertEqual(approved.dispatch(self.run), (12, 7))
            self.unlink.assert_called_once_with('/run/mu-shell.sock')
            self.server.close.assert_called_once()
            with self.assertRaises(ValueError):
                approved.dispatch(self.run)
        self.run.assert_called_once_with(COMMAND, 1000)
        self.peer.sendall.assert_called_once_with(b'\x0c\x00\x00\x00\x07bytes\x00\xff')
        with self.assertRaises(ValueError):
            with approved:
                self.fail()

    def test_real_socket_pair_reads_exactly_one_request_and_one_binary_reply(self):
        with patch.object(socket, 'socket', SOCKET):
            peer, client = socket.socketpair()
        with peer, client, patch.object(select, 'poll', POLL):
            self.server.accept.return_value = peer, ''
            client.settimeout(1)
            client.sendall(b'1')
            client.shutdown(socket.SHUT_WR)
            with self.approval() as approved:
                self.assertEqual(approved.dispatch(self.run), (12, 7))
            with client.makefile('rb') as incoming:
                self.assertEqual(incoming.read(13), b'\x0c\x00\x00\x00\x07bytes\x00\xff')

    def test_denied_or_invalid_votes_do_not_install_an_endpoint(self):
        with self.approval(vote=False) as refused:
            with self.assertRaises(ValueError):
                refused.dispatch(self.run)
        for change in [dict(uid=1003), dict(uid=1000.0), dict(client_pid=True), dict(vote=1),
                       dict(client_pid=1), dict(deadline_ns=0), dict(args=b'{}')]:
            with self.subTest(change=change), self.assertRaises((ValueError, TimeoutError)):
                with self.approval(**change):
                    self.fail()
        self.server.bind.assert_not_called()
        self.run.assert_not_called()

    def test_admit_only_complete_unambiguous_root_proposals(self):
        self.assertTrue(shell.supported(ARGS))
        for raw in [ARGS.decode(), b'{"command":"text"}', b'{"command":"text","cwd":"sub"}',
                    b'{"cwd":".","command":"text","evidence":{}}', b'{"cwd":".","command":""}',
                    b'{"cwd":".","command":"x","command":"y"}', b'{"cwd":".","command":false}',
                    b'{"cwd":".","command":"\\u0000"}', b'{"cwd":".","command":"\\udfff"}',
                    ARGS+b' '*65536, ARGS+b'{}', b'['*10000+b']'*10000]:
            self.assertFalse(shell.supported(raw))

    def test_failed_binding_consumes_the_grant_before_any_run(self):
        for credentials in [(128, 1005, 1005), (128, 1000, 1005), (0, 1000, 1000)]:
            self.peer.recv.side_effect = [b'1', b'']
            self.creds.return_value = credentials
            with self.approval() as approved:
                with self.assertRaises(ValueError):
                    approved.dispatch(self.run)
                with self.assertRaises(ValueError):
                    approved.dispatch(self.run)
        self.run.assert_not_called()

    def test_parent_flags_cwd_and_script_must_match(self):
        for field, before, after in [('status', b'42', b'43'), ('status', b'1', b'0'),
                                     ('status', b'0000', b'0002'), ('cgroup', b'suite', b'other'),
                                     ('cmdline', b'--norc', b'-c'), ('cmdline', b'\n', b'\r'),
                                     ('cmdline', b'one', b'One')]:
            original = self.proc[field]
            self.proc[field] = original.replace(before, after)
            self.peer.recv.side_effect = [b'1', b'']
            with self.subTest(field=field, changed=after), self.assertRaises(ValueError):
                with self.approval() as approved:
                    approved.dispatch(self.run)
            self.proc[field] = original
        self.peer.recv.side_effect = [b'1', b'']
        self.same.return_value = False
        with self.assertRaises(ValueError), self.approval() as approved:
            approved.dispatch(self.run)
        self.run.assert_not_called()

    def test_expiry_and_malformed_or_duplicate_requests_stop_before_execution(self):
        for request in [[b'', b''], [b'1', b'1'], [b'X', b'']]:
            self.peer.recv.side_effect = request
            with self.assertRaises(ValueError), self.approval() as approved:
                approved.dispatch(self.run)
        self.peer.recv.side_effect = [b'1', b'']
        with self.assertRaises(TimeoutError), self.approval() as approved:
            self.now.return_value = DEADLINE
            approved.dispatch(self.run)
        self.run.assert_not_called()

    def test_disconnect_before_execution_and_timeout_never_retry(self):
        self.poll.poll.return_value = [(4, shell.select.POLLHUP)]
        with self.assertRaises(ValueError), self.approval() as approved:
            approved.dispatch(self.run)
        self.server.accept.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError), self.approval() as approved:
            approved.dispatch(self.run)
        self.assertEqual(self.unlink.call_count, 2)
        self.run.assert_not_called()

    def test_unknown_or_late_effects_do_not_return_as_a_result(self):
        for reply in [(True, b''), (256, b''), (-1, b''), (1, 'not bytes'), (0, b'x'*131073)]:
            self.peer.recv.side_effect = [b'1', b'']
            self.run.return_value = reply
            with self.assertRaises(ValueError), self.approval() as approved:
                approved.dispatch(self.run)
        self.peer.recv.side_effect = [b'1', b'']

        def late(*_):
            self.now.return_value = DEADLINE
            return 0, b''

        with self.assertRaises(TimeoutError), self.approval() as approved:
            approved.dispatch(late)
        self.peer.sendall.assert_not_called()

    def test_failure_before_and_after_bind_only_reclaims_owned_endpoint(self):
        self.server.bind.side_effect = OSError()
        with self.assertRaises(OSError), self.approval():
            self.fail()
        self.unlink.assert_not_called()
        self.server.bind.side_effect = None
        self.server.listen.side_effect = OSError()
        with self.assertRaises(OSError), self.approval():
            self.fail()
        self.unlink.assert_called_once_with(shell.SOCKET)

    def test_proxy_requires_exact_flags_and_does_not_publish_bad_or_extra_bytes(self):
        self.start(patch.object(shell, '_proxy_identity'))
        output = io.BytesIO()
        self.start(patch.object(shell.sys, 'stdout', SimpleNamespace(buffer=output)))
        channel = self.server.__enter__.return_value
        self.creds.return_value = (42, 0, 0)
        for args in [[], ['-c', COMMAND], ARGV+['extra'], ARGV[:-1]+['']]:
            self.assertEqual(shell.main(args), 125)
        channel.connect.assert_not_called()
        good = b'\x02\x00\x00\x00\x02\xffx'
        for raw in [b'', good[:-1], good+b'!', good+good, b'\x00\x00\x02\x00\x01']:
            channel.makefile.return_value = io.BytesIO(raw)
            self.assertEqual(shell.main(ARGV), 125)
            self.assertFalse(output.getvalue())
        channel.makefile.return_value = io.BytesIO(good)
        self.assertEqual(shell.main(ARGV), 2)
        self.assertEqual(output.getvalue(), b'\xffx')
        self.creds.return_value = (42, 1000, 1000)
        self.assertEqual(shell.main(ARGV), 125)
        self.assertEqual(output.getvalue(), b'\xffx')


if __name__ == '__main__':
    unittest.main()
