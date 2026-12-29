"""Only fake mount metadata. Never request a real mount in the test process."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import workspace_view as view


class Views(unittest.TestCase):
    def test_roles_are_fixed_before_any_namespace_call(self):
        with patch.object(view, '_install') as mount, patch.object(view.project, '_guest') as guest:
            for tag in ('../app', 'mu-a-yes/', '', '/mnt', 'mu-b', 'mu-b-no\n'):
                with self.assertRaises(ValueError):
                    view.attach(tag, collector=False)
            with self.assertRaises(ValueError):
                view.attach('mu-a-no', collector=1)
            mount.assert_not_called()
            view.attach('mu-a-yes', collector=False)
            mount.assert_called_once_with('/work/mu-a-yes', '/src', 1000, False)
            guest.assert_called()
            view.attach('mu-b-no', collector=True)
            mount.assert_called_with('/work/mu-b-no', '/mnt/app', 1011, True)

    def test_no_other_mount_or_weaker_flags(self):
        row = '20 1 253:16 /mu-a-no /src rw,nosuid,nodev,noexec - ext4 /dev/vdb rw'
        view._check_mount(row, '/src', '/mu-a-no', False)
        for old, new in [('noexec', 'exec'), ('rw,', 'ro,'), ('nodev', 'dev'), ('nosuid', 'suid'),
                         ('ext4', 'tmpfs'), ('vdb', 'vda'), ('/src', '/src/fake'), ('/mu-a-no', '/')]:
            with self.assertRaises(ValueError):
                view._check_mount(row.replace(old, new), '/src', '/mu-a-no', False)
        for extra in [row, row.replace('/src', '/src/.git')]:
            with self.assertRaises(ValueError):
                view._check_mount(row+'\n'+extra, '/src', '/mu-a-no', False)
        with self.assertRaises(ValueError):
            view._check_mount(row, '/src', '/mu-a-no', True)

    def metadata(self, target, vote='study'):
        script = Path(__file__).with_name('delivery_work.sh').read_text()
        start = script.index('test -d "$target/.git"')
        end = script.index('/job view-client', start)
        return subprocess.run(['sh', '-eu', '-c', script[start:end]],
                              env=dict(target=str(target), vote=vote, PATH='/bin:/usr/bin')).returncode

    def test_same_empty_metadata_directories_for_all_study_copies(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/'.git').mkdir()
        self.assertEqual(self.metadata(root, '1'), 0)
        self.assertEqual(list(root.iterdir()), [root/'.git'])
        self.assertEqual(self.metadata(root), 0)
        for name in ('.agents', '.aws', '.codex'):
            self.assertEqual(list((root/name).iterdir()), [])
            self.assertEqual((root/name).stat().st_mode & 0o777, 0o555)

    def test_existing_metadata_preserved_and_links_and_files_stop_preparation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/'.git').mkdir()
        folder = root/'.agents'
        folder.mkdir(mode=0o700)
        (folder/'keep').write_bytes(b'x')
        self.assertEqual(self.metadata(root), 0)
        self.assertEqual((folder/'keep').read_bytes(), b'x')
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        (root/'.aws').rmdir()
        for destination in (folder, root/'missing'):
            (root/'.aws').symlink_to(destination)
            self.assertNotEqual(self.metadata(root), 0)
            (root/'.aws').unlink()
        (root/'.aws').touch()
        self.assertNotEqual(self.metadata(root), 0)

    def test_guest_guard_fails_before_mount(self):
        with patch.object(view.project, '_guest', side_effect=ValueError), patch.object(view, '_install') as mount:
            with self.assertRaises(ValueError):
                view.attach('mu-b-yes', collector=True)
            mount.assert_not_called()


if __name__ == '__main__':
    unittest.main()
