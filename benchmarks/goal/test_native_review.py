"""Synthetic local decisions, in-memory pipes, fake model and ledger. No project or account."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import attempt, native_review
from goal.journal import v


TASK = '检查已选项目。\n'.encode()
OPEN = (1, 0, 0, 0, b'open', TASK)
READ = (3, 2, 1, 1, b'bash', b'{"command":"git diff --stat"}')
COMMIT = (4, 3, 1, 2, b'bash', b'{"command":"git commit -m change"}')
POSITION = 'R34/D1/A'


class Review(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch.object(native_review.time, 'time_ns', return_value=1000_000_000))
        self.ticks = self.enterContext(patch.object(native_review.time, 'monotonic_ns', return_value=0))
        self.cards = []

    def decision(self, display, ticket, deadline):
        self.assertEqual(ticket, hashlib.sha256(display).hexdigest().encode())
        self.assertEqual(deadline, 5000)
        self.assertTrue(all(32 <= value <= 126 or value == 10 for value in display))
        card = json.loads(display)
        self.cards.append(card)
        return (b'no ' if card['action'] == 2 else b'yes ') + ticket + b'\n'

    def bind(self, reviewer=None, **changes):
        options = dict(run='1234', position=POSITION, task=TASK, deadline_ms=5000,
                       reviewer=self.decision if reviewer is None else reviewer)
        return native_review.NativeReview(**dict(options, **changes))

    def test_exact_display_escaped_and_independent_same_batch_votes(self):
        authorize = self.bind()
        self.assertTrue(authorize(*OPEN))
        args = b' { "path": "x" }\r\n\x1b[2J\t' + '字\u202e'.encode()
        name = b'quoted"name\n'
        self.assertTrue(authorize(*READ[:4], name, args))
        self.assertFalse(authorize(*COMMIT))
        self.assertTrue(authorize(6, 5, 4, 1, b'bash', READ[-1]))
        card = self.cards[1]
        self.assertEqual((card['run'], card['position'], card['task'].encode()), ('1234', POSITION, TASK))
        self.assertEqual((card['name'].encode(), card['arguments'].encode()), (name, args))
        self.assertEqual(tuple(card[k] for k in ('seq', 'request', 'model', 'action')), READ[:4])
        self.assertEqual(self.cards[2]['arguments'].encode(), COMMIT[-1])
        self.assertEqual(len(self.cards), 4)

    def test_no_start_after_refusal_and_no_default_or_stale_reply(self):
        refused = self.bind(lambda _, ticket, __: b'no '+ticket+b'\n')
        self.assertFalse(refused(*OPEN))
        with self.assertRaises(ValueError):
            refused(*READ)
        for raw in (None, False, True, b'', b'yes', b'yes\n', b'no\n', b'yes '+b'a'*65+b'\n'):
            reviewer = Mock(return_value=raw)
            authorize = self.bind(reviewer)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    authorize(*OPEN)
            reviewer.assert_called_once()
        with self.assertRaises(ValueError):
            native_review.NativeReview('1234', POSITION, TASK, None, deadline_ms=5000)

    def test_reply_binds_full_scope_even_with_same_nonce(self):
        with patch.object(native_review.secrets, 'token_hex', return_value='a'*32):
            recorder = Mock(side_effect=self.decision)
            self.assertTrue(self.bind(recorder)(*OPEN))
            previous = b'yes '+recorder.call_args.args[1]+b'\n'
            for changed in (dict(run='1235'), dict(position='R34/D2/A'), dict(task=TASK+b' '), dict(deadline_ms=4999)):
                authorize = self.bind(Mock(return_value=previous), **changed)
                with self.assertRaises(ValueError):
                    authorize(*OPEN[:-1], changed.get('task', TASK))
            for name, args in ((b'other', READ[-1]), (b'bash', READ[-1]+b' ')):
                original = self.bind(recorder)
                self.assertTrue(original(*OPEN))
                self.assertTrue(original(*READ))
                answer = b'yes '+recorder.call_args.args[1]+b'\n'
                replacement = self.bind(Mock(side_effect=[previous, answer]))
                self.assertTrue(replacement(*OPEN))
                with self.assertRaises(ValueError):
                    replacement(*READ[:4], name, args)
        with self.assertRaises(ValueError):
            self.bind(Mock(return_value=previous))(*OPEN)

    def test_invalid_grants_never_reach_the_reviewer(self):
        for field, bad in [('run', '1\n'), ('position', 'R41/T1/Pi'), ('task', b'x'*16385),
                           ('task', b'a\0b'), ('deadline_ms', 1000)]:
            with self.assertRaises(ValueError):
                self.bind(**{field: bad})
        for first in (READ, (*OPEN[:-1], b'other'), (True, *OPEN[1:])):
            with self.assertRaises(ValueError):
                self.bind()(*first)
        self.assertFalse(self.cards)
        for bad in (OPEN, READ, (4, 4, 3, 1), (5, 3, 1, 2), (4, 10, 1, 9), (632, 3, 1, 2),
                    (4, 3, 1, True), (*COMMIT[:4], b'bash', b'x'*65533)):
            authorize = self.bind()
            self.assertTrue(authorize(*OPEN))
            self.assertTrue(authorize(*READ))
            count = len(self.cards)
            with self.assertRaises(ValueError):
                authorize(*(bad if len(bad) == 6 else (*bad, *READ[4:])))
            self.assertEqual(len(self.cards), count)
        authorize = self.bind()
        self.assertTrue(authorize(*OPEN))
        self.assertFalse(authorize(3, 3, 1, 2, b'bash', b'x'*65532))
        self.assertEqual(self.cards[-1]['arguments'], 'x'*65532)

    def test_clock_rollback_deadline_and_revocation_close_pending_decision(self):
        for clock, value in ((self.clock, 999_000_000), (self.clock, 5000_000_000), (self.ticks, 4000_000_000)):
            self.clock.return_value, self.ticks.return_value = 1000_000_000, 0
            def late(*args):
                clock.return_value = value
                return self.decision(*args)
            with self.assertRaises(ValueError):
                self.bind(late)(*OPEN)
        self.ticks.return_value = 0

        def cancel(*args):
            authorize.close()
            return self.decision(*args)

        authorize = self.bind(cancel)
        with self.assertRaises(ValueError):
            authorize(*OPEN)

    def serve(self, reviewer):
        # Exercise the real Submission framing and native proposal/feedback
        # checks. Only the launch, ledger and model exchange are simulated.
        task = dict.fromkeys(v.TASK_DIGESTS, 'a'*64)
        task['prompt_sha256'] = v.sha(TASK)
        policy = dict.fromkeys(attempt.PLATFORM, 'synthetic')
        policy.update(max_tokens=4096, max_requests=70, accelerator='kvm')
        plan = dict(tasks=dict(D1=task), policy=policy)
        self.enterContext(patch.object(v, 'next_trial', return_value=(plan, [])))
        self.enterContext(patch.object(attempt.transport, 'deepseek_meter'))
        book = self.enterContext(patch.object(attempt.journal, 'Journal')).return_value
        book.policy, book.closed_history.return_value = policy, []
        self.exchange = self.enterContext(patch.object(attempt, 'ClientExchange')).return_value.exchange
        gate = attempt.Attempt(None, None, POSITION, dict(task, **policy), Mock(), key=None, max_tokens=4096)
        messages = [dict(role='system', content='synthetic'),
                    dict(role='user', content=v.canonical(dict(task=TASK.decode(), workspace_rules=None)))]
        first = v.canonical(dict(messages=messages)).encode()
        calls = [dict(id=str(action), type='function', function=dict(name=name.decode(), arguments=args.decode()))
                 for _, _, _, action, name, args in (READ, COMMIT)]
        proposal = dict(role='assistant', content=None, tool_calls=calls)
        messages.append(proposal)
        for ident, status, output in [('1', 'ok', 'sample'), ('2', 'denied', 'permission denied')]:
            messages.append(dict(role='tool', tool_call_id=ident, content=v.canonical(dict(status=status, output=output))))
        second = v.canonical(dict(messages=messages)).encode()
        events = []
        book.events.return_value = events

        def exchange(rid, body):
            message = proposal if body == first else dict(role='assistant', content='done')
            events.append(dict(id=rid))
            return v.canonical(dict(choices=[dict(message=message)])).encode(), events[-1]

        self.exchange.side_effect = exchange
        frames = b'1 open 70 4096 %d\n' % len(TASK)+TASK+b'2 model %d\n' % len(first)+first
        for seq, req, model, action, name, args in (READ, COMMIT):
            frames += b'%d approve %d %d %d %d %d\n' % (seq, req, model, action, len(name), len(args)) + name + args
        frames += b'5 model %d\n' % len(second)+second
        self.output = BytesIO()
        return gate.serve_submission(BytesIO(frames), self.output, task=TASK, authorize=self.bind(reviewer),
                                     record=lambda _: True)

    def test_attempt_approval_never_carries_to_git_commit(self):
        self.assertEqual(self.serve(self.decision), (2, 1, 1))
        self.assertEqual([row['seq'] for row in self.cards], [1, 3, 4])
        self.assertIn(b'3 yes\n4 no\n5 model ', self.output.getvalue())
        self.assertEqual(self.exchange.call_count, 2)

    def test_attempt_reused_vote_stops_before_commit_or_next_model(self):
        replies = []

        def replay(*args):
            replies.append(self.decision(*args))
            return replies[min(1, len(replies)-1)]

        with self.assertRaises(ValueError):
            self.serve(replay)
        self.assertTrue(self.output.getvalue().endswith(b'3 yes\n'))
        self.assertEqual(self.exchange.call_count, 1)

    def test_attempt_disconnected_before_open(self):
        with self.assertRaisesRegex(ValueError, '^native review stopped$'):
            self.serve(Mock(side_effect=EOFError('sensitive detail')))
        self.assertEqual(self.output.getvalue(), b'')
        self.exchange.assert_not_called()


if __name__ == '__main__':
    unittest.main()
