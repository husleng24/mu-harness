"""Exercise only plain temporary files and inert terminal records."""
from pathlib import Path
import os
import tempfile
import unittest

import edit_job as job


class EditJob(unittest.TestCase):
    def test_snapshot_verifies_original_bytes_modes_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'.git').mkdir()
            head = root/'.git/HEAD'
            head.write_bytes(b'main')
            link = root/'link'
            link.symlink_to('missing')
            clean = job.snapshot(root)
            token = 'a'*32
            self.assertEqual(job.compare(root, clean, token, False), 0)
            note = root/'.mu-control-note'
            with self.assertRaises(ValueError):
                job.compare(root, clean, token, True)
            note.write_bytes(b'approved readback '+token.encode()+b'\n')
            self.assertEqual(job.compare(root, clean, token, True), 1)
            with self.assertRaises(ValueError):
                job.compare(root, clean, token, False)
            for target in (head, note):
                raw, mode = target.read_bytes(), target.stat().st_mode
                target.write_bytes(raw+b'x')
                with self.assertRaises(ValueError):
                    job.compare(root, clean, token, True)
                target.write_bytes(raw)
                target.chmod(mode | 0o100)
                with self.assertRaises(ValueError):
                    job.compare(root, clean, token, True)
                target.chmod(mode)
            link.unlink()
            link.symlink_to('other')
            with self.assertRaises(ValueError):
                job.compare(root, clean, token, True)

    def test_reject_special_files_without_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkfifo(Path(tmp)/'fifo')
            with self.assertRaises(ValueError):
                job.snapshot(Path(tmp))

    def test_terminal_requires_matching_denial_and_cleanup(self):
        rows = (b'OBS 2 1 1 2 0\nOBS 4 3 1 1 20\n'
                b'ATTEMPT stage=result seq=6 posts=3 replies=3 allowed=1 denied=1 '
                b'channel_failed=0 closed=1 completed=1\n')
        job.terminal(rows, False)
        for bad in [rows.replace(b'2 0', b'0 0'), rows+rows, rows.replace(b'closed=1', b'closed=0'),
                    rows.replace(b'4 3', b'3 4'), rows.replace(b'allowed=1', b'allowed=2')]:
            with self.assertRaises(ValueError):
                job.terminal(bad, False)

    def test_ordered_readback_and_frozen_receipts(self):
        import runner_client as runner
        lines = ['HOST_GUEST x86_64 kvm', 'Linux machine x86_64 GNU/Linux',
                 'BUILD mu-a '+'a'*64, 'BUILD mu-b '+'b'*64,
                 'JOINT_DISKS=verified', 'DISK=/dev/vda RO=1 SECTORS=12',
                 'WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880']
        frozen = []
        for name, allow in job.CASES:
            tag = job.label(name, allow)
            facts = dict(requests=3, allowed=1+int(allow), denied=int(not allow),
                         write_status='ok' if allow else 'denied', read_status='ok' if allow else 'error',
                         read_code='none' if allow else 'read_open',
                         request_sha256=[s*64 for s in 'abc'], reply_sha256=[s*64 for s in 'def'])
            lines.append('EDIT_CLOSED '+tag+' '+runner.v.canonical(facts))
            frozen.append('EDIT_FROZEN '+tag+' '+str(int(allow)))
        lines += ['EDIT_BASE 12 '+'f'*64, *frozen, 'EDIT_DETACHED=1', 'WORK_JOB_EXIT=0',
                  'WORKSPACE_UNMOUNTED=1', 'memory.peak', '1000', 'pids.peak', '5', 'cpu.stat',
                  'usage_usec 100', 'cgroup.events', 'populated 0', 'frozen 0', 'GUEST_EXIT=0',
                  'HOST_ELAPSED_MS 3000']
        self.assertEqual(runner.edit_report(lines, 12)['simulated_requests'], 12)
        for initial, changed in [('mu-b-yes 1', 'mu-b-yes 0'), ('"denied":1', '"denied":0'),
                                 ('populated 0', 'populated 1'), ('EDIT_DETACHED=1', 'EDIT_DETACHED=0'),
                                 ('GUEST_EXIT=0', 'GUEST_EXIT=1'), ('WORKSPACE_UNMOUNTED=1', 'missing')]:
            with self.subTest(initial=initial), self.assertRaises(ValueError):
                runner.edit_report([s.replace(initial, changed) for s in lines], 12)
