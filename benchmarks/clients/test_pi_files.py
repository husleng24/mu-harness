import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pi_files as files


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.fd = os.open(tmp.name, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)

    def call(self, operation, name, content=None):
        return files._operate(self.fd, operation, name, content)

    def test_literal_round_trip(self):
        target = 'new/sub/file with spaces'
        self.assertIn('error', self.call('access', target))
        self.assertEqual(self.call('mkdir', target), {'ok': True})
        self.assertFalse((self.path/target).exists())
        payload = 'μ\r\n' * 40000
        for text in (payload, '', 'μ'):
            self.assertEqual(self.call('writeFile', target, text), {'ok': True})
            self.assertEqual(self.call('access', target), {'ok': True})
            self.assertEqual(base64.b64decode(self.call('readFile', target)['data'], validate=True), text.encode())

    def test_no_aliases_or_git(self):
        for name in ('', '/a', 'a//b', 'a/../b', './a', 'b/.git/x', '~file', '@f', 'file:foo', 'x\\y', 'a\n'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.call('mkdir', name)
        self.assertEqual(list(self.path.iterdir()), [])

    def test_no_follow_or_truncate(self):
        protected = self.path/'.guard'
        protected.write_text('original')
        (self.path/'link').symlink_to(protected)
        (self.path/'parent').symlink_to(self.path)
        os.link(protected, self.path/'alias')
        os.mkfifo(self.path/'fifo')
        (self.path/'dir').mkdir()
        for name in ('parent/link', 'link', 'alias', 'fifo', 'dir'):
            with self.subTest(name=name):
                self.assertIn('error', self.call('readFile', name))
                self.assertIn('error', self.call('writeFile', name, 'changed'))
                self.assertEqual(protected.read_text(), 'original')

    def test_capacity_no_short_reads(self):
        (self.path/'input').write_bytes(b'x' * files.MAX_FILE)
        self.assertIn('data', self.call('readFile', 'input'))
        with (self.path/'input').open('ab') as output:
            output.write(b'y')
        self.assertIn('error', self.call('readFile', 'input'))
        self.assertIn('error', self.call('writeFile', 'new', 'x' * (files.MAX_FILE + 1)))
        self.assertFalse((self.path/'new').exists())

    def test_uncertain_write_stops(self):
        with patch.object(os, 'write', side_effect=OSError('write error')), self.assertRaises(OSError):
            self.call('writeFile', 'new', 'content')

    def test_unknown_operation(self):
        with self.assertRaises(ValueError):
            self.call('remove', 'new')


if __name__ == '__main__':
    unittest.main()
