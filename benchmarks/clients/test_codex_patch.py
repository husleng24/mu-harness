"""Only disposable unprivileged directories. No mount, guest, shell or privileged task."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_patch as guard


def tool(path):
    return '*** Begin Patch\n*** Add File: '+path+'\n+x\n*** End Patch\n'


class Patch(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_existing_and_new_targets_share_the_approved_root(self):
        a = self.directory/'a'
        a.write_text('x')
        targets = guard.targets(tool('folder/u').replace('*** End Patch', '*** Update File: a\n@@\n-x\n+y\n*** End Patch'))
        self.assertEqual(targets, ['folder/u', 'a'])
        guard.check_files(self.directory, targets)
        self.assertEqual(list(self.directory.iterdir()), [a])
        self.assertEqual(a.read_text(), 'x')

    def test_reject_aliases_special_files_and_mixed_targets(self):
        root = self.directory
        sensitive = root/'.untouched'
        sensitive.touch()
        os.link(sensitive, root/'alias')
        (root/'link').symlink_to(sensitive)
        (root/'branch').symlink_to(root)
        os.mkfifo(root/'pipe')
        for path in ('alias', 'link', 'branch/a', 'pipe', 'alias/f', 'pipe/a'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                guard.check_files(root, ['normal', path])
        for path in ('', '/src/a', 'a//b', 'a/../b', 'a/.git', 'a\\b', 'x ', '~/a', '@f', 'file:test'):
            self.assertFalse(guard.targets(tool(path)))
        self.assertFalse(guard.targets(tool('f').replace('+x', '*** Move to: target')))

    def test_a_missing_guest_stops_before_remount(self):
        with patch.object(guard.native_project, '_guest', side_effect=ValueError), \
                patch.object(guard.ctypes, 'CDLL') as libc, self.assertRaises(ValueError):
            guard.Project(Mock())
        libc.assert_not_called()

    def test_read_only_before_verification_and_no_command_during_patch(self):
        with patch.object(guard, '_view') as view, patch.object(guard, 'check_files') as check:
            project = guard.Project(Mock())
            project.begin_patch(tool('a'))
            with self.assertRaises(ValueError):
                project.run('ls', 1000, delivery=False)
            with self.assertRaises(ValueError):
                project.begin_patch(tool('b'))
            check.side_effect = ValueError
            with self.assertRaises(ValueError):
                project.finish_patch()
            self.assertEqual([call.args for call in view.call_args_list], [(False,), (True,), (False,)])
            self.assertEqual(check.call_count, 2)
            with self.assertRaises(ValueError):
                project.begin_patch(tool('b'))


if __name__ == '__main__':
    unittest.main()
