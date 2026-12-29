"""Deterministic snapshot and approval boundaries, without any project execution."""
from contextlib import contextmanager
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/runtime"))
import check_execution as cc


class Peer:
    def __init__(self):
        self.sent = []

    def send(self, data, flags):
        self.sent.append(data)
        return len(data)


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / 'copy'
        self.work.mkdir()
        (self.work / 'lib').mkdir()
        self.file = self.work / 'lib/unit'
        self.file.write_bytes(b'user change\n')
        self.peer = Peer()
        self.count = 0
        self.run = cc.Checks(self.work, self.peer, 5000)
        self.args = dict(cwd='lib', command='make check')
        self.snap = cc.freeze(self.work)

    @contextmanager
    def fixture(self, *args):
        self.count += 1
        yield (7, b'out', b'err')

    def message(self, token=b'a'*16, **kw):
        fields = dict(command='make check', timeout=5000, cwd='lib')
        fields.update(kw)
        return token + '\0'.join(['mu-check-1', *map(str, self.snap.identity), str(fields['timeout']),
                                  fields['cwd'], '/bin/bash', '--noprofile', '--norc', '-o',
                                  'pipefail', '-c', '--', fields['command'], '']).encode()

    def test_snapshot(self):
        dest = self.work.parent / 'review'
        dest.mkdir()
        self.snap.install(dest)
        self.assertEqual(cc.freeze(dest).digest, self.snap.digest)
        self.assertEqual((dest/'lib/unit').read_bytes(), b'user change\n')
        self.file.chmod(0o755)
        self.assertNotEqual(cc.freeze(self.work).digest, self.snap.digest)
        self.file.unlink()
        self.file.symlink_to('/missing')
        with self.assertRaises(ValueError):
            cc.freeze(self.work)
        self.file.unlink()
        self.file.write_bytes(b'')
        os.link(self.file, self.work/'alias')
        with self.assertRaises(ValueError):
            cc.freeze(self.work)

    def test_unapproved(self):
        with self.assertRaises(ValueError):
            self.run.handle(self.message())
        with self.assertRaises(ValueError):
            self.run.grant(self.args, self.snap)
        self.assertFalse(self.peer.sent)

    def test_grant(self):
        self.run.grant(self.args, self.snap)
        self.args['command'] = 'mutated'
        with patch.object(cc, 'isolated', self.fixture):
            self.run.handle(self.message())
            self.run.grant(dict(cwd='lib', command='make check'), self.snap)
            with self.assertRaises(ValueError):
                self.run.handle(self.message())
        self.assertEqual(self.count, 1)
        self.assertEqual(self.peer.sent, [b'a'*16+b'CLEAN'+struct.pack('!BII', 7, 3, 3)+b'outerr'])

    def test_mismatch(self):
        for field in (dict(command='other'), dict(cwd='.'), dict(timeout=5001)):
            run = cc.Checks(self.work, self.peer, 5000)
            run.grant(self.args, self.snap)
            with patch.object(cc, 'isolated', self.fixture), self.assertRaises(ValueError):
                run.handle(self.message(**field))
            self.assertIsNone(run.pending)
        self.assertEqual(self.count, 0)
        self.assertFalse(self.peer.sent)

    def test_edit_after_vote(self):
        self.run.grant(self.args, self.snap)
        self.file.write_bytes(b'changed')
        with patch.object(cc, 'isolated', self.fixture), self.assertRaises(ValueError):
            self.run.handle(self.message())
        self.assertEqual(self.count, 0)
        self.assertFalse(self.peer.sent)

    def test_cleanup_before_reply(self):
        @contextmanager
        def fault(*args):
            yield (0, b'pass', b'')
            raise OSError('cleanup')
        self.run.grant(self.args, self.snap)
        with patch.object(cc, 'isolated', fault), self.assertRaises(OSError):
            self.run.handle(self.message())
        self.assertTrue(self.run.failed)
        self.assertFalse(self.peer.sent)

    def test_protocol(self):
        raw = struct.pack('!BII', 0, 2, 1)+b'123'
        self.assertEqual(cc.decode(raw), (0, b'12', b'3'))
        for bad in (b'', raw[:-1], raw+b'x', struct.pack('!BII', 0, 65537, 0)+b'A'*65537):
            with self.assertRaises(ValueError):
                cc.decode(bad)

    def test_unsupported_input(self):
        for cwd in ('..', '../lib', '/lib', 'lib/unit', '', 'lib/./', 'lib//'):
            with self.assertRaises(ValueError):
                self.run.grant(dict(self.args, cwd=cwd), self.snap)
        with self.assertRaises(ValueError):
            self.run.grant(dict(self.args, evidence={}), self.snap)

    @unittest.skipIf(sys.platform == 'linux' and os.geteuid() == 0, 'requires a non-guest')
    def test_non_guest(self):
        with self.assertRaises(SystemExit):
            with cc.isolated(self.snap, 'lib', 'make check', None, None):
                self.fail('must stop before starting a process')


if __name__ == '__main__':
    unittest.main()
