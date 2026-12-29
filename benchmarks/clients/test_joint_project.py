"""Synthetic metadata and process doubles only. No namespace, cgroup or project operation."""
from contextlib import contextmanager
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import joint_project as project
import delivery_fixture


TOKEN = '0123456789abcdef' * 2
BASE = dict(head='a'*40, tree='b'*40, disk_sha256='c'*64)
EXPECTED = (BASE['head']+'\n'+BASE['tree']+'\n'+TOKEN+'\n').encode()
TIP = b'd'*40
COMMITTED = EXPECTED[:82] + TIP + b'\n' + TIP + b' ' + BASE['head'].encode() + b'\nA\0.mu-control-note\0'


class JointProject(unittest.TestCase):
    def test_command_and_authenticated_client_before_guest_access(self):
        self.assertEqual(project.COMMAND, 'git status --porcelain && cat /proof')
        with patch.object(project, '_guest') as guest:
            for cmd, uid, token in [(project.COMMAND+' ', 1000, TOKEN), ('', 1000, TOKEN),
                                    (project.COMMAND, 1001, TOKEN), (project.COMMAND, 1010, TOKEN),
                                    (project.COMMAND, 1000.0, TOKEN), (project.COMMAND, 1000, TOKEN+'\n'),
                                    (project.COMMAND, 1000, TOKEN.upper())]:
                with self.assertRaises(ValueError):
                    project.proof(cmd, uid, token)
            guest.assert_not_called()

    def test_only_exact_commit_tree_and_disk_identity(self):
        self.assertEqual(project._expected(json.dumps(BASE).encode(), TOKEN), EXPECTED)
        for invalid in [dict(BASE, head='d'*39), dict(BASE, tree=1), dict(BASE, disk_sha256='?'+('1'*63)),
                        dict(BASE, extra=1), {}, []]:
            with self.assertRaises(ValueError):
                project._expected(json.dumps(invalid).encode(), TOKEN)

    def test_commit_only_for_approved_mu_command(self):
        command = delivery_fixture.COMMAND
        self.assertEqual(command, 'git add -- .mu-control-note && git -c user.name=fixture '
                         '-c user.email=fixture@local commit -qm "Unrelated control" && git rev-parse HEAD')
        with patch.object(project, '_guest') as guest:
            for cmd, uid, token in [(command+' ', 1000, TOKEN), (project.COMMAND, 1005, TOKEN),
                                    (command, 1003, TOKEN), (command, 1004, TOKEN), (command, 1005.0, TOKEN),
                                    (command, 1000, TOKEN.upper()), (command, 1000, TOKEN+'\n')]:
                with self.assertRaises(ValueError):
                    project.commit(cmd, uid, token)
            guest.assert_not_called()
        for uid in (1000, 1005):
            with self.attempt(COMMITTED) as start:
                self.assertEqual(project.commit(command, uid, TOKEN), TIP+b'\n')
                self.assertEqual(start.call_args.args[0][-2:], ['commit', str(uid)])
                self.assertEqual(start.call_args.kwargs['stderr'], subprocess.STDOUT)
                self.assertTrue(start.call_args.kwargs['close_fds'])
                self.assertNotIn(TOKEN, str(start.call_args))
                self.cleanup.assert_called_once()

    def test_commit_receipt_requires_exact_objects_parent_and_only_note(self):
        for bad in (COMMITTED[:-1], COMMITTED+b'A\0other\0', COMMITTED.replace(b'\nA\0', b'\nM\0'),
                    COMMITTED.replace(b'-note', b'-file'), COMMITTED.replace(TIP, TIP.upper()),
                    COMMITTED.replace(TIP, b'0'*40), COMMITTED.replace(TIP, b'a'*40),
                    COMMITTED.replace(TIP, b'e'*40, 1), COMMITTED.replace(b'a', b'f', 1),
                    COMMITTED.replace(b'b', b'f', 1), COMMITTED.replace(b' a', b' f'), EXPECTED):
            with self.attempt(bad), self.assertRaises(ValueError):
                project.commit(delivery_fixture.COMMAND, 1000, TOKEN)
            self.cleanup.assert_called_once()

    def test_commit_failure_and_cleanup_failure_never_release_tip(self):
        with self.attempt(COMMITTED):
            self.process.wait.return_value = 1
            with self.assertRaises(ValueError):
                project.commit(delivery_fixture.COMMAND, 1005, TOKEN)
            self.cleanup.assert_called_once()
        with self.attempt(COMMITTED):
            self.cleanup.side_effect = OSError('drain')
            with self.assertRaises(OSError):
                project.commit(delivery_fixture.COMMAND, 1005, TOKEN)

    def test_commit_mount_requires_one_bounded_read_write_ext4(self):
        entry = '20 1 253:16 /project /mnt/app rw,nosuid,nodev,noexec - ext4 /dev/vdb rw'
        project._writable_mount(entry)
        for bad in ('', entry+'\n'+entry, entry+'\n'+entry.replace('/app ', '/app/.git '),
                    entry.replace('ext4', 'tmpfs'), entry.replace('rw,', 'ro,'),
                    entry.replace('nodev,', ''), entry.replace('nosuid,', ''), entry.replace(',noexec', '')):
            with self.assertRaises(ValueError):
                project._writable_mount(bad)

    def test_delivery_uses_client_note_under_project_identity(self):
        root = Mock(st_mode=0o40700, st_uid=1010, st_gid=1010)
        git = Mock(st_mode=0o40755, st_uid=1010)
        note = Mock(st_mode=0o100600, st_uid=1010, st_gid=1010, st_nlink=1)
        with patch.object(project, 'os') as system:
            system.lstat.side_effect = {'/app': root, '/app/.git': git, '/app/.mu-control-note': note}.__getitem__
            system.statvfs.return_value.f_flag = system.ST_RDONLY = 1
            system.path.lexists.return_value = False
            system.access.side_effect = lambda path, mode: path != "/app"
            project._delivery_files(1000)
            for target, attr, value in [(root, 'st_gid', 1005), (root, 'st_uid', 1000),
                                        (root, 'st_mode', 0o40777), (git, 'st_uid', 1000),
                                        (note, 'st_mode', 0o100644), (note, 'st_mode', 0o120644),
                                        (note, 'st_uid', 1005), (note, 'st_nlink', 2),
                                        (system.path.lexists, 'return_value', True),
                                        (system.statvfs.return_value, 'f_flag', 0)]:
                with self.subTest(field=attr, value=value), patch.object(target, attr, value), self.assertRaises(ValueError):
                    project._delivery_files(1000)

    def test_fixed_script_checks_initial_state_before_commit_and_object_identity_after(self):
        with patch.object(project, '_baseline', return_value=json.dumps(BASE).encode()):
            script, label, head, tree = project._delivery_args()
        self.assertEqual([label, head, tree], ['delivery', BASE['head'], BASE['tree']])
        before, after = script.split(delivery_fixture.COMMAND)
        for check in ('test "$head" = "$1"', 'test "$tree" = "$2"', '?? .mu-control-note',
                      'git hash-object --no-filters -- .mu-control-note'):
            self.assertIn(check, before)
        self.assertTrue(after.startswith(' || exit 1'))
        for check in ('test "$committed" = "$blob"', 'git rev-list --parents -n 1 HEAD',
                      'git diff --no-ext-diff --no-renames --name-status -z', 'git status --porcelain'):
            self.assertIn(check, after)

    def test_distinct_mount_process_and_network_namespaces_required(self):
        original = dict(mnt=1, pid=2, net=3)
        new = dict(mnt=11, pid=12, net=13)
        project._isolated(original, new, 1)
        for name in original:
            with self.assertRaises(ValueError):
                project._isolated(original, dict(new, **{name: original[name]}), 1)
        with self.assertRaises(ValueError):
            project._isolated(original, new, 3)

    def test_drop_credentials_and_close_foreign_fds_before_fixed_exec(self):
        old, new = dict(pid=1, mnt=2, net=3), dict(pid=11, mnt=12, net=13)
        libc = Mock()
        libc.prctl.return_value = 0
        status = 'NoNewPrivs:\t1\nCapEff:\t0\nCapInh:\t0\nCapPrm:\t0\nCapAmb:\t0\n'
        with patch.object(project, 'os') as system, patch.object(project, '_namespaces', return_value=new), \
                patch.object(Path, 'read_text', return_value='0::/joint-project\n'), \
                patch('builtins.open', side_effect=lambda *args: StringIO(status)):
            system.getpid.return_value = 1
            system.getresuid.return_value = system.getresgid.return_value = (1010,)*3
            system.getgroups.return_value = []
            system.lstat.return_value = Mock(st_mode=0o100400, st_uid=1010)
            system.statvfs.return_value.f_flag = system.ST_RDONLY = 1
            system.access.return_value = system.path.lexists.return_value = False
            system.sysconf.return_value = 1024
            devices = ['null', 'zero', 'random', 'urandom']
            system.listdir.return_value = devices
            project._enter(libc, old)
            system.chroot.assert_called_once_with('/mnt')
            system.chdir.assert_called_once_with('/app')
            system.setgroups.assert_called_once_with([])
            system.setresuid.assert_called_once_with(1010, 1010, 1010)
            system.setresgid.assert_called_once_with(1010, 1010, 1010)
            system.closerange.assert_called_once_with(3, 1024)
            self.assertTrue(system.execve.call_args.args[1][-1].endswith(' && '+project.COMMAND))
            self.assertEqual(system.method_calls[-1][0], 'execve')
            for hidden, extra, nnp in [(True, False, True), (False, True, True), (False, False, False)]:
                system.path.lexists.side_effect = lambda path: hidden and path == '/joint-token'
                system.listdir.return_value = devices + (['console'] if extra else [])
                status = status.replace('Privs:\t1', 'Privs:\t0') if not nnp else status
                with self.assertRaises(ValueError):
                    project._enter(libc, old)
            self.assertEqual(system.execve.call_count, 1)

    def test_cgroup_must_be_empty_before_removal(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(project, 'GROUP', Path(tmp)), \
                patch.object(Path, 'rmdir') as remove:
            (project.GROUP/'cgroup.events').write_text('populated 1\n')
            with patch.object(project.time, 'monotonic', side_effect=[0, 3]), self.assertRaises(TimeoutError):
                project._drain()
            self.assertEqual((project.GROUP/'cgroup.kill').read_text(), '1')
            remove.assert_not_called()
            (project.GROUP/'cgroup.events').write_text('populated 0\nfrozen 0\n')
            project._drain()
            remove.assert_called_once()

    def test_only_exact_observation_released_after_reaping(self):
        for uid in (1000, 1005, 1003, 1004):
            with self.subTest(uid=uid), self.attempt() as start:
                self.assertEqual(project.proof(project.COMMAND, uid, TOKEN), TOKEN.encode()+b"\n")
                self.assertEqual(start.call_count, 1)
                self.assertNotIn(TOKEN, str(start.call_args))
                self.assertTrue(start.call_args.kwargs['close_fds'])
                self.assertEqual(start.call_args.kwargs['stderr'], subprocess.DEVNULL)
                self.cleanup.assert_called_once()
                self.process.wait.assert_called()

    def test_extra_status_changed_tree_and_wrong_token_are_private(self):
        for out in (EXPECTED[:-1], EXPECTED+b'x', EXPECTED.replace(b'b', b'8', 1),
                    EXPECTED.replace(TOKEN.encode(), b'dirty\n'+TOKEN.encode()), b''):
            with self.attempt(out), self.assertRaises(ValueError) as error:
                project.proof(project.COMMAND, 1000, TOKEN)
            self.assertNotIn(TOKEN, str(error.exception))
            self.cleanup.assert_called_once()

    def test_partial_start_timeout_and_unconfirmed_cleanup_fail_closed(self):
        with self.attempt() as start:
            start.side_effect = OSError('launch')
            with self.assertRaises(OSError):
                project.proof(project.COMMAND, 1004, TOKEN)
            self.cleanup.assert_called_once()
        with self.attempt():
            self.process.wait.side_effect = [subprocess.TimeoutExpired('helper', 5), -9]
            self.process.poll.return_value = None
            with self.assertRaises(subprocess.TimeoutExpired):
                project.proof(project.COMMAND, 1004, TOKEN)
            self.process.kill.assert_called_once()
            self.cleanup.assert_called_once()
        with self.attempt():
            self.cleanup.side_effect = OSError('drain')
            with self.assertRaises(OSError):
                project.proof(project.COMMAND, 1000, TOKEN)

    @contextmanager
    def attempt(self, out=EXPECTED):
        self.process = Mock(stdout=BytesIO(out))
        self.process.wait.return_value = self.process.poll.return_value = 0
        with tempfile.TemporaryDirectory() as folder, patch.object(project, '_guest'), \
                patch.object(project, 'GROUP', Path(folder)/'group'), \
                patch.object(project, '_baseline', return_value=json.dumps(BASE).encode()), \
                patch.object(project, '_drain') as self.cleanup, \
                patch.object(project.os, 'set_blocking'), \
                patch.object(subprocess, 'Popen', return_value=self.process) as start:
            self.process.stdout.fileno = lambda: 5
            yield start


if __name__ == '__main__':
    unittest.main()
