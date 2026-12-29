"""Check complete frames in memory, without a guest or a transport."""
from io import BytesIO
import unittest

from unittest.mock import Mock
import attempt_wire as wire
import guest


OPEN = b'1 open 2 4096 4\nread'
TURN = b'2 model 2\n{}'
ACTION = b'3 approve 2 1 1 4 2\nbash{}'


class AttemptWire(unittest.TestCase):
    def run_frames(self, data, vote=True):
        self.frames, self.posts = [], []
        self.out = BytesIO()

        def authorize(*args):
            self.frames.append(args)
            return vote

        def exchange(body):
            self.posts.append(body)
            return b'{"answer":1}'

        return wire.serve(BytesIO(data), self.out, requests=2, max_tokens=4096,
                          task=b'read', authorize=authorize, exchange=exchange)

    def test_independent_votes_and_exact_replies(self):
        result = self.run_frames(OPEN+TURN+ACTION+b'4 model 2\n{}')
        self.assertEqual(self.posts, [b'{}', b'{}'])
        self.assertEqual(result, (2, 1, 0))
        self.assertEqual(self.out.getvalue(),
                         b'1 yes\n2 model 12\n{"answer":1}3 yes\n4 model 12\n{"answer":1}')
        self.assertEqual(self.frames, [(1, 0, 0, 0, b'open', b'read'), (3, 2, 1, 1, b'bash', b'{}')])

    def test_denied_start_never_sends(self):
        self.assertEqual(self.run_frames(OPEN, False), (0, 0, 0))
        self.assertEqual(self.out.getvalue(), b'1 no\n')
        self.assertFalse(self.posts)
        with self.assertRaises(ValueError):
            self.run_frames(OPEN+TURN, False)
        self.assertFalse(self.posts)
        with self.assertRaises(ValueError):
            self.run_frames(OPEN, 1)

    def test_multiple_independent_actions_and_no_cross_turn_approval(self):
        second = b'4 approve 3 1 2 4 2\nbash{}'
        self.assertEqual(self.run_frames(OPEN+TURN+ACTION+second), (1, 2, 0))
        for bad in [second.replace(b'3 1 2', b'3 1 1'), second.replace(b'3 1 2', b'3 2 2'),
                    b'4 model 2\n{}5 approve 4 1 1 4 2\nbash{}']:
            with self.assertRaises(ValueError):
                self.run_frames(OPEN+TURN+ACTION+bad)
            self.assertEqual(len(self.frames), 2)

    def test_joint_approval_requires_the_exact_action_from_the_first_reply(self):
        control = Mock(dispatched=1, limit=1)
        control.exchange.return_value = b'{}'
        args = guest.compact(dict(command=guest.COMMAND, cwd='.')).encode()
        prompt = guest.PROMPT.encode()
        initial = b'1 open 1 4096 %d\n' % len(prompt) + prompt + TURN
        for proposal in (args, args+b' '):
            feed = initial + b'3 approve 2 1 1 4 %d\nbash' % len(proposal) + proposal
            response = BytesIO()
            if proposal == args:
                guest.submission_control(control, None, None, BytesIO(feed), response)
                self.assertTrue(response.getvalue().endswith(b'3 yes\n'))
            else:
                with self.assertRaises(ValueError):
                    guest.submission_control(control, None, None, BytesIO(feed), response)
                self.assertTrue(response.getvalue().endswith(b'3 no\n'))

    def test_budget_is_a_measured_stop_not_a_missing_completion(self):
        evidence = (b'SESSION error=3 dispatches=1 summaries=0 has_main=1\nOBS 2 1 1 0 35\n'
                    b'ATTEMPT stage=result seq=3 posts=1 replies=1 allowed=1 denied=0 '
                    b'channel_failed=0 closed=1 completed=0\n')
        self.assertEqual(guest.submission_facts(evidence, 1), (False, True))
        for key in (b'error=3', b'OBS 2', b'allowed=1', b'closed=1', b'completed=0'):
            with self.assertRaises(ValueError):
                guest.submission_facts(evidence.replace(key, b'wrong'), 1)

    def test_no_implicit_repair_or_replay(self):
        for raw in [b'', OPEN[:-1], OPEN+b'2 model 0\n', OPEN+TURN+TURN, OPEN+ACTION,
                    OPEN+TURN+ACTION+ACTION, OPEN.replace(b'read', b'xxxx'),
                    OPEN.replace(b'4096', b'4097'), OPEN.replace(b'2 ', b'02 '), OPEN+b'x'*170,
                    OPEN+TURN+ACTION.replace(b'2 1', b'1 2'), OPEN+TURN+ACTION[:-1],
                    OPEN+TURN+b'3 model 2\n{}4 model 2\n{}', OPEN+b'2 model 262145\n']:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.run_frames(raw)
