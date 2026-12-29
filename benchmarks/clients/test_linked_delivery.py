"""Synthetic native approvals and feedback on two in-memory endpoints only."""
from contextlib import nullcontext
import hashlib
from io import BytesIO, StringIO
import json
import unittest
from unittest.mock import Mock, patch

import delivery_job as job
import guest
import linked_delivery as linked
import test_delivery_fixture as native


class Loopback:
    def __init__(self, corrupt=None):
        self.peer = linked.DeliveryPeer()
        self.frames = []
        self.corrupt = corrupt

    def write(self, frame):
        kind, key, body = frame.removesuffix(b'\n').split(b' ', 2)
        if kind != b'EXCHANGE' or frame.count(b'\n') != 1:
            raise AssertionError('unexpected relay framing')
        self.frames.append((key, body))
        wire = self.peer.exchange(key, body)
        if self.corrupt == len(self.frames):
            wire = b'true' if wire == b'false' else b'false'
        self.pending = BytesIO()
        guest.write_reply(self.pending, key, wire, hashlib.sha256(wire).hexdigest())
        self.pending.seek(0)
        return len(frame)

    def flush(self):
        pass

    def readline(self, limit):
        return self.pending.readline(limit)


def frames(index):
    name, allow = job.edit.CASES[index]
    token = str(index+1)*32
    tip = str(index+1)*40

    def replace(raw):
        return raw.replace(native.edits.TOKEN.encode(), token.encode()).replace(native.TIP.encode(), tip.encode())

    items = [(1, 0, 0, 0, b'open', job.fixture.TASK.encode())]
    for turn, proposal in enumerate([native.edits.proposal(True), native.edits.proposal(False), native.COMMIT], 1):
        items.extend([replace(native.raw(native.packet(turn))), (*proposal[:-1], replace(proposal[-1]))])
    items.append(replace(native.raw(native.final(allow))))
    return name, allow, token, items


def run_case(index, link):
    name, allow, token, items = frames(index)
    control = linked.LinkedFixture(name, allow, token, link, link)
    local = job.fixture.Fixture(token, allow)
    for item in items:
        if type(item) is bytes:
            if control.exchange(item) != local.exchange(item):
                raise AssertionError('changed reply')
        elif control.authorize(*item) is not local.authorize(*item):
            raise AssertionError('changed vote')
    result = control.finish()
    if result != local.finish():
        raise AssertionError('changed facts')
    return dict(result, case=job.edit.label(name, allow))


class LinkedDelivery(unittest.TestCase):
    def test_four_native_sequences_close_once(self):
        link = Loopback()
        rows = [run_case(i, link) for i in range(4)]
        tags = ['mu-a-no', 'mu-a-yes', 'mu-b-no', 'mu-b-yes']
        self.assertEqual([key for key, _ in link.frames], [f'{tag}-{i}'.encode() for tag in tags for i in range(1, 9)])
        self.assertEqual(link.peer.finish(), rows)
        self.assertEqual([r['commit_status'] for r in rows], ['denied', 'ok']*2)
        self.assertNotIn(job.fixture.COMMAND, json.dumps(rows))
        self.assertNotIn(job.fixture.PATH, json.dumps(rows))
        with self.assertRaises(ValueError):
            link.peer.finish()
        with self.assertRaises(ValueError):
            link.peer.exchange(*link.frames[0])

    def test_invalid_frame_is_terminal_even_in_a_refusal_case(self):
        link = Loopback()
        run_case(0, link)
        first, body = link.frames[0]
        for offset, key, bad in [
                (0, b'mu-b-no-1', body), (0, first, body+b' '), (0, first, b'x'*(guest.BODY_BYTES+1)),
                (0, first, b'{"data":null,'+body[1:]), (0, first, body.replace(b'open', b'bash')),
                (1, first, body), (1, link.frames[1][0], link.frames[1][1].replace(b'1'*32, b'2'*32)),
                (2, link.frames[2][0], link.frames[2][1].replace(b'false', b'true')),
                (6, link.frames[6][0], link.frames[6][1].replace(b'git add', b'git log')),
                (7, link.frames[7][0], link.frames[7][1].replace(b'permission denied', b'unknown')),
                (8, b'mu-a-yes-1', body)]:
            with self.subTest(offset=offset):
                peer = linked.DeliveryPeer()
                for row in link.frames[:offset]:
                    peer.exchange(*row)
                with self.assertRaisesRegex(ValueError, '^invalid linked delivery$'):
                    peer.exchange(key, bad)
                with self.assertRaises(ValueError):
                    peer.exchange(*link.frames[offset % 8])
                with self.assertRaises(ValueError):
                    peer.finish()

    def test_disagreement_or_disconnect_cannot_advance(self):
        for n in (1, 2, 3, 7, 8):
            link = Loopback(n)
            with self.subTest(frame=n), self.assertRaises(ValueError):
                run_case(0, link)
            self.assertEqual(len(link.frames), n)
        name, allow, token, items = frames(0)
        output = BytesIO()
        control = linked.LinkedFixture(name, allow, token, BytesIO(), output)
        for _ in range(2):
            with self.assertRaises(ValueError):
                control.authorize(*items[0])
        self.assertEqual(output.getvalue().count(b'EXCHANGE '), 1)
        with self.assertRaises(ValueError):
            control.finish()

    def test_driver_withholds_disputed_vote_from_supervisor_and_client(self):
        name, allow, token, items = frames(0)
        task = items[0][-1]
        raw = b'1 open 4 4096 %d\n' % len(task) + task
        for seq, item in enumerate(items[1:], 2):
            if type(item) is bytes:
                raw += b'%d model %d\n' % (seq, len(item)) + item
            else:
                key, args = item[-2:]
                raw += b'%d approve %d %d %d %d %d\n' % (*item[:4], len(key), len(args)) + key + args
        for enabled, corrupt, ack in [(False, None, b'1'), (True, None, b'1'), (True, 7, b'1'),
                                      (True, None, b''), (True, None, b'0')]:
            link = Loopback(corrupt)
            with self.subTest(enabled=enabled, corrupt=corrupt), patch.object(job, 'LINKED', enabled), \
                    patch.object(job, 'sys') as streams, patch.object(job, 'os') as descriptors, \
                    patch.object(job.socket, 'socket') as sockets, patch.object(guest, 'identity'), \
                    patch.object(job.edit, 'token', return_value=token):
                streams.stdin.buffer, streams.stdout.buffer, streams.stderr = BytesIO(raw), BytesIO(), StringIO()
                descriptors.fdopen.side_effect = [nullcontext(link), nullcontext(link)]
                sockets.return_value.__enter__.return_value.recv.side_effect = [ack, b'']
                rc = job.serve(name, allow, 10, 11 if enabled else None)
                votes = sockets.return_value.__enter__.return_value.sendall
                if corrupt:
                    self.assertEqual(rc, 1)
                    votes.assert_not_called()
                    self.assertNotIn(b'7 no\n', streams.stdout.buffer.getvalue())
                    self.assertEqual(streams.stderr.getvalue(), 'DELIVERY_FAIL_7\n')
                elif ack != b'1':
                    self.assertEqual(rc, 1)
                    votes.assert_called_once_with(b'N'+items[6][-1])
                    self.assertNotIn(b'7 no\n', streams.stdout.buffer.getvalue())
                else:
                    self.assertEqual(rc, 0)
                    votes.assert_called_once_with(b'N'+items[6][-1])
                    self.assertIn(b'7 no\n8 model ', streams.stdout.buffer.getvalue())
                    self.assertEqual(len(link.frames), 8 if enabled else 0)

    def test_local_rejection_precedes_relay(self):
        name, allow, token, items = frames(0)
        link = Loopback()
        control = linked.LinkedFixture(name, allow, token, link, link)
        for vote, model in zip(items[:6:2], items[1:6:2], strict=True):
            self.assertTrue(control.authorize(*vote))
            control.exchange(model)
        with self.assertRaises(ValueError):
            control.authorize(*native.COMMIT[:-1], b'{}')
        self.assertEqual(len(link.frames), 6)
        with self.assertRaises(ValueError):
            control.authorize(*native.COMMIT)
        with self.assertRaises(ValueError):
            link.peer.finish()
        with self.assertRaises(ValueError):
            link.peer.exchange(*link.frames[0])

    @patch.object(job, 'MARKER')
    def test_marker_cannot_enable_or_disable_the_link(self, marker):
        marker.lstat.side_effect = FileNotFoundError
        job.check_mode()
        with patch.object(job.edit, 'token', return_value='1'*32):
            with job.control_for('mu-a', False, None) as original:
                self.assertIsInstance(original, job.fixture.Fixture)
            with patch.object(job, 'LINKED', True):
                with self.assertRaises(ValueError):
                    job.check_mode()
                with self.assertRaises(ValueError), job.control_for('mu-a', False, None):
                    self.fail('missing console')
        marker.lstat.side_effect = None
        info = marker.lstat.return_value = Mock(st_uid=0, st_gid=0, st_mode=0o100444, st_size=2)
        marker.read_bytes.return_value = b'1\n'
        with self.assertRaises(ValueError):
            job.check_mode()
        with patch.object(job, 'LINKED', True):
            job.check_mode()
            info.st_mode = 0o100644
            with self.assertRaises(ValueError):
                job.check_mode()


if __name__ == '__main__':
    unittest.main()
