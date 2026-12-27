"""Only fake mount metadata. Never request a real mount in the test process."""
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

    def test_guest_guard_fails_before_mount(self):
        with patch.object(view.project, '_guest', side_effect=ValueError), patch.object(view, '_install') as mount:
            with self.assertRaises(ValueError):
                view.attach('mu-b-yes', collector=True)
            mount.assert_not_called()


if __name__ == '__main__':
    unittest.main()
