"""Unprivileged simulations of a single supervised read. No guest or kernel watches."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_observation as obs


class Observation(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(obs, 'ROOT', self.folder))
        self.enterContext(patch.object(obs, 'UID', os.getgid()))
        self.enterContext(patch.object(os, 'fchown'))
        self.stream, self.sender = os.pipe()
        self.addCleanup(os.close, self.sender)
        self.addCleanup(os.close, self.stream)
        self.mark = Mock()
        self.watch = obs.Results(self.stream, self.mark)
        self.watch.expect('git status')
        self.file = obs._path('git status')
        self.mark.assert_called_once_with(self.file)
        self.addCleanup(self.cleanup)
        self.run = Mock(return_value=(3, b'x'*131072))

    def cleanup(self):
        for file in self.watch.files.values():
            file.close()

    def publish(self, script, fd):
        actual = os.fstat
        def identity(opened):
            row = list(actual(opened))
            row[4] = 0
            return os.stat_result(row)
        with patch.object(os, 'fstat', side_effect=identity):
            self.watch.publish(script, fd, self.run)

    def test_authenticated_argv_and_exact_inode_required_before_dispatch(self):
        with self.file.open('rb') as reader:
            with self.assertRaises(ValueError):
                self.publish('other', reader.fileno())
            with self.assertRaises(ValueError):
                self.watch.expect('git status')
            self.file.rename(self.folder/'old')
            self.file.write_bytes(b'')
            with self.assertRaises(ValueError):
                self.publish('git status', reader.fileno())
        self.run.assert_not_called()

    def test_whole_bounded_output_and_no_second_dispatch(self):
        with self.file.open('rb') as reader:
            self.publish('git status', reader.fileno())
            self.assertFalse(self.file.exists())
            self.assertEqual(reader.read(), b'\x03'+b'x'*131072)
            with self.assertRaises(ValueError):
                self.publish('git status', reader.fileno())
        self.run.assert_called_once_with('git status')

    def test_failure_retires_the_grant(self):
        self.run.side_effect = TimeoutError
        with self.file.open('rb') as reader:
            with self.assertRaises(TimeoutError):
                self.publish('git status', reader.fileno())
            self.assertEqual(reader.read(), b'')
        self.assertFalse(self.file.exists())
        self.assertFalse(self.watch.files)

    def test_kernel_denial_and_close_on_wrong_event_or_process(self):
        for who in (1, 1234):
            duplicate = os.open(self.file, os.O_RDONLY)
            os.write(self.sender, obs._EVENT.pack(24, 3, 0, 24, obs._OPEN_PERM, duplicate, who))
            with patch.object(os, 'write', return_value=8) as respond, self.assertRaises(ValueError):
                self.watch.handle(Mock(side_effect=ValueError), self.run)
            respond.assert_called_once_with(self.stream, obs._RESPONSE.pack(duplicate, 2))
            with self.assertRaises(OSError):
                os.fstat(duplicate)
        self.run.assert_not_called()

    def test_reader_refuses_no_result_or_changed_path(self):
        with self.assertRaises(ValueError):
            obs.read('git status')
        with self.assertRaises(FileNotFoundError):
            obs.read('not approved')
        path = obs._path('replaced')
        path.symlink_to(self.file)
        with self.assertRaises(OSError):
            obs.read('replaced')

    def test_mark_fails_before_a_reader_can_open(self):
        def fail(path):
            self.assertEqual(path.stat().st_mode & 0o777, 0)
            raise OSError
        self.mark.side_effect = fail
        with self.assertRaises(OSError):
            self.watch.expect('other')
        self.run.assert_not_called()

    def test_unclaimed_file_forces_failure_and_is_removed(self):
        root = self.folder/'private'
        syscalls = Mock()
        with patch.object(obs, 'ROOT', root), patch.object(obs.native_project, '_guest'), \
                patch.object(obs.native_shell, '_guest'), patch.object(obs.ctypes, 'CDLL', return_value=syscalls):
            syscalls.fanotify_init.return_value = os.dup(self.stream)
            syscalls.fanotify_mark.return_value = 0
            with self.assertRaisesRegex(ValueError, 'unclaimed'):
                with obs.monitor() as monitor:
                    monitor.expect('git status')
            self.assertFalse(root.exists())
            syscalls.fanotify_init.return_value = os.dup(self.stream)
            with patch.object(Path, 'rmdir', side_effect=OSError), self.assertRaises(OSError):
                with obs.monitor():
                    pass

    def test_short_permission_write_aborts_even_after_successful_execution(self):
        duplicate = os.open(self.file, os.O_RDONLY)
        os.write(self.sender, obs._EVENT.pack(24, 3, 0, 24, obs._OPEN_PERM, duplicate, 123))
        with patch.object(self.watch, 'publish') as publish, patch.object(os, 'write', return_value=7) as reply:
            with self.assertRaisesRegex(ValueError, 'unconfirmed'):
                self.watch.handle(lambda pid: 'git status', self.run)
        publish.assert_called_once_with('git status', duplicate, self.run)
        reply.assert_called_once_with(self.stream, obs._RESPONSE.pack(duplicate, 1))

    def test_no_guest_monitor_on_host(self):
        with patch.object(obs.native_project, '_guest', side_effect=ValueError), self.assertRaises(ValueError):
            with obs.monitor():
                self.fail('unexpected guest')


if __name__ == '__main__':
    unittest.main()
