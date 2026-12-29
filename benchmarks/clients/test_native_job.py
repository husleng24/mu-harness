"""Offline fixtures for the supervisor. No project, mount or client process starts."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import native_job as job


def proposal(request, mode, name, args=b'{}'):
    return b'%d %s %d ' % (request, mode, len(name))+name+args


class Job(unittest.TestCase):
    def test_grants_do_not_cross_tools_or_requests(self):
        for row, last in [(proposal(0, b'approve', b'open'), -1), (proposal(1, b'open', b'open'), 0),
                          (proposal(1, b'execute', b'read_file'), 0), (proposal(4, b'git', b'write_file'), 0),
                          (proposal(4, b'approve', b'bash'), 1), (proposal(4, b'execute', b'bash'), 1),
                          (proposal(3, b'approve', b'start_process'), 1), (proposal(2, b'approve', b'read_file'), 2)]:
            with self.assertRaises(ValueError):
                job.decision(row, last)

    def gates(self, packets):
        local = Mock()
        local.recv.side_effect = packets
        local.send.return_value = 1
        self.clock = 0
        self.enterContext(patch.object(job.time, 'monotonic_ns', return_value=self.clock))
        self.enterContext(patch.object(job.os.path, 'lexists', return_value=False))
        self.enterContext(patch.object(job.project, 'GROUP')).exists.return_value = False
        self.snapshot = self.enterContext(patch.object(job, 'revision'))
        self.grant = self.enterContext(patch.object(job.native_shell, 'Approval'))
        self.dispatch = self.grant.return_value.__enter__.return_value.dispatch
        self.dispatch.return_value = (0, 41)
        return local

    def test_edit_measured_before_permission_for_next_exchange(self):
        local = self.gates([proposal(0, b'open', b'open'), proposal(2, b'approve', b'apply_edits'), b'ready', b''])
        self.snapshot.side_effect = ['a'*64, 'b'*64]
        changes, commands = job.supervise(local, 1000, None, 'base', 100)
        self.assertEqual(changes, {'2': dict(before_sha256='a'*64, after_sha256='b'*64)})
        self.assertEqual(commands, {})
        self.assertEqual(local.send.call_count, 3)
        self.grant.assert_not_called()

    def test_stop_if_measurement_fails(self):
        local = self.gates([proposal(0, b'open', b'open'), proposal(2, b'approve', b'write_file'), b'ready'])
        self.snapshot.side_effect = ['a'*64, TimeoutError()]
        with self.assertRaises(TimeoutError):
            job.supervise(local, 1000, None, 'base', 100)
        self.assertEqual(local.send.call_count, 2)

    def test_delivery_and_ordinary_disjoint(self):
        for mode in (b'execute', b'git', b'deny'):
            args = b'{"command":"git status","cwd":"."}'
            local = self.gates([proposal(0, b'open', b'open'), proposal(2, mode, b'bash', args), b''])
            self.snapshot.return_value = 'c'*64
            _, commands = job.supervise(local, 1000, SimpleNamespace(pid=12), 'base', 100)
            self.grant.assert_called_once_with(1000, 12, args, mode != b'deny', 100)
            if mode == b'deny':
                self.dispatch.assert_not_called()
                self.assertFalse(commands)
            else:
                self.assertEqual(self.dispatch.call_args.args[0].keywords, {'delivery': mode == b'git'})
                self.assertEqual(commands['2'], dict(mode=mode.decode(), status=0, bytes=41))

    def test_clean_start_requires_exact_head_tree_and_no_other_output(self):
        start = dict(head='a'*40, tree='b'*40)
        raw = (start['head']+'\n'+start['tree']+'\n').encode()
        with patch.object(job.native_project, 'run') as run, patch.object(job.project, 'GROUP') as group:
            group.exists.return_value = False
            run.return_value = (0, raw)
            job.clean_start(start)
            for status, data in [(1, raw), (0, raw+b'changed\n'), (0, raw[:-1]), (0, raw.upper())]:
                run.return_value = status, data
                with self.assertRaises(ValueError):
                    job.clean_start(start)


if __name__ == '__main__':
    unittest.main()
