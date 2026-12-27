"""Synthetic desktop calibration. No real assignment, connection, journal or key."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import calibration_driver as c


class Desktop(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.private/'control'
        self.folder.mkdir(mode=0o700)
        self.key = self.folder/'endpoint.key'
        self.key.touch()
        self.args = self.private, self.folder, 'V2', self.private/'sealed', self.private/'local', self.private/'archive'
        self.spec = dict(slot='V2', id='fake-private')
        self.plan = dict(plan_sha256='a'*64, versions={'C':dict(commit='c'*40)})
        self.checks = {'R40/C/linux/candidate': {}}
        self.trials = {f'R40/D{n}/C':[dict(success=False)] for n in (1, 2, 3)}
        self.enterContext(patch.object(c.v, '_review', return_value=({}, self.plan, self.checks, self.trials, [])))
        self.book = self.enterContext(patch.object(c.d.journal, 'Journal')).return_value
        self.book.closed_history.return_value = []
        self.select = self.enterContext(patch.object(c.catalog, 'grader_input', return_value=self.spec))
        self.grades = self.enterContext(patch.object(c.catalog, 'grader_result', return_value=dict(rows=['nop','oracle'])))
        self.enterContext(patch.object(c.d.linked_host.endpoint, 'private', return_value=(None, self.key)))
        self.link = self.enterContext(patch.object(c.d.linked_host, 'connection'))
        self.proof = dict(ready=dict(run='1234'), linked=dict(cleanup=True), deployment=dict(head='e'*40))
        self.endpoint = self.enterContext(patch.object(c.d, 'verified_endpoint',
            return_value=(self.proof['ready'], self.proof['deployment'])))
        self.send = self.enterContext(patch.object(c.heldout_link, 'calibrate',
            return_value=(b'{"rows":["nop","oracle"]}', dict(run='1234'))))

    def test_release_once_and_review_only_after_matching_closure(self):
        c.run(*self.args)
        self.assertFalse(self.key.exists())
        self.endpoint.assert_called_once_with(self.folder, 'V2', 'calibration', self.plan, closed=False)
        self.send.assert_called_once_with(self.link.return_value, self.spec)
        self.endpoint.return_value = self.proof
        with self.assertRaises(ValueError):
            c.run(*self.args)
        self.send.assert_called_once()
        result = c.review(*self.args)
        self.assertEqual(result['details']['grade_V2'], self.grades.return_value)
        self.assertNotIn('fake-private', c.v.canonical(result))
        self.assertEqual(result['hosted'], dict(self.proof, pair_sha256=c.v.object_digest(self.grades.return_value)))
        self.grades.assert_called_with(self.plan, self.spec, b'{"rows":["nop","oracle"]}')
        pair = self.folder/'pair.json'
        original = pair.read_bytes()
        pair.write_bytes(b'{"rows":["oracle","nop"]}')
        with self.assertRaises(ValueError):
            c.review(*self.args)
        pair.write_bytes(original)
        self.spec['id'] = 'different'
        with self.assertRaises(ValueError):
            c.review(*self.args)
        self.send.assert_called_once()

    def test_pending_or_completed_control_cannot_release_or_connect(self):
        for target, key, value in [(self.checks, 'R40/C/linux/grade_V2', {}),
                                   (self.trials, 'R40/D2/C', [dict(success=None)])]:
            with patch.dict(target, {key:value}), self.assertRaises(ValueError):
                c.run(*self.args)
        self.book.closed_history.side_effect = ValueError
        with self.assertRaises(ValueError):
            c.run(*self.args)
        self.select.assert_not_called()
        self.link.assert_not_called()

    def test_failed_connection_destroys_key_without_reopening(self):
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            c.run(*self.args)
        self.assertFalse(self.key.exists())
        self.assertFalse((self.folder/'checked.json').exists())
        with self.assertRaises(ValueError):
            c.run(*self.args)
        self.send.assert_called_once()


if __name__ == '__main__':
    unittest.main()
