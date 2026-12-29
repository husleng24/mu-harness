"""Two endpoints and a temporary journal. The upstream transport is simulated."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients.test_native_channel import conversation
from goal import native_session as s, test_attempt
from goal.test_attempt import v, encode, response


class Session(unittest.TestCase):
    def setUp(self):
        self.fixture = f = test_attempt.Attempt()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.run = '12345678901'
        self.task = b'public'
        self.policy = f.plan['policy']
        self.observed = {k: self.policy[k] for k in ('model', 'rates', 'reserve_rates')}
        self.facts = dict(prompt='public', boot_ms=1000)
        f.send.side_effect = [(200, encode(response())), (200, encode(response('done')))]
        self.incoming = conversation()
        self.sent = []
        self.key = 'synthetic-only-test-value'
        self.observed['checked_ms'] = 1000

    def start(self, checkpoint=None):
        f = self.fixture
        self.session = s.Session(f.root, f.root, self.run, v.ORDER[0], f.plan, self.facts,
                                 f.launch, self.observed, self.key, grants={'open', 'read'}, checkpoint=checkpoint)
        return self.session

    def reply(self, request):
        self.sent.append(request)
        if not self.incoming:
            return b'closed'
        frame = self.incoming.pop(0)
        return b'native-'+frame.split(b' ', 1)[0]+b' '+frame

    def allow(self):
        frame = self.incoming[-1]
        packet = v.parse(frame.split(b'\n',1)[1])
        packet['messages'][-1]['content'] = v.canonical(dict(status='ok', output='sample'))
        body = encode(packet)
        self.incoming[-1] = b'4 model %d\n' % len(body)+body

    def test_two_settlements_and_all_boundaries(self):
        self.allow()
        session = self.start()
        self.assertEqual(session(self.reply), (2, 1, 0))
        self.assertEqual(self.sent[3], b'native-3 approve 3 yes\n')
        self.assertEqual(self.fixture.send.call_count, 2)
        self.assertEqual(session.confirmed, {0: 1000, 2: 1000})
        self.assertEqual(len(session.rows()), 4)
        self.assertEqual(session.ended, 1000)
        self.assertEqual(len(session.grants), 2)
        with self.assertRaises(ValueError):
            session(self.reply)

    def test_no_send_after_drift_or_private_marker(self):
        for raw in (self.key, '-----BEGIN PRIVATE KEY-----'):
            with self.subTest(raw=raw):
                session = self.start()
                self.incoming = conversation()
                frame = self.incoming[1]
                body = frame.split(b'\n',1)[1].replace(b'Synthetic policy.', raw.encode())
                self.incoming[1] = b'2 model %d\n' % len(body)+body
                with self.assertRaises(s.meter.Stopped):
                    session(self.reply)
                self.fixture.send.assert_not_called()
                self.assertFalse(self.fixture.book.status()['reserved'])
        self.observed['model'] = 'different'
        with self.assertRaises(ValueError):
            self.start()

    def test_before_reservation_keep_only_redacted_visibility_proof(self):
        self.allow()
        frames = []
        def record(info):
            self.assertEqual(self.fixture.send.call_count, len(frames))
            frames.append(info)
        self.start(record)(self.reply)
        self.assertEqual(frames[0]['visible'], [])
        self.assertEqual(frames[1]['visible'], [dict(request=2, status='ok', output_sha256=v.sha(b'sample'))])
        for marker in ('sample', 'public', self.key, 'Synthetic policy.'):
            self.assertNotIn(marker, v.canonical(frames))

    def test_approved_commands_retain_local_evidence_without_rewriting_control_input(self):
        session = self.start()
        session.commands[2] = dict(request=2, proposal='local')
        session._observations([{}, dict(content=v.canonical(dict(status='ok', output='old')))])
        session.commands[6] = dict(request=6, proposal='another')
        packet = dict(records=[dict(request=6, kind='observation', status='ok', output='new')])
        session._observations([dict(role='user', content=v.canonical(packet))])
        self.assertEqual([c['observation']['output'] for c in session.commands.values()], ['old', 'new'])
        self.assertFalse(session.sent)
        self.fixture.send.assert_not_called()

    def test_prior_price_window_or_rewound_clock_stops_before_open(self):
        for key, value in [('checked_ms', 999), ('checked_ms', 1001)]:
            self.observed[key] = value
            with self.assertRaises(ValueError):
                self.start()
        self.fixture.send.assert_not_called()

    def test_disconnect_does_not_acknowledge_or_resend(self):
        self.allow()
        session = self.start()
        def broken(message):
            if message.startswith(b'native-3 '):
                raise EOFError
            return self.reply(message)
        with self.assertRaises(EOFError):
            session(broken)
        self.assertEqual(list(session.confirmed), [0])
        self.assertEqual(self.fixture.send.call_count, 1)
        self.assertIsNone(session.ended)
        with self.assertRaises(ValueError):
            self.start()


if __name__ == '__main__':
    unittest.main()
