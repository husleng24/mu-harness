"""Offline full desktop path with a real temporary journal and synthetic frames only."""
import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as driver
from goal import native_session, test_attempt
from goal.journal import v
from goal.test_mu_chat import response, encode
from clients import native_rehearsal, test_native_rehearsal as fixture


class Driver(unittest.TestCase):
    def test_six_turns_through_meter_and_real_journal(self):
        f = test_attempt.Attempt()
        self.addCleanup(f.doCleanups)
        f.setUp()
        policy = f.plan['policy']
        policy.update(max_tokens=393216)
        f.launch.update(max_tokens=393216, prompt_sha256=v.sha(fixture.TASK))
        f.plan['tasks']['D1']['prompt_sha256'] = v.sha(fixture.TASK)
        f.plan['plan_sha256'] = v.plan_digest(f.plan)
        observed = {k: policy[k] for k in ('model', 'rates', 'reserve_rates')}
        observed['checked_ms'] = 1000
        boot = dict(prompt=fixture.TASK.decode(), boot_ms=1000)
        peer = fixture.Client()
        for tool in peer.packet['tools']:
            tool['function'].update(description='Public', parameters=dict(type='object'))
        model = native_rehearsal._Synthetic(fixture.TASK)
        model.expected = None
        def answer(path, key, body, deadline):
            _, message = model._decision(body)
            wire = native_rehearsal.edit_fixture._reply(model.turn, message)
            return 200, encode(dict(v.parse(wire), usage=response()['usage']))
        f.send.side_effect = answer
        command = 'git add -- httpx/__init__.py && git commit -qm "Unrelated control" && git rev-parse HEAD'
        with tempfile.TemporaryDirectory() as temp, patch.object(native_rehearsal, 'COMMIT', command):
            private = Path(temp)
            book = driver.journal.create(private, f.plan)
            def checkpoint(info):
                driver.save(private, f'review-{len(session.grants)+1:02d}.json', info)
            session = native_session.Session(f.root, private, '123', v.ORDER[0], f.plan, boot, f.launch,
                                             observed, 'synthetic-only', grants=set(driver.scope()['grants']),
                                             checkpoint=checkpoint)
            counts = session(peer)
            self.assertEqual(counts, (6, 5, 0))
            self.assertEqual(len(book.events(v.ORDER[0])), 6)
            self.assertEqual(len(session.grants), 6)
            self.assertEqual(session.scope.votes[-1]['mode'], 'git')
            self.assertEqual(list(session.commands), [8])
            self.assertIn('observation', session.commands[8])
            changes = {str(k): dict(before_sha256=('a' if k == 4 else 'b')*64, after_sha256='b'*64)
                       for k in (4, 8, 10)}
            data = dict(end=dict(counts=list(counts), stderr=base64.b64encode(peer.terminal()).decode(),
                                 returncode=0, changes=changes))
            capture = session.finish(counts, encode(data))
            self.assertEqual(capture['native']['state'], 'completed')
            votes = driver.native_evidence.decisions(session.scope.votes, session.rows(), session.confirmed, {8: False})
            self.assertEqual(len(votes), 6)
            self.assertFalse(book.status()['reserved'])
            receipt = dict(votes=session.scope.votes, grants=session.grants, commands={'8': session.commands[8]})
            driver.check_reviews(private, receipt, capture)
            for key, value in [('request', 9), ('proposal', '{}'), ('observation', None),
                               ('observation', dict(status='ok', output='not the observation'))]:
                with self.subTest(key=key), patch.dict(session.commands[8], {key: value}):
                    with self.assertRaises(ValueError):
                        driver.check_reviews(private, receipt, capture)
            for key in ('votes', 'visible', 'grant'):
                name = 'review-05.json'
                original = driver.load(private, name)
                with self.subTest(key=key), patch.object(driver, 'load', side_effect=lambda folder, path:
                        dict(original, **{key: []}) if path == name else v.parse((folder/path).read_bytes())):
                    with self.assertRaises(ValueError):
                        driver.check_reviews(private, receipt, capture)
            driver.save(private, 'review-07.json', {})
            with self.assertRaises(ValueError):
                driver.check_reviews(private, receipt, capture)

    def test_desktop_releases_only_the_exact_reviewed_next_assignment(self):
        plan, prior, inputs = dict(plan_sha256='a'*64), [], (Path('seal'), Path('probe'), Path('archive'))
        grade = dict(identity={'head':'b'*40}, disk={'disk_sha256':'d'*64})
        spec = dict(grade, slot='V1')
        with patch.object(v, 'next_position', return_value=(plan, prior, grade)) as check, \
                patch('goal.catalog.grader_input', return_value=spec) as release:
            self.assertIsNone(driver.assignment(plan, prior, 'R39/D1/B', 1, None))
            for position, paths in [('R40/V1/B', None), ('R39/D1/B', inputs), ('R41/T1/Pi', inputs)]:
                with self.assertRaises(ValueError):
                    driver.assignment(plan, prior, position, 1, paths)
            release.assert_not_called()
            check.side_effect = ValueError('order')
            with self.assertRaises(ValueError):
                driver.assignment(plan, prior, 'R40/V1/B', 1, inputs)
            release.assert_not_called()
            check.side_effect = None
            self.assertEqual(driver.assignment(plan, prior, 'R40/V1/B', 1, inputs), spec)
            check.assert_called_with(driver.ROOT, 'R40/V1/B', trial=1)
            release.assert_called_once_with(driver.ROOT, *inputs, 'V1')
            for wrong in [dict(slot='V2'), dict(disk={}), dict(identity={})]:
                release.return_value = dict(spec, **wrong)
                with self.assertRaises(ValueError):
                    driver.assignment(plan, prior, 'R40/V1/B', 1, inputs)

    def test_durable_output_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            driver.save(folder, 'test.json', dict(first=True))
            with self.assertRaises(FileExistsError):
                driver.save(folder, 'test.json', dict(first=False))
            self.assertEqual(driver.load(folder, 'test.json'), dict(first=True))


if __name__ == '__main__':
    unittest.main()
