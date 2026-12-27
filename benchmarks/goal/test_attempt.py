"""A real temporary journal and synthetic model transport. No credentials or guest."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import attempt, journal, meter, transport
from goal.journal import v
from goal.test_goal import experiment
from goal.test_mu_chat import encode, request, response


class Attempt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = experiment()
        self.plan['tasks']['D1']['prompt_sha256'] = v.sha(b'public')
        self.plan['tasks']['T1']['prompt_sha256'] = v.sha(b'public')
        raw = meter.APPROVAL.read_bytes()
        terms = v.parse(raw)
        policy = self.plan['policy']
        policy.update({k: terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates',
                                             'trial_units', 'total_units', 'max_requests')})
        policy.update(max_tokens=4096, service='DeepSeek', authorization_sha256=v.sha(raw), accelerator='kvm',
                      window=dict(start_ms=1000, end_ms=5000))
        self.plan['plan_sha256'] = v.plan_digest(self.plan)
        self.book = journal.create(self.root, self.plan)
        self.launch = dict(self.plan['tasks']['D1'])
        self.launch.update({k: policy[k] for k in attempt.PLATFORM})
        self.clock = self.enterContext(patch('time.time_ns', return_value=1000*1_000_000))
        self.review = self.enterContext(patch.object(v, 'next_trial', return_value=(self.plan, [])))
        self.send = self.enterContext(patch.object(transport, '_exchange', return_value=(200, encode(response()))))
        self.proofs = []

    def approve(self, position, protocol, rid, body):
        self.proofs.append(body)
        return dict(plan_sha256=self.book.plan, position=position, protocol=protocol, id=rid,
                    body_sha256=v.sha(body), service='DeepSeek', model=self.book.policy['model'], effort='high',
                    deadline_ms=4999, input_bound=128, authorized=True, isolated=True, grader_ready=True,
                    price_current=True)

    def start_cli(self, client='Pi', *, commands=('git status --short', 'git add README.md')):
        from goal import test_cli_request as packets, test_streaming as streams
        from goal.test_cli_scope import proposal
        self.position = 'R41/T1/'+client
        # Seed the real temporary ledger, in order, with synthetic predecessors.
        for i, position in enumerate(v.ORDER[:v.ORDER.index(self.position)]):
            rid = 'fixture-'+str(i)
            self.book.reserve(position, rid, 1, 1)
            self.book.reconcile(rid, input=0, hit=0, miss=0, output=0, charged=0, model=self.book.policy['model'])
            self.book.finish(position, v.sha(rid.encode()))
        self.review.return_value = self.plan, self.book.closed_history()
        launch = dict(self.launch, **self.plan['tasks']['T1'])
        self.gate = attempt.Attempt(self.root, self.root, self.position, launch, self.approve,
                                    key='synthetic-only', max_tokens=4096)
        pi = client == 'Pi'
        self.tool, field = ('bash', 'command') if pi else ('exec_command', 'cmd')
        self.args = [{field: script} for script in commands]
        calls = [proposal(client.lower(), self.tool, obj, key) for key, obj in zip(('a', 'b'), self.args)]
        packet = packets.pi() if pi else packets.codex()
        packet['messages' if pi else 'input'][-1]['content'][0]['text'] = 'public'
        self.first = packets.wire(packet)
        if pi:
            reply, done = streams.calls(), streams.chat()
            reply['choices'][0]['message']['tool_calls'] = calls
            packet['messages'].append(dict(role='assistant', content=None, tool_calls=calls))
            packet['messages'].extend(dict(role='tool', tool_call_id=k, content=k) for k in 'ab')
        else:
            reply, done = streams.result(), streams.result()
            reply['output'] = calls
            packet['input'].extend(calls)
            packet['input'].extend(dict(type='function_call_output', call_id=k, output=k) for k in 'ab')
        self.send.side_effect = [(200, packets.wire(r)) for r in (reply, done)]
        self.follow = packets.wire(packet)
        self.observed = {k: v.object_digest(k) for k in 'ab'}
        self.approvals = []

    def callback(self, key):
        args = self.args['ab'.index(key)]
        if self.tool == 'bash':
            return encode(dict(type='tool_call', toolCallId=key, toolName='bash', input=args))
        return encode(dict(hook_event_name='PreToolUse', tool_use_id=key, tool_name='Bash',
                           cwd='/src', model='deepseek-flash', tool_input=dict(command=args['cmd'])))

    def cli(self, driver, *, grants=('open', 'read', 'write', 'execute'), authorize=None):
        def approve(seq, key, name, arguments, scope):
            self.approvals.append((seq, key, scope))
            return True
        return self.gate.serve_cli(driver, task=b'public', grants=frozenset(grants), authorize=authorize or approve)

    def check_cli(self, client):
        self.start_cli(client)

        def run(post, vote):
            self.assertTrue(post(self.first, {}))
            self.assertIsNone(vote(self.callback('b')))
            self.assertEqual(vote(self.callback('a')), 'execute')
            self.assertTrue(post(self.follow, self.observed))
            return post

        expired = self.cli(run)
        self.assertEqual(self.approvals, [(1, None, 'open'), (3, 'b', 'git'), (4, 'a', 'execute')])
        rows = journal.Journal(self.root, self.plan).native_intents(self.position)
        intents = [row['intent'] for row in rows]
        self.assertEqual([row['sequence'] for row in rows], list(range(1, 6)))
        self.assertEqual([item['allowed'] for item in intents if 'allowed' in item], [True, False, True])
        self.assertEqual([item['proposal'] for item in intents[2:4]], [2, 1])
        self.assertEqual(intents[2]['call_sha256'], v.sha(b'b'))
        self.assertEqual(intents[3]['arguments_sha256'], v.sha(encode(self.args[0])))
        self.assertEqual(intents[3]['callback_sha256'], v.sha(self.callback('a')))
        self.assertNotIn('git status', v.canonical(rows))
        self.assertNotIn('README', v.canonical(rows))
        protocol = 'chat' if client == 'Pi' else 'responses'
        self.assertEqual([item['protocol'] for item in intents if 'protocol' in item], [protocol]*2)
        self.assertEqual([item['id'] for item in intents if 'id' in item],
                         [e['id'] for e in self.book.events(self.position)])
        self.assertIsNone(self.book.status()['pending'])
        with self.assertRaises(ValueError):
            expired(self.first, {})
        self.assertEqual(self.send.call_count, 2)

    def test_pi_approval_order_and_durable_chat_release(self):
        self.check_cli('Pi')

    def test_codex_approval_order_and_durable_responses_release(self):
        self.check_cli('Codex')

    def check_cli_relay(self, client, grants):
        import hashlib
        from clients import cli_frames as frames
        self.start_cli(client)
        turns = [b'O'+hashlib.sha256(b'public').digest(),
                 b'M'+frames._piece(b'{}\n'+self.first, 0, frames.PART),
                 b'V'+frames._piece(self.callback('b'), 0, frames.PART),
                 b'V'+frames._piece(self.callback('a'), 0, frames.PART),
                 b'M'+frames._piece(encode(self.observed)+b'\n'+self.follow, 0, frames.PART)]
        replies = []
        def exchange(outgoing):
            if not replies:
                self.assertEqual(outgoing, b'start')
            else:
                tag, reply = outgoing.split(b' ', 1)
                self.assertEqual(tag, frames.key(len(replies)))
                frames.answer(len(replies), frames.question(len(replies), turns[len(replies)-1]), reply)
            replies.append(outgoing)
            n = len(replies)
            return frames.key(n)+b' '+turns[n-1] if n <= len(turns) else b'closed'

        result = self.cli(lambda post, vote: frames.desktop(exchange, b'public', post, vote), grants=grants)
        self.assertEqual(replies[3], b'cli-3 '+(b'git' if 'git' in grants else b'deny'))
        self.assertEqual(replies[4], b'cli-4 execute')
        self.assertEqual(result, (2, 2, 0) if 'git' in grants else (2, 1, 1))
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(len(self.book.native_intents(self.position)), 5)
        self.assertIsNone(self.book.status()['pending'])

    def test_pi_link_never_escalates_commands_to_git(self):
        self.check_cli_relay('Pi', ('open', 'read', 'write', 'execute'))

    def test_codex_link_distinguishes_separate_git_approval(self):
        self.check_cli_relay('Codex', ('open', 'read', 'write', 'execute', 'git'))

    def test_cli_cannot_release_an_unreviewed_stream(self):
        self.start_cli()
        with self.assertRaises(meter.Stopped):
            self.gate.exchange(self.first)
        self.send.assert_not_called()

    def test_cli_refusal_at_open_never_dispatches(self):
        self.start_cli()
        with self.assertRaises(ValueError):
            self.cli(lambda *_: self.fail('ran'), authorize=lambda *_: False)
        item, = self.book.native_intents(self.position)
        self.assertFalse(item['intent']['allowed'])
        self.send.assert_not_called()

    def test_cli_wrong_first_prompt_never_dispatches(self):
        self.start_cli('Codex')
        with self.assertRaises(ValueError):
            self.cli(lambda post, vote: post(self.first.replace(b'public', b'drift'), {}))
        self.send.assert_not_called()

    def test_cli_cannot_reuse_or_resume_a_vote(self):
        self.start_cli()
        def run(post, vote):
            post(self.first, {})
            self.assertTrue(vote(self.callback('a')))
            with self.assertRaises(ValueError):
                vote(self.callback('a'))
            with self.assertRaises(ValueError):
                vote(self.callback('b'))
            with self.assertRaises(ValueError):
                post(self.follow, self.observed)
        self.cli(run)
        self.assertEqual(len(self.book.native_intents(self.position)), 3)
        self.assertEqual(self.send.call_count, 1)

    def test_cli_no_release_after_reentrant_cancellation_or_uncommitted_approval(self):
        self.start_cli()
        def approve(seq, *_):
            if seq > 1:
                self.gate.stop()
            return True

        def run(post, vote):
            post(self.first, {})
            with self.assertRaises(ValueError):
                vote(self.callback('a'))
            with self.assertRaises(ValueError):
                vote(self.callback('b'))
        self.cli(run, authorize=approve)
        self.assertEqual(len(self.book.native_intents(self.position)), 2)
        self.assertEqual(self.send.call_count, 1)

    def test_cli_failed_journal_commit_keeps_settlement_and_withholds_stream(self):
        self.start_cli('Codex')
        def run(post, vote):
            with patch.object(journal.Journal, 'record_native', side_effect=OSError):
                with self.assertRaises(OSError):
                    post(self.first, {})
            with self.assertRaises(ValueError):
                post(self.first, {})
        self.cli(run)
        self.assertEqual(len(self.book.native_intents(self.position)), 1)
        self.assertEqual(len(self.book.events(self.position)), 1)
        self.assertIsNone(self.book.status()['pending'])
        self.assertEqual(self.send.call_count, 1)

    def test_cli_journal_rejects_protocol_drift_and_repeated_proposals(self):
        self.start_cli('Codex')
        def run(post, vote):
            save = journal.Journal.record_native
            def inspect(book, stream, seq, intent, **opts):
                if seq == 2:
                    changes = [dict(protocol='chat'), dict(request=2)]
                elif seq == 4:
                    changes = [dict(proposal=1), dict(call_sha256=v.sha(b'a')),
                               dict(scope='deny', allowed=True), dict(scope='review', allowed=True)]
                else:
                    changes = []
                for change in changes:
                    with self.assertRaises(ValueError):
                        save(book, stream, seq, dict(intent, **change), **opts)
                return save(book, stream, seq, intent, **opts)
            with patch.object(journal.Journal, 'record_native', inspect):
                post(self.first, {})
                self.assertTrue(vote(self.callback('a')))
                self.assertEqual(vote(self.callback('b')), 'git')
        self.cli(run, grants=('open', 'read', 'write', 'execute', 'git'))
        self.assertEqual(len(self.book.native_intents(self.position)), 4)
        self.assertEqual(self.send.call_count, 1)

    def test_cli_changed_feedback_stops_before_dispatch(self):
        self.start_cli('Codex')
        def run(post, vote):
            post(self.first, {})
            vote(self.callback('a'))
            vote(self.callback('b'))
            post(self.follow, dict(self.observed, b='0'*64))
        with self.assertRaises(ValueError):
            self.cli(run)
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(self.book.status()['pending'])

    def test_two_distinct_metered_streams_only_after_amendment(self):
        position = v.ORDER[0]
        old, _ = self.start().exchange(encode(request()))
        self.assertTrue(old)
        self.book.finish(position, 'a'*64, invalid=True)
        prior = self.book.closed_history()
        self.review.return_value = (self.plan, prior)
        self.plan['amendments'].append(dict(position=position, original_sha256='a'*64,
                                         plan_sha256=self.book.plan, authorization_sha256='b'*64))
        def approve(*args):
            return dict(self.approve(*args), trial=2)
        new = attempt.Attempt(self.root, self.root, position, self.launch, approve, key='synthetic-only',
                                     max_tokens=4096, trial=2)
        new.exchange(encode(request()))
        for trial in (1, 2):
            event, = self.book.events(position, trial=trial)
            self.assertEqual(event['id'], 'R34-D1-A-'+str(trial)+'-1')
        self.assertEqual(self.send.call_count, 2)

    def start(self):
        return attempt.Attempt(self.root, self.root, v.ORDER[0], self.launch, self.approve,
                               key='synthetic-only', max_tokens=4096)

    def serve(self, *, task=b'public', vote=True, proposal=None, change_body=False, save=None, replies=None, sink=None, replay=False, contradict=False):
        self.send.side_effect = replies or [(200, encode(response())), (200, encode(response('done')))]
        self.sink, self.audit, self.votes = sink or BytesIO(), [], []
        self.gate = self.start()
        prompt = request()
        prompt['messages'][1]['content'] = v.canonical(dict(task='drift' if change_body else task.decode(), workspace_rules=None))
        first = encode(prompt)
        call = response()['choices'][0]['message']['tool_calls'][0]['function']
        args = call['arguments'].encode() if proposal is None else proposal
        result = dict(status='ok', output='read') if vote else dict(status='denied', output='permission denied')
        prompt['messages'].extend([response()['choices'][0]['message'],
                                   dict(role='tool', tool_call_id='call_0', content=v.canonical(result))])
        if contradict:
            prompt['messages'][-1]['content'] = v.canonical(dict(status='ok', output='read'))
        second = first if replay else encode(prompt)
        frames = (b'1 open 70 4096 %d\n' % len(task)+task+b'2 model %d\n' % len(first)+first
                  +b'3 approve 2 1 1 9 %d\nread_file' % len(args)+args+b'4 model %d\n' % len(second)+second)

        def approve(*fields):
            self.votes.append(fields)
            return fields[0] == 1 or vote

        def record(item):
            self.audit.append(item)
            return True

        return self.gate.serve_submission(BytesIO(frames), self.sink, task=task, authorize=approve,
                                          record=save or record)

    def test_native_pipe_requires_per_action_grants_and_settlement(self):
        self.assertEqual(self.serve(vote=False), (2, 0, 1))
        self.assertEqual([v[4] for v in self.votes], [b'open', b'read_file'])
        self.assertIn(b'3 no\n4 model ', self.sink.getvalue())
        self.assertTrue(self.sink.getvalue().endswith(encode(response('done'))))
        self.assertEqual([r['kind'] for r in self.audit], ['authorization', 'model', 'authorization', 'model'])
        self.assertFalse(self.audit[2]['allowed'])
        self.assertNotIn('sample', v.canonical(self.audit))
        self.assertNotIn('public', v.canonical(self.audit))
        self.assertEqual([r['id'] for r in self.audit if r['kind'] == 'model'],
                         [row['id'] for row in self.book.events(v.ORDER[0])])
        with self.assertRaises(meter.Stopped):
            self.gate.exchange(encode(request()))

    def test_reload_intents_after_release_without_raw_bytes(self):
        self.assertEqual(self.serve(), (2, 1, 0))
        recovered = journal.Journal(self.root, self.plan).native_intents(v.ORDER[0])
        self.assertEqual([r['intent'] for r in recovered], self.audit)
        self.assertEqual([r['sequence'] for r in recovered], [1, 2, 3, 4])
        self.assertEqual(len({r['stream'] for r in recovered}), 1)
        self.assertEqual([r['at_ms'] for r in recovered], [1000]*4)

    def test_recording_failure_never_releases_vote(self):
        def drop_table(intent):
            if intent['kind'] == 'authorization' and intent['action'] == 1:
                with self.book.transaction() as db:
                    db.execute('DROP TABLE native_intents')
            return True

        import sqlite3
        with self.assertRaises(sqlite3.OperationalError):
            self.serve(save=drop_table)
        self.assertEqual(self.send.call_count, 1)
        self.assertNotIn(b'3 yes', self.sink.getvalue())

    def test_late_action_does_not_leave_the_trusted_process(self):
        def late(intent):
            if intent['kind'] == 'authorization' and intent['action'] == 1:
                self.enterContext(patch('time.time_ns', return_value=5000*1_000_000))
            return True

        with self.assertRaises(ValueError):
            self.serve(save=late)
        self.assertEqual(self.send.call_count, 1)
        self.assertNotIn(b'3 yes', self.sink.getvalue())
        self.assertEqual(len(self.book.native_intents(v.ORDER[0])), 2)

    def cross_deadline(self, frame, deadline):
        transaction = journal.Journal.transaction

        def record(intent):
            self.audit.append(intent)
            if len(self.audit) == frame:
                self.clock.return_value = (deadline-1)*1_000_000
            return True

        @contextmanager
        def delayed_commit(*args, **kwargs):
            with transaction(*args, **kwargs) as db:
                yield db
            if len(self.audit) == frame:
                self.clock.return_value = deadline*1_000_000

        with patch.object(journal.Journal, 'transaction', delayed_commit):
            with self.assertRaisesRegex(ValueError, 'expired native release'):
                self.serve(save=record)
        rows = self.book.native_intents(v.ORDER[0])
        self.assertEqual(len(rows), frame)
        self.assertEqual(rows[-1]['at_ms'], deadline-1)
        self.assertEqual(len(self.book.events(v.ORDER[0])), int(frame > 1))
        self.assertEqual(self.send.call_count, int(frame > 1))
        self.assertIsNone(self.book.status()['pending'])

    def test_open_commit_crosses_service_window(self):
        self.cross_deadline(1, 5000)
        self.assertEqual(self.sink.getvalue(), b'')

    def test_model_commit_crosses_shorter_preflight_deadline(self):
        self.cross_deadline(2, 4999)
        self.assertEqual(self.sink.getvalue(), b'1 yes\n')

    def test_shorter_reply_deadline_does_not_expire_the_next_grant(self):
        review = self.approve

        def preflight(*args):
            proof = review(*args)
            return dict(proof, deadline_ms=2000) if len(self.proofs) == 1 else proof

        def record(intent):
            if intent.get('action') == 1:
                self.clock.return_value = 2000*1_000_000
            return True

        self.approve = preflight
        self.assertEqual(self.serve(save=record), (2, 1, 0))

    def test_action_commit_crosses_trial_deadline(self):
        self.root = self.root/'short'
        self.root.mkdir(mode=0o700)
        self.plan['policy']['max_ms'] = 3999
        self.plan['plan_sha256'] = v.plan_digest(self.plan)
        self.book = journal.create(self.root, self.plan)
        self.cross_deadline(3, 4999)
        reply = encode(response())
        self.assertEqual(self.sink.getvalue(), b'1 yes\n2 model %d\n' % len(reply) + reply)

    def test_native_pipe_rejects_changed_task_before_transmission(self):
        for opts in [dict(task=b'other'), dict(change_body=True)]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.serve(**opts)
            self.assertFalse(self.send.call_count)
            self.assertFalse(self.book.events(v.ORDER[0]))

    def test_revoke_while_reviewing_prevents_even_first_reservation(self):
        original = self.approve
        def cancel(*args):
            proof = original(*args)
            self.gate.stop()
            return proof

        self.approve = cancel
        with self.assertRaises(meter.Stopped):
            self.serve()
        self.send.assert_not_called()
        self.assertIsNone(self.book.status()['pending'])
        self.assertFalse(self.book.events(v.ORDER[0]))

    def test_revocation_after_reservation_leaves_hold_but_prevents_send(self):
        reserve = journal.Journal.reserve
        def cancel(*args, **kwargs):
            value = reserve(*args, **kwargs)
            self.gate.stop()
            return value

        with patch.object(journal.Journal, 'reserve', cancel), self.assertRaises(meter.Stopped):
            self.serve()
        self.send.assert_not_called()
        self.assertTrue(self.book.status()['pending'])

    def test_oversized_batch_reaches_native_adapter_without_action_authority(self):
        data = response()
        calls = data['choices'][0]['message']['tool_calls']
        calls.extend(dict(calls[0], id='extra_'+str(i)) for i in range(8))
        with self.assertRaises(ValueError):
            self.serve(replies=[(200, encode(data))])
        self.assertTrue(self.sink.getvalue().endswith(encode(data)))
        self.assertEqual(len(self.votes), 1)
        self.assertEqual(self.send.call_count, 1)

    def test_replayed_prompt_cannot_cause_a_second_dispatch(self):
        with self.assertRaises(ValueError):
            self.serve(replay=True)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(self.book.native_intents(v.ORDER[0])), 3)

    def test_denial_disagrees_with_observation_before_second_dispatch(self):
        with self.assertRaises(ValueError):
            self.serve(vote=False, contradict=True)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(self.book.events(v.ORDER[0])), 1)

    def test_native_pipe_never_asks_about_substituted_arguments(self):
        with self.assertRaises(ValueError):
            self.serve(proposal=b'{"path":"other"}')
        self.assertEqual(len(self.votes), 1)
        self.assertNotIn(b'3 yes\n', self.sink.getvalue())
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(self.book.status()['pending'])
        with self.assertRaises(meter.Stopped):
            self.gate.exchange(encode(request()))

    def test_unconfirmed_record_stops_before_response_release(self):
        with self.assertRaises(ValueError):
            self.serve(save=lambda item: item['kind'] != 'model')
        self.assertEqual(self.sink.getvalue(), b'1 yes\n')
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(self.book.status()['pending'])
        self.assertEqual(len(self.book.events(v.ORDER[0])), 1)

    def test_stopped_before_release_does_not_send_an_action(self):
        def revoke(row):
            if row['kind'] == 'authorization' and row['action'] == 1:
                self.gate.stop()
            return True

        with self.assertRaises(ValueError):
            self.serve(save=revoke)
        self.assertEqual(len(self.votes), 2)
        self.assertNotIn(b'3 yes', self.sink.getvalue())
        self.assertEqual(self.send.call_count, 1)

    def test_broken_pipe_after_settlement_does_not_restart_or_lose_charge(self):
        class Broken(BytesIO):
            def write(self, data):
                if data.startswith(b'2 model '):
                    raise BrokenPipeError
                return super().write(data)

        with self.assertRaises(BrokenPipeError):
            self.serve(sink=Broken())
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(self.book.events(v.ORDER[0])), 1)
        self.assertIsNone(self.book.status()['pending'])
        with self.assertRaises(ValueError):
            self.start()

    def test_pipe_drops_reply_and_retains_hold_after_unknown_charge(self):
        with self.assertRaises(meter.Stopped):
            self.serve(replies=[TimeoutError()])
        self.assertTrue(self.book.status()['pending'])
        self.assertEqual(self.sink.getvalue(), b'1 yes\n')
        self.assertEqual(len(self.votes), 1)
        self.assertEqual(self.send.call_count, 1)
        with self.assertRaises(ValueError):
            self.start()

    def test_send_once_consume_receipts_no_restart(self):
        gate = self.start()
        body = encode(request())
        wire, receipt = gate.exchange(body)
        self.assertEqual(wire, encode(response()))
        self.assertEqual(self.proofs, [body])
        self.assertEqual(self.send.call_args.args[2], body)
        self.assertEqual(receipt['request_sha256'], v.sha(body))
        self.assertEqual(self.book.events(v.ORDER[0])[0]['id'], receipt['id'])
        with self.assertRaises(ValueError):
            self.start()
        gate.stop()
        with self.assertRaises(meter.Stopped):
            gate.exchange(body)
        self.assertEqual(self.send.call_count, 1)

    def test_unknown_charge_cannot_dispatch_again(self):
        self.send.side_effect = TimeoutError
        gate = self.start()
        for _ in range(2):
            with self.assertRaises(meter.Stopped):
                gate.exchange(encode(request()))
        self.assertTrue(self.book.status()['pending'])
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.send.call_count, 1)

    def test_cannot_change_output_limit_within_frozen_plan(self):
        with patch.object(transport, 'deepseek_meter') as bind:
            for limit in (1, 4095, 4097, 393216):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    attempt.Attempt(self.root, self.root, v.ORDER[0], self.launch, self.approve,
                                    key='synthetic-only', max_tokens=limit)
            bind.assert_not_called()
        self.assertEqual(self.book.events(v.ORDER[0]), [])

    def test_mismatch_never_binds_a_transport(self):
        with patch.object(transport, 'deepseek_meter') as bind:
            for field in (*attempt.PLATFORM, *v.TASK_DIGESTS):
                old, self.launch[field] = self.launch[field], 'wrong'
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.start()
                self.launch[field] = old
            self.review.return_value = self.plan, [('unmatched', 1, 'a'*64, False, 'b'*64)]
            with self.assertRaises(ValueError):
                self.start()
            bind.assert_not_called()
        self.assertFalse(self.proofs)
        self.assertFalse(self.book.events(v.ORDER[0]))


if __name__ == '__main__':
    unittest.main()
