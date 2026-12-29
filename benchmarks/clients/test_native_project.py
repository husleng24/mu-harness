"""Synthetic mounts, credentials, pipes and process doubles. Never launch a project."""
from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_project as native

project = native.project
MOUNT = '21 1 253:16 /study /mnt/app rw,nosuid,nodev,noexec - ext4 /dev/vdb rw'
INFO = MOUNT + ''.join(f'\n22 1 0:17 / /mnt/{folder} rw,nosuid - tmpfs tmpfs rw' for folder in
                      ('tmp', 'dev', 'dev/null', 'dev/zero', 'dev/random', 'dev/urandom'))
SCRIPT = 'printf "%s" "checked" | cat'


class Project(unittest.TestCase):
    def test_invalid_requests_never_reach_guest(self):
        with patch.object(native, '_guest') as guest:
            for script, ms, grant in [('', 1, False), ('字'*21846, 1, True), ('x'*65537, 1, False),
                                      ('x\0', 1, False), (b'x', 1, True), ('x', False, True),
                                      ('x', -1, True), ('x', 0, True), ('x', 120001, False),
                                      ('x', 120000, 1), ('x', 1, 'delivery')]:
                with self.assertRaises(ValueError):
                    native.run(script, ms, delivery=grant)
            guest.assert_not_called()

    def test_guard_requires_measured_study_input(self):
        with patch.object(project, '_guest') as guard, patch.object(project, '_baseline') as metadata, \
                patch.object(project, '_identity') as binding, patch.object(Path, 'read_text') as read:
            read.side_effect = ['r41\n', '1\n']
            native._guest()
            guard.assert_called_once()
            binding.assert_called_once_with(metadata.return_value)
            for values in [['other\n'], ['r41\n', '0']]:
                with self.assertRaises(ValueError):
                    read.side_effect = values
                    native._guest()
            self.assertEqual(binding.call_count, 1)

    def test_only_the_project_disk_without_extra_mounts(self):
        project._mounts(INFO)
        for invalid in [INFO.replace('vdb', 'vda'), INFO.replace('ext4', 'xfs'), INFO.replace('nodev,', ''),
                        INFO.replace('/study ', '/ '), INFO.replace('rw,', 'ro,'), INFO+'\n'+MOUNT,
                        INFO+'\n'+MOUNT.replace('/mnt/app ', '/mnt/app/.git '),
                        INFO.replace('/mnt/tmp ', '/mnt/other '), INFO.replace('/mnt/dev/null ', '/mnt/dev/zero ')]:
            with self.assertRaises(ValueError):
                project._mounts(invalid)

    def test_only_project_owned_real_directories(self):
        root = Mock(st_mode=0o40700, st_uid=1010, st_gid=1010, st_ino=2, st_dev=8)
        git = Mock(st_mode=0o40755, st_uid=1010, st_gid=1010, st_ino=3, st_dev=8)
        with patch.object(os, 'lstat', side_effect={'/app': root, '/app/.git': git}.__getitem__):
            self.assertEqual(project._worktree('/app'), (8, 2, 3))
            for item, attr, value in [(root, 'st_uid', 0), (root, 'st_gid', 1000), (root, 'st_mode', 0o40755),
                                      (git, 'st_mode', 0o120777), (git, 'st_mode', 0o40775),
                                      (git, 'st_dev', 4), (git, 'st_uid', 0)]:
                with patch.object(item, attr, value), self.assertRaises(ValueError):
                    project._worktree('/app')

    @contextmanager
    def child(self, delivery):
        mounts = {'/': True, '/app': delivery, '/app/.git': not delivery}
        self.libc = Mock()
        self.libc.mount.return_value = 0
        with patch.object(project, '_check_child') as self.guard, patch.object(project, '_drop') as self.drop, \
                patch.object(Path, 'read_text', return_value=INFO), patch.object(project, '_worktree') as self.tree, \
                patch.object(native, '_remaining') as self.deadline, patch.object(os, 'access') as self.access, \
                patch.object(os, 'statvfs', side_effect=lambda path: Mock(f_flag=int(mounts[path])*os.ST_RDONLY)):
            self.access.side_effect = lambda path, mode: not mounts[path]
            yield lambda: native._enter(self.libc, 'original', delivery, 9000)

    def test_worktree_and_git_are_never_writable_together(self):
        git = b'/mnt/app/.git'
        for delivery in (False, True):
            with self.child(delivery) as enter:
                enter()
                self.guard.assert_called_once_with(self.libc, 'original')
                self.assertEqual(self.libc.mount.call_args_list,
                                 [call(git, git, None, 4096, None),
                                  call(None, b'/mnt/app' if delivery else git, None, 4143, None)])
                self.drop.assert_called_once()
                self.assertEqual(self.tree.call_args_list, [call('/mnt/app'), call('/app')])
                self.deadline.assert_called_once_with(9000)
            for failed in [[-1], [0, -1]]:
                with self.child(delivery) as enter, self.assertRaises(ValueError):
                    self.libc.mount.side_effect = failed
                    enter()
                self.drop.assert_not_called()
            with self.child(delivery) as enter, self.assertRaises(ValueError):
                self.tree.side_effect = [(8, 2, 3), (8, 2, 4)]
                enter()
            with self.child(delivery) as enter, self.assertRaises(ValueError):
                self.access.side_effect = [True, True]
                enter()

    def test_launch_has_no_client_io_and_returns_real_nonzero_status(self):
        with patch.object(native, '_guest'), patch.object(native, '_remaining'), patch.object(sys, 'stdin') as source, \
                patch.object(project, '_isolate', return_value=('libc', 'original')), patch.object(native, '_enter') as gate, \
                patch.object(subprocess, 'call') as launch, patch.object(os, 'write', return_value=1) as result:
            for mode in ('work', 'delivery'):
                source.buffer.read.return_value = SCRIPT.encode()
                launch.return_value = 125
                native._helper(mode, 9900)
                source.buffer.read.assert_called_with(65537)
                args, opts = launch.call_args
                self.assertEqual(args[0], ['/bin/bash', '--noprofile', '--norc', '-o', 'pipefail', '-c', '--',
                                           SCRIPT.encode()])
                self.assertEqual((opts['stdin'], opts['stdout'], opts['stderr']), (subprocess.DEVNULL, 2, 2))
                self.assertTrue(opts['close_fds'])
                self.assertEqual(opts['env']['GIT_ALLOW_PROTOCOL'], '')
                self.assertEqual(set(opts['env']), set(project._environment()) |
                                 {f'GIT_CONFIG_{field}_{index}' for field in ('KEY', 'VALUE') for index in (2, 3)})
                opts['preexec_fn']()
                gate.assert_called_with('libc', 'original', mode == 'delivery', 9900)
                result.assert_called_with(1, b'\x7d')
            launch.return_value = -9
            with self.assertRaises(ValueError):
                native._helper(mode, 9900)
            self.assertEqual(result.call_count, 2)

    def capture(self, chunks, code=b'\0', rc=0):
        proc = Mock()
        proc.stderr.fileno.return_value = 7
        proc.wait.return_value = rc
        proc.stdout.read.return_value = code
        with patch.object(native.selectors, 'DefaultSelector'), patch.object(os, 'read', side_effect=chunks), \
                patch.object(os, 'set_blocking'), patch.object(native, '_remaining', return_value=1):
            return native._result(proc, 9900)

    def test_output_limit_and_trusted_status_are_independent(self):
        block = b'x' * 65536
        self.assertEqual(self.capture([block, block, b''], b'\xff'), (255, block*2))
        with self.assertRaises(OverflowError):
            self.capture([block, block, b'x'])
        for code, rc in [(b'', 0), (b'\0', 1), (b'\0\0', 0), (None, 0)]:
            with self.assertRaises(ValueError):
                self.capture([b'\0', b''], code, rc)

    @contextmanager
    def action(self):
        with patch.object(native, '_guest'), patch.object(project, 'GROUP') as self.group, \
                patch.object(project, '_limits') as self.limits, patch.object(project, '_drain') as self.drain, \
                patch.object(native, '_result', return_value=(12, b'private')) as self.receipt, \
                patch.object(os, 'memfd_create', create=True, return_value=8), \
                patch.object(os, 'fdopen', return_value=BytesIO()) as self.storage, \
                patch.object(subprocess, 'Popen') as self.start, patch.object(native.time, 'monotonic_ns', return_value=1):
            self.process = self.start.return_value
            self.process.poll.return_value = 0
            yield

    def test_action_uses_one_deadline_and_releases_only_after_drain(self):
        for delivery in (False, True):
            with self.action():
                self.assertEqual(native.run(SCRIPT, 120000, delivery=delivery), (12, b'private'))
                self.limits.assert_called_once_with(native.LIMITS)
                argv, = self.start.call_args.args
                self.assertEqual(argv[-2:], ['delivery' if delivery else 'work', '120000000001'])
                self.assertNotIn(SCRIPT, str(self.start.call_args))
                self.assertTrue(self.start.call_args.kwargs['close_fds'])
                self.assertTrue(self.storage.return_value.closed)
                self.receipt.assert_called_once_with(self.process, 120000000001)
                self.drain.assert_called_once()
            with self.action(), self.assertRaises(OSError):
                self.drain.side_effect = OSError('drain')
                native.run(SCRIPT, 1, delivery=delivery)

    def test_failures_stop_no_replay_and_kill_unfinished_helper(self):
        with self.action(), self.assertRaises(TimeoutError):
            self.process.poll.return_value = None
            self.receipt.side_effect = TimeoutError
            native.run(SCRIPT, 1)
        self.process.kill.assert_called_once()
        self.process.wait.assert_called_once()
        self.drain.assert_called_once()
        with self.action(), self.assertRaises(OSError):
            self.start.side_effect = OSError('launch')
            native.run(SCRIPT, 1)
        self.assertEqual(self.start.call_count, 1)
        self.drain.assert_called_once()
        with self.action(), self.assertRaises(TimeoutError):
            native.time.monotonic_ns.side_effect = [1, 1, 1000001]
            native.run(SCRIPT, 1)
        self.drain.assert_called_once()
        with self.action(), self.assertRaises(TimeoutError):
            native.time.monotonic_ns.side_effect = [1, 1000001]
            native.run(SCRIPT, 1)
        self.start.assert_not_called()
        self.drain.assert_called_once()


if __name__ == '__main__':
    unittest.main()
