"""Synthetic desktop calibration. No real assignment, connection, journal or key."""
from pathlib import Path
import ssl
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

    def test_redact_connection_failure(self):
        cause = ssl.SSLCertVerificationError('private.example')
        cause.verify_code = 62
        outer = ValueError('unknown assignment')
        outer.__context__ = cause
        self.assertEqual(c._failure(outer), 'Calibration stopped ValueError SSLCertVerificationError code=62')
        outer.__context__ = OSError('private.example')
        self.assertEqual(c._failure(outer), 'Calibration stopped ValueError')
        outer.__context__ = ssl.SSLEOFError('private.example')
        self.assertEqual(c._failure(outer), 'Calibration stopped ValueError SSLEOFError')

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

    def test_diagnostic_never_creates_a_pair_or_a_reviewable_grade(self):
        self.proof['deployment']['diagnostic'] = True
        self.send.return_value = (b'{"diagnostic":true,"slot":"V2"}', dict(run='1234'))
        c.run(*self.args)
        self.assertFalse(self.key.exists())
        self.assertTrue((self.folder/'diagnostic.json').is_file())
        self.assertFalse((self.folder/'pair.json').exists())
        self.endpoint.return_value = self.proof
        with self.assertRaisesRegex(ValueError, 'diagnostic cannot calibrate'):
            c.review(*self.args)
        self.grades.assert_not_called()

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


class Publish(unittest.TestCase):
    def test_record_reviewed_pair_without_changing_paid_history(self):
        private = Path(self.enterContext(tempfile.TemporaryDirectory()))
        import test_verify_goal as spec
        import verify_goal as v
        from goal import diagnostic_record as record
        for stage, slot, version in [('R40', 'V2', 'C'), ('R41', 'T2', 'F')]:
            with self.subTest(slot=slot):
                fixture = spec.VerifierTests()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                fixture.populate()
                target = next(r for r in fixture.rows if r['task'] == 'graders' and r['stage'] == stage)
                fixture.rows = fixture.rows[:fixture.rows.index(target)]
                fixture.flush()
                name = 'grade_'+slot
                pair = fixture.read(target)['details'][name]
                proposal = dict(checks={name: True}, details={name: pair},
                                platform='linux', commit=target['commit'])
                root = fixture.root.resolve()
                folder = private/('pair-'+slot)
                folder.mkdir()
                c.d.save(folder, 'proposal.json', proposal)
                saved = folder/'proposal.json'
                digest = v.sha(saved.read_bytes())
                history = v.reviewed_history(root)[1]
                original = (root/'results.jsonl').read_bytes()
                path = root/f'evidence/calibration-{slot.lower()}.json'
                with patch.object(c.d, 'ROOT', root), \
                     patch.object(c.d, 'registered', side_effect=lambda: v.reviewed_history(root)), \
                     patch.object(c, 'review', return_value=proposal) as review, \
                     patch.object(c.d.journal, 'Journal') as factory:
                    book = factory.return_value
                    book.status.return_value = dict(pending=None, charged=v.verify(root)['summary']['total_units'])
                    arguments = [private, folder, slot, private, private, private]
                    with self.assertRaises(ValueError):
                        record.calibration(*arguments, '0'*64)
                    with patch.dict(pair['rows'][0]['rewards'], p2p_passed=0):
                        saved.unlink()
                        c.d.save(folder, 'proposal.json', proposal)
                        with self.assertRaises(ValueError):
                            record.calibration(*arguments, v.sha(saved.read_bytes()))
                    saved.unlink()
                    c.d.save(folder, 'proposal.json', proposal)
                    self.assertEqual((root/'results.jsonl').read_bytes(), original)
                    self.assertFalse(path.exists())
                    record.calibration(*arguments, digest)
                    review.assert_called_with(*arguments)
                    self.assertEqual(v.artifact(root, str(path.relative_to(root)), digest), proposal)
                    self.assertEqual(v.reviewed_history(root)[1], history)
                    self.assertNotIn(f'{stage}/{version}/linux/{name}', v.verify(root)['missing'])
                    with self.assertRaises(ValueError):
                        record.calibration(*arguments, digest)
                    book.close_reviewed.assert_not_called()


if __name__ == '__main__':
    unittest.main()
