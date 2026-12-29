"""Synthetic file and transcript controls. No command, account or guest."""
import base64
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery_job as job
import runner_delivery as runner

v = runner.v
SPEC = dict(identity=dict(head='a'*40, tree='b'*40, disk_sha256='c'*64), disk=dict(bytes=1024))


def transcript():
    lines = ['JOINT_DISKS=verified', 'DISK=/dev/vda RO=1 SECTORS=2',
             'WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=5242880']
    records = []
    for i, (name, allow) in enumerate(job.edit.CASES):
        tag = job.edit.label(name, allow)
        tip = str(i+1)*40 if allow else None
        facts = dict(requests=4, allowed=2+int(allow), denied=int(not allow),
                     write_status='ok', read_status='ok', commit_status='ok' if allow else 'denied', tip=tip,
                     request_sha256=[v.sha(f'q{i}-{n}'.encode()) for n in range(4)],
                     reply_sha256=[v.sha(f'r{i}-{n}'.encode()) for n in range(4)])
        lines.append(f'DELIVERY_VIEW {tag} view-client')
        if allow:
            lines.append('DELIVERY_APPROVED')
        lines.append(f'DELIVERY_CLOSED {tag} '+v.canonical(facts))
        records.append(f'DELIVERY_FROZEN {tag} 182 ' + 'd'*64+' '+str(i)*64)
        records.append(f'DELIVERY_VIEW {tag} view-collector')
        payload = b'bytes-'+tag.encode()
        data = base64.b64encode(payload).decode() if allow else '-'
        receipt = dict(status='collected' if allow else 'no_commit', base=SPEC['identity']['head'],
                       tip=tip or SPEC['identity']['head'], tree='e'*40 if allow else SPEC['identity']['tree'],
                       patch_sha256='f'*64 if allow else '', bundle_sha256=v.sha(payload) if allow else '')
        records.append(f'DELIVERY_COLLECTED {tag} '+v.canonical(receipt)+' '+data)
    return lines+records+['DELIVERY_DETACHED=1', 'WORK_JOB_EXIT=0', 'WORKSPACE_UNMOUNTED=1']


class Delivery(unittest.TestCase):
    def test_denial_requires_an_exact_repository_plus_the_new_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'.git').mkdir()
            item = root/'.git/index'
            item.write_bytes(b'base')
            source = root/'source'
            source.write_bytes(b'original')
            baseline = job.edit.snapshot(root)
            token = 'a'*32
            note = root/job.fixture.PATH
            note.write_bytes(f'approved readback {token}\n'.encode())
            note.chmod(0o600)
            args = root, baseline, token, os.getuid()
            self.assertEqual(job.change(*args, False), hashlib.sha256(note.read_bytes()).hexdigest())
            with self.assertRaises(ValueError):
                job.change(*args, True)
            note.chmod(0o644)
            with self.assertRaises(ValueError):
                job.change(*args, False)
            note.chmod(0o600)
            item.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                job.change(*args, False)
            job.change(*args, True)
            source.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                job.change(*args, True)
            source.write_bytes(b'original')
            note.write_bytes(b'unapproved')
            with self.assertRaises(ValueError):
                job.change(*args, True)

    def test_exact_terminal_votes(self):
        raw = (b'OBS 2 1 1 0 23\nOBS 4 3 1 0 35\nOBS 6 5 1 2 0\n'
               b'ATTEMPT stage=result seq=8 posts=4 replies=4 allowed=2 denied=1 '
               b'channel_failed=0 closed=1 completed=1\n')
        job.terminal(raw, False)
        for wrong in (raw+raw, raw.replace(b'6 5', b'5 6'), raw.replace(b'1 2 0', b'1 0 0'),
                      raw.replace(b'closed=1', b'closed=0'), raw.replace(b'denied=1', b'denied=0')):
            with self.assertRaises(ValueError):
                job.terminal(wrong, False)

    @patch.object(runner.runner_commit, 'verify', return_value=dict(log_sha256='d'*64))
    def test_only_confirmed_collections_go_to_clean_graders(self, verify):
        with tempfile.TemporaryDirectory() as tmp:
            report = runner.review(transcript(), tmp, SPEC)
            self.assertFalse(os.listdir(tmp))
        self.assertEqual([c.args[3] for c in verify.call_args_list], [b'bytes-mu-a-yes', b'bytes-mu-b-yes'])
        self.assertEqual([row['collection'] for row in report['controls']], ['no_commit', 'collected']*2)
        self.assertNotIn('bytes-mu', v.canonical(report))

    @patch.object(runner.runner_commit, 'verify')
    def test_missing_or_conflicting_evidence_aborts_before_grading(self, verify):
        complete = '\n'.join(transcript())
        with tempfile.TemporaryDirectory() as tmp:
            for before, after in [('view-client', 'view-collector'), ('UNMOUNTED=1', 'UNMOUNTED=0'), ('DELIVERY_APPROVED', ''),
                                  ('"allowed":2', '"allowed":3'), ('no_commit', 'empty_commit'),
                                  ('"tip":"'+('2'*40), '"tip":"'+('8'*40)), ('"tip":null', '"tip":false'),
                                  (' -\n', ' Yg==\n'), ('Ynl0ZXMt', 'YmFkYWJj'), ('d'*64, 'e'*64)]:
                with self.subTest(before=before):
                    self.assertIn(before, complete)
                    changed = complete.replace(before, after, 1).splitlines()
                    with self.assertRaises(ValueError):
                        runner.review(changed, tmp, SPEC)
            self.assertFalse(os.listdir(tmp))
        verify.assert_not_called()


if __name__ == '__main__':
    unittest.main()
