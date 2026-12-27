"""Private temporary journal, simulated upstream and actual CLI frame boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import cli_frames as frames
from goal import cli_session as s, meter, test_attempt
from goal.test_attempt import encode, v


class Session(unittest.TestCase):
    def start(self, client, git=False):
        f = self.fixture = test_attempt.Attempt()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_cli(client)
        f.gate.stop()
        observed = {k: f.plan['policy'][k] for k in ('model', 'rates', 'reserve_rates')}
        launch = dict(f.launch, **f.plan['tasks']['T1'])
        self.saved, self.sent = [], []
        grants = frozenset(('open', 'read', 'write', 'execute'))
        boot = dict(prompt='public', name=client.lower(), boot_ms=1000)
        self.session = s.Session(f.root, f.root, '12345678901', f.position, f.plan, boot,
                                 launch, dict(observed, checked_ms=1000), 'synthetic-only-value',
                                 grants=grants | {'git'} if git else grants, checkpoint=self.saved.append)
        self.turns = [b'O'+bytes.fromhex(v.sha(b'public')),
                      b'M'+frames._piece(b'{}\n'+f.first, 0, frames.PART),
                      b'V'+frames._piece(f.callback('b'), 0, frames.PART),
                      b'V'+frames._piece(f.callback('a'), 0, frames.PART),
                      b'M'+frames._piece(encode(f.observed)+b'\n'+f.follow, 0, frames.PART)]
        return self.session

    def transfer(self, raw):
        self.sent.append(raw)
        n = len(self.sent)
        return frames.key(n)+b' '+self.turns[n-1] if n <= len(self.turns) else b'closed'

    def test_each_turn_and_confirmation_is_bound_to_the_native_tool_id(self):
        for version in ('Pi', 'Codex'):
            with self.subTest(client=version):
                record = self.start(version, git=version == 'Codex')
                expected = version == 'Codex'
                self.assertEqual(record(self.transfer), (2, 2, 0) if expected else (2, 1, 1))
                self.assertEqual(self.sent[3], b'cli-3 git' if expected else b'cli-3 deny')
                self.assertEqual(self.sent[4], b'cli-4 execute')
                self.assertEqual(record.confirmed, {0: 1000, 2: 1000, 3: 1000})
                self.assertEqual(self.saved[1]['visible'], {'2': v.object_digest('b'), '3': v.object_digest('a')})
                self.assertEqual(set(record.commands), {3})
                self.assertEqual(record.commands[3]['observation'], 'a')
                self.assertEqual(len(record.book.native_intents(record.position)), 5)
                self.assertEqual(len(record.book.events(record.position)), 2)
                self.assertEqual(self.fixture.send.call_count, 2)
                with self.assertRaises(ValueError):
                    record(self.transfer)

    def test_unconfirmed_vote_never_advances_or_retries(self):
        record = self.start('Pi')
        def fail(raw):
            if raw == b'cli-4 execute':
                raise OSError('synthetic disconnect')
            return self.transfer(raw)

        with self.assertRaises(OSError):
            record(fail)
        self.assertNotIn(3, record.confirmed)
        self.assertEqual(record.pending, 3)
        self.assertIsNone(record.ended)
        self.assertEqual(self.fixture.send.call_count, 1)
        with self.assertRaises(ValueError):
            record(self.transfer)

    def test_different_feedback_never_reaches_the_meter(self):
        record = self.start('Codex')
        self.turns[-1] = self.turns[-1].replace(self.fixture.observed['a'].encode(), b'0'*64)
        with self.assertRaises((meter.Stopped, ValueError)):
            record(self.transfer)
        self.assertEqual(self.fixture.send.call_count, 1)


if __name__ == '__main__':
    unittest.main()
