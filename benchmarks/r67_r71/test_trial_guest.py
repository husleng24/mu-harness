"""Only local pipes, synthetic bytes and mock callbacks. Never run a project or guest."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from . import cases, cases_assets, cases_demo
from . import trial_console as wire
from . import trial_guest as guest


class Console(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.admit.return_value = True
        self.session.authorize.return_value = False
        self.session.export.return_value = True
        self.deadline = time.monotonic()+5

    def test_tty_partial_writes_and_boundaries(self):
        master, slave = os.openpty()
        with os.fdopen(master, 'r+b', buffering=0) as channel, os.fdopen(slave, 'rb', buffering=0):
            wire.tty.setraw(slave)
            os.set_blocking(slave, False)
            peer = wire._Guest(wire._Stream(slave, slave, self.deadline))
            diff = b'change\x00\r\n'
            vote = dict(tool='apply_edits', args={'data': '测试'}, request=2, model=1, action=1)
            model = bytes(range(256))*4096
            self.session.exchange.return_value = 200, model
            with ThreadPoolExecutor(max_workers=1) as pool:
                completed = pool.submit(wire.serve, channel, channel, self.session, self.deadline)
                self.assertTrue(peer.admit(b'launch'))
                self.assertEqual(peer.exchange(1, b'chat'), (200, model))
                self.assertFalse(peer.authorize(vote, 'd'*64))
                self.assertTrue(peer.export(diff))
                peer.finish(model+b'long')
                self.assertEqual(completed.result(timeout=3), model+b'long')
                self.assertRaises(ValueError, peer.finish, b'duplicate')
        self.session.admit.assert_called_once_with(b'launch')
        self.session.exchange.assert_called_once_with(1, b'chat')
        self.session.authorize.assert_called_once_with(vote, 'd'*64)
        self.session.export.assert_called_once_with(diff)

    def test_wrong_serial_frames_never_dispatch(self):
        for seq, kind, size, body in [(1, b'm', 4, b'open'), (2, b'a', 4, b'open'), (1, b'a', 0, b''),
                                      (1, b'a', 4, b'bad!'), (1, b'a', wire.LIMIT+1, b''), (1, b'a', 4, b'ab')]:
            left, right = socket.socketpair()
            with left, right:
                right.sendall(wire.FRAME.pack(b'mut1', seq, kind, size, sha256(b'open').digest())+body)
                right.shutdown(socket.SHUT_WR)
                self.assertRaises(ValueError, wire.serve, left, left, self.session, self.deadline)
        self.assertEqual(self.session.mock_calls, [])

    def test_denial_timeout_and_duplicate_never_advance(self):
        for denied in (True, False):
            self.session.admit.return_value = not denied
            left, right = socket.socketpair()
            with left, right:
                peer = wire._Stream(right.fileno(), right.fileno(), self.deadline)
                peer.send(1, b'a', b'open')
                if not denied:
                    peer.send(2, b'a', b'duplicate')
                self.assertRaises(ValueError, wire.serve, left, left, self.session, self.deadline)
        self.assertEqual(self.session.admit.call_count, 2)
        self.session.exchange.assert_not_called()
        left, right = socket.socketpair()
        with left, right:
            self.assertRaises(TimeoutError, wire.serve, left, left, self.session, time.monotonic()-1)


class Guest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.work = self.tmp/'work'
        self.work.mkdir()
        self.files = {'lib/code.py': (0o644, b'v1')}
        self.deps = {'public/module.py': (0o644, b'pytest')}
        guest.snapshot(self.files).install(self.work)
        self.initial = guest.freeze(self.work)
        self.job = dict(input_sha256=self.initial.digest, deps_sha256=cases_assets.digest(self.deps),
                        case_sha256='b'*64, task='task', max_tokens=8192, requests=4)
        self.session = Mock()
        self.session.admit.return_value = True

    def test_input_accepts_only_the_frozen_client(self):
        payload = guest._b64(cases_assets.pack_client(self.files, self.deps))
        record = dict(self.job, payload=payload)
        self.assertEqual(guest.unpack(cases._encode(record)), (self.job, self.files, self.deps))
        for extra in [dict(oracle='hidden'), dict(payload=guest._b64(cases_demo.example(self.deps))),
                      dict(input_sha256='a'*64), dict(deps_sha256='b'*64), dict(requests=True),
                      dict(max_tokens=0), dict(max_tokens=65537), dict(task='\x00'), dict(payload='abc?')]:
            self.assertRaises(ValueError, guest.unpack, cases._encode(record | extra))

    def test_each_real_change_and_revert_is_retained(self):
        changes = guest._Changes(self.work, self.initial)

        def observe(req):
            changes.observe(dict(kind='result', request=req, after_sha256=guest.freeze(self.work).digest))

        observe(1)
        (self.work/'lib/code.py').write_bytes(b'v2')
        observe(2)
        observe(3)
        (self.work/'lib/code.py').write_bytes(b'v1')
        observe(4)
        (self.work/'lib/code.py').unlink()
        observe(5)
        self.assertEqual([e['request'] for e in changes.rows], [2, 4, 5])
        self.assertEqual(changes.rows[1]['after_sha256'], self.initial.digest)
        self.assertEqual(changes.rows[0]['files'], {'lib/code.py': [0o644, guest._b64(b'v2')]})
        self.assertEqual(changes.rows[2]['files'], {'lib/code.py': None})
        self.assertRaises(ValueError, changes.observe, dict(kind='result', request=6, after_sha256='a'*64))

    def test_private_observations_require_both_store_pins(self):
        db = self.tmp/'records'
        arguments = '{"path":"测"}'
        with closing(sqlite3.connect(db)) as conn:
            conn.execute('CREATE TABLE records(idx, run, stream, request, model, action, published, kind, name, body)')
            conn.execute("INSERT INTO records VALUES(2,1,0,1,NULL,1,1,'proposal','read_file',?)", (arguments,))
            conn.execute("INSERT INTO records VALUES(3,1,0,2,1,1,1,'observation',NULL,'private')")
            conn.commit()
        proposal = dict(name='read_file', arguments=arguments)
        call = dict(request=2, observation=3, proposal_sha256=guest.trace.v.object_digest(proposal),
                    output_sha256=guest._digest(b'private'))
        captured = dict(turns=[dict(calls=[call])])
        self.assertEqual(guest._observations(db, captured), [
            dict(request=2, tool='read_file', arguments=arguments, output='private')])
        call['output_sha256'] = '0'*64
        self.assertRaises(ValueError, guest._observations, db, captured)

    def test_discard_unknown_publication_and_never_reissue(self):
        (self.work/'lib/code.py').write_bytes(b'v2')
        final = guest.freeze(self.work)

        def export(initial, work, target, review):
            if review(initial.digest, final.digest, b'diff'):
                target.write_bytes(b'diff')
                return final, b'diff'

        def deliver():
            return guest._delivery(self.work, self.initial, final, time.monotonic_ns(), self.session)

        with patch.object(guest.check_delivery, 'export', side_effect=export), \
             patch.object(guest.check_delivery, 'rebuild', return_value=final) as reconstruct:
            self.session.export.side_effect = ValueError('lost')
            self.assertRaisesRegex(ValueError, 'lost', deliver)
            self.session.export.assert_called_once()
            self.session.export.side_effect = None
            self.session.export.return_value = False
            denied = deliver()
            self.assertIsNone(denied['patch'])
            self.assertIsNone(denied['approved_ns'])
            reconstruct.assert_not_called()
            self.session.export.return_value = True
            accepted = deliver()
            self.assertEqual(accepted['patch'], guest._b64(b'diff'))
            self.assertEqual(accepted['reconstructed_sha256'], final.digest)
            self.assertGreaterEqual(accepted['delivered_ns'], accepted['approved_ns'])
            reconstruct.assert_called_once_with(self.initial, b'diff', final.digest)

    def test_denied_start_or_outside_guest_blocks_launch(self):
        with patch.object(guest.supervisor, 'require_guest', side_effect=SystemExit) as require, \
             patch.object(guest, '_admission', return_value={}), patch.object(guest.check_launch, 'launch') as launch:
            args = self.job, self.work, self.tmp, self.initial, self.session, time.monotonic()+10
            self.assertRaises(SystemExit, guest.run, *args)
            self.session.admit.assert_not_called()
            require.side_effect = None
            self.session.admit.return_value = False
            self.assertRaises(ValueError, guest.run, *args)
            launch.assert_not_called()
