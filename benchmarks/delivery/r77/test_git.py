"""Check the disposable Git view using only trusted local data."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'app/runtime'))
from check_git import environment, prepare


class GitView(unittest.TestCase):
    def setUp(self):
        self.assertNotEqual(os.getuid(), 0, 'use an unprivileged account')
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.tmp/'work'
        self.root.mkdir()

    def git(self, *args):
        env = dict(PATH='/usr/bin:/bin', HOME='/nonexistent', LC_ALL='C', **environment(self.root))
        return subprocess.check_output(['/usr/bin/git', *args], cwd=self.root, env=env,
                                       stdin=subprocess.DEVNULL, timeout=3)

    def test_user_and_current_files(self):
        base = {'a': b'original\n', 'deleted': b'old\n'}
        initial = {'a': b'user\n', 'added': b'new\n'}
        current = initial | {'a': b'model\n', 'test': b'new test\n'}
        for path, body in current.items():
            (self.root/path).write_bytes(body)
        prepare(self.root, base, initial)
        self.assertEqual(self.git('status', '--porcelain'), b'MM a\nA  added\nD  deleted\n?? test\n')
        self.assertEqual(self.git('show', 'HEAD:a'), base['a'])
        self.assertEqual(self.git('show', ':a'), initial['a'])
        self.assertEqual((self.root/'a').read_bytes(), current['a'])

    def test_fixed_parentless_commit_and_clean_environment(self):
        base = {'src/file': b'project'}
        foreign = self.tmp/'outside'
        with patch.dict(os.environ, GIT_DIR=str(foreign), GIT_INDEX_FILE=str(foreign),
                        GIT_AUTHOR_NAME='inherited', GIT_CONFIG_COUNT='invalid'):
            prepare(self.root, base, {})
        self.assertFalse(foreign.exists())
        self.assertEqual(self.git('remote'), b'')
        self.assertFalse((self.root/'.git/hooks').exists())
        self.assertEqual(self.git('for-each-ref', '--format=%(refname)'), b'refs/heads/main\n')
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.git('rev-list', '--parents', '--all'), head)
        self.root = self.tmp/'other'
        self.root.mkdir()
        prepare(self.root, base, base)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)

    def test_attributes_cannot_rewrite_approved_bytes(self):
        body = b'$Id: existing $\r\nsecond\r\n'
        files = {'.gitattributes': b'*.txt text eol=lf ident filter=missing\n', 'src/raw.txt': body}
        (self.root/'src').mkdir()
        for name, data in files.items():
            (self.root/name).write_bytes(data)
        prepare(self.root, files, files)
        self.assertEqual(self.git('show', 'HEAD:src/raw.txt'), body)
        self.assertEqual(self.git('show', ':src/raw.txt'), body)
        self.assertEqual(self.git('-c', 'filter.missing.required=true', 'status', '--porcelain'), b'')

    def test_unsafe_or_oversized_manifest(self):
        names = ('', '.', '..', '/a', 'a/../b', 'a//b', 'a/./b', 'a\\b', 'a\nb', 'a\0b',
                 '.git', 'sub/.GiT/config', 'a'*4096, 1)
        invalid = [{name: b''} for name in names] + [
            {'file': 'text'}, dict.fromkeys(map(str, range(4097)), b''),
            dict.fromkeys(map(str, range(4096)), bytes(8193))]
        for files in invalid:
            for pair in ((files, {}), ({}, files)):
                with self.assertRaises(ValueError):
                    prepare(self.root, *pair)
                self.assertFalse(os.path.lexists(self.root/'.git'))

    def test_disallow_ambient_trust_and_existing_metadata(self):
        for location in ('relative', '*', '/work/*'):
            with self.assertRaises(ValueError):
                environment(location)
        link = self.root/'.git'
        link.symlink_to(self.tmp/'absent')
        with self.assertRaises(ValueError):
            prepare(self.root, {}, {})
        self.assertTrue(link.is_symlink())

    def test_failure_before_publish_leaves_no_metadata(self):
        with patch.object(Path, 'rename', side_effect=OSError('publish failed')):
            with self.assertRaisesRegex(OSError, 'publish failed'):
                prepare(self.root, {'a': b'original'}, {'a': b'user'})
        self.assertEqual(list(self.tmp.iterdir()), [self.root])
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
