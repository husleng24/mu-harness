"""Exercise the runner fixture without client programs, a guest or any account."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import runner_fixture
from goal import journal, meter
from goal.journal import v


class RunnerFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def test_setup_is_private_and_exclusive(self):
        original = meter.APPROVAL
        draft, path = runner_fixture.setup(self.folder)
        self.assertEqual(meter.APPROVAL, original)
        self.assertEqual(list(self.folder.iterdir()), [path])
        self.assertTrue(v.parse(path.read_bytes())['synthetic'])
        self.assertEqual(v.parse(path.read_bytes()), runner_fixture.terms())
        self.assertIsNone(draft['plan_sha256'])
        self.assertEqual(draft['policy']['network'], 'offline')
        self.assertFalse({'approval', 'sealed_preparation', 'holdout_commitments'} & draft.keys())
        for slot, task in draft['tasks'].items():
            self.assertEqual(task['repository'], 'fixture-'+slot)
            if not slot.startswith('D'):
                self.assertEqual(task['id'], 'fixture-'+slot)
        path.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            runner_fixture.setup(self.folder)
        self.assertEqual(path.read_bytes(), b'existing')

    def test_offline_control_reserves_and_settles_the_whole_sequence(self):
        plan, path = runner_fixture.setup(self.folder)
        raw = path.read_bytes()
        terms = v.parse(raw)
        policy = plan['policy']
        policy.update({k: terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates', 'trial_units', 'total_units')})
        policy.update(service='DeepSeek', authorization_sha256=v.sha(raw), max_requests=12,
                      window=dict(start_ms=1000, end_ms=301000), max_ms=300000)
        plan['plan_sha256'] = v.plan_digest(plan)
        book = journal.create(self.folder, plan)
        position = 'R34/A/linux/feedback'

        def preflight(slot, protocol, key, outbound):
            stamp = v.sha(outbound)
            return dict(position=slot, protocol=protocol, id=key, body_sha256=stamp, plan_sha256=book.plan,
                        service='DeepSeek', model=terms['model'], effort='high', deadline_ms=301000,
                        input_bound=terms['max_input'], authorized=True, isolated=True, grader_ready=True,
                        price_current=True)

        def answer(protocol, body, deadline):
            self.assertEqual(book.status()['reserved'], terms['hold_units'])
            reply = dict(model=terms['api_model'], choices=[dict(finish_reason='stop', message=dict(role='assistant'))],
                         usage=dict(prompt_tokens=10, completion_tokens=5, prompt_cache_hit_tokens=2,
                                    prompt_cache_miss_tokens=8))
            return 200, v.canonical(reply).encode()

        query = dict(model='deepseek-flash', stream=False, max_tokens=4096, reasoning_effort='high',
                     messages=[dict(role='user', content='fixture')])
        with patch.object(meter, 'APPROVAL', path), patch('time.time_ns', return_value=1000000000):
            gate = meter.Meter(book, position, 'chat', preflight, answer)
            for i in range(12):
                gate.exchange(str(i), v.canonical(query).encode())
            with self.assertRaisesRegex(meter.Stopped, 'reservation'):
                gate.exchange('extra', v.canonical(query).encode())
        reopened = journal.Journal(self.folder, plan)
        self.assertEqual(reopened.status()['charged'], 396)
        self.assertIsNone(reopened.status()['pending'])
        self.assertEqual(len(reopened.events(position)), 12)


if __name__ == '__main__':
    unittest.main()
