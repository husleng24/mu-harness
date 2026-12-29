"""Exercise only invented file snapshots with the real Git diff and apply programs."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'app/runtime'))
import check_delivery as delivery


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / 'copy'
        self.target = self.root / 'out' / 'delivery.patch'
        self.target.parent.mkdir()
        (self.work / 'lib').mkdir(parents=True)
        self.unit = self.work / 'lib/source'
        self.unit.write_bytes(b'keep user line\noriginal\n')
        (self.work / 'gone').write_bytes(b'remove\n')
        self.initial = delivery.freeze(self.work)
        self.votes = []
        self.notify = self.enterContext(patch.object(delivery.client, 'notify'))

    def change(self):
        self.unit.write_bytes(b'keep user line\nfixed\n')
        (self.work / 'lib/new file').write_bytes(b'added without newline')
        (self.work / 'gone').unlink()

    def approve(self, *proposal):
        self.votes.append(proposal)
        return True

    def export(self, vote=None):
        return delivery.export(self.initial, self.work, self.target, vote or self.approve)

    def test_independent_rebuild_and_exact_approval(self):
        self.change()
        self.unit.chmod(0o755)
        expected = delivery.freeze(self.work)
        frozen, data = self.export()
        self.assertEqual(frozen, expected)
        self.assertEqual(self.votes, [(self.initial.digest, frozen.digest, self.target.read_bytes())])
        self.assertEqual(data, self.target.read_bytes())
        self.assertEqual(data.count(b'diff --git '), 3)
        self.assertIn(b'No newline at end of file', data)
        self.assertEqual(delivery.freeze(self.work), expected)
        result = delivery.rebuild(self.initial, data, expected.digest)
        self.assertEqual(result.entries, expected.entries)
        self.assertNotEqual(result.identity, expected.identity)
        self.assertEqual(dict((k, b) for k, _, b in result.entries)['lib/source'],
                         b'keep user line\nfixed\n')
        self.notify.assert_called_once()

    def test_empty_or_unrepresentable(self):
        with self.assertRaises(ValueError):
            self.export()
        (self.work / 'empty').mkdir()
        with self.assertRaises(ValueError):
            self.export()
        self.change()
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.votes or self.target.exists())

    def test_rejection_and_ambiguous_reply(self):
        self.change()
        self.assertIsNone(self.export(lambda *_: False))
        for result in (1, 'yes', None):
            with self.assertRaises(ValueError):
                self.export(lambda *_: result)
        self.assertFalse(self.target.exists())
        self.notify.assert_not_called()

    def test_drift_after_vote(self):
        self.change()
        def drift(*_):
            self.unit.write_bytes(self.unit.read_bytes())
            return True
        with self.assertRaises(ValueError):
            self.export(drift)
        self.assertFalse(self.target.exists())

    def test_existing_and_late_target(self):
        self.change()
        self.target.write_bytes(b'private')
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.votes)
        self.target.unlink()
        def conflict(*_):
            self.target.write_bytes(b'private')
            return True
        with self.assertRaises(ValueError):
            self.export(conflict)
        self.assertEqual(self.target.read_bytes(), b'private')

    def test_late_parent(self):
        self.change()
        def conflict(*_):
            self.target.parent.rename(self.root / 'saved')
            self.target.parent.mkdir()
            return True
        with self.assertRaises(ValueError):
            self.export(conflict)
        self.assertFalse(self.target.exists())

    def test_wrong_root_or_nested_target(self):
        self.change()
        other = self.root / 'other'
        other.mkdir()
        delivery.freeze(self.work).install(other)
        with self.assertRaises(ValueError):
            delivery.export(self.initial, other, self.target, self.approve)
        self.target = self.work / 'lib/out.patch'
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.votes)

    def test_conflicting_leaf_spelling_or_link(self):
        self.change()
        (self.target.parent / 'Delivery.patch').symlink_to('/missing')
        with self.assertRaises((delivery.client.Stopped, ValueError)):
            self.export()
        self.assertFalse(self.votes)

    def test_patch_overflow_no_truncation(self):
        self.unit.write_bytes(b'X'*delivery.LIMIT)
        with self.assertRaisesRegex(ValueError, 'capacity'):
            self.export()
        self.assertFalse(self.votes or self.target.exists())

    def test_invalid_or_altered_patch(self):
        self.change()
        frozen, data = self.export()
        for bad in (b'', data[:-19], b'X'*(delivery.LIMIT+1), data.replace(b'+fixed', b'+other'),
                    data+b'\0', data+b'\nignored trailer\n', bytearray(data)):
            with self.assertRaises(ValueError):
                delivery.rebuild(self.initial, bad, frozen.digest)
        with self.assertRaises(ValueError):
            delivery.rebuild(self.initial, data, '0'*64)

    def test_no_project_or_user_git_configuration(self):
        self.change()
        with patch.dict(os.environ, dict(GIT_EXTERNAL_DIFF='/missing', GIT_DIR='/missing',
                                         GIT_CONFIG_GLOBAL='/missing', GIT_WORK_TREE='/missing')):
            self.export()

    def test_binary_or_symlink_is_not_published(self):
        self.unit.write_bytes(b'changed\0binary')
        with self.assertRaises(ValueError):
            self.export()
        self.unit.unlink()
        self.unit.symlink_to('/missing')
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.votes or self.target.exists())

    def test_root_needs_guest_and_dropped_credentials(self):
        # Inspect launch arguments only. Never invoke a privileged program.
        with patch.object(os, 'geteuid', return_value=0):
            with patch.object(delivery.supervisor, 'require_guest', side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    delivery._git(self.work)
            with patch.object(delivery.supervisor, 'require_guest') as check:
                argv, options = delivery._git(self.work)
                check.assert_called_once()
                self.assertEqual(argv[:2], ['/usr/bin/setpriv', '--nnp'])
                self.assertEqual((options['user'], options['group'], options['extra_groups']), (1000,1000,[]))

    def test_unavailable_program_and_unconfirmed_publication(self):
        self.change()
        with patch.object(delivery.subprocess, 'Popen', side_effect=OSError('no Git')):
            with self.assertRaises(OSError):
                self.export()
        self.assertFalse(self.votes)
        with patch.object(delivery.client, 'publish', side_effect=OSError('lost')) as publish:
            with self.assertRaises(OSError):
                self.export()
            publish.assert_called_once()
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main()
