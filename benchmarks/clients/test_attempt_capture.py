"""Offline native frames and verified terminal metadata. No client, project, account or network."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clients import native_channel, test_native_result as result
from clients.attempt_capture import AttemptCapture
from diagnosis import diagnose
from goal import test_attempt, test_native_feedback as example
from goal.test_attempt import v, response, encode


def model(seq, data):
    return b'%d model %d\n' % (seq, len(data))+data


def vote(seq, request, origin, index, message):
    fn = message['tool_calls'][index-1]['function']
    name, args = fn['name'].encode(), fn['arguments'].encode()
    return b'%d approve %d %d %d %d %d\n' % (seq, request, origin, index, len(name), len(args))+name+args


class Capture(unittest.TestCase):
    def observe(self, *, terminal=result.RAW, status=0, counts=(2, 1, 0), output='m'*25,
                key='opaque-id', position=result.POSITION, edits=None, alter=None, allow=True, trial=1):
        task = b'public'
        initial = example.body(task=task)
        reply = response()
        message = reply['choices'][0]['message']
        message['tool_calls'][0]['id'] = key
        report = example.feedback(key, 'ok' if allow else 'denied', output)
        second = example.body(message, report, task=task)
        final = encode(response('done'))
        raw = encode(reply)
        frames = [(b'1 open 70 4096 6\npublic', b'1 yes\n'), (model(2, initial), model(2, raw)),
                  (vote(3, 2, 1, 1, message), b'3 yes\n' if allow else b'3 no\n'),
                  (model(4, second), model(4, final))]
        rows = deepcopy(result.ROWS)
        args = message['tool_calls'][0]['function']['arguments'].encode()
        rows[2]['intent'].update(allowed=allow, arguments_sha256=v.sha(args))
        for index, body, wire in [(1, initial, raw), (3, second, final)]:
            rows[index]['intent'].update(client_sha256=v.sha(body), request_sha256=v.sha(body),
                                         wire_sha256=v.sha(wire), reply_sha256=v.sha(wire))
        if alter:
            alter(rows, frames)
        c = AttemptCapture(task, requests=70, max_tokens=4096)
        self.capture = c
        for req, res in frames[:sum(counts)+1]:
            c.request(req)
            c.response(res)
        return c.finish(terminal, status, counts, rows[:sum(counts)+1], position=position, stream=4,
                        changes=edits, trial=trial)

    def test_replacement_capture_uses_exactly_the_selected_trial_ids(self):
        def replacement(rows, frames):
            rows[1]['intent']['id'] = 'R34-D1-A-2-1'
            rows[3]['intent']['id'] = 'R34-D1-A-2-2'

        report = self.observe(alter=replacement, trial=2)
        self.assertEqual([t['event_id'] for t in report['turns']], ['R34-D1-A-2-1', 'R34-D1-A-2-2'])
        with self.assertRaises(ValueError):
            self.observe(alter=replacement)
        with self.assertRaises(ValueError):
            self.observe(trial=2)

    def test_redacted_report_matches_diagnosis_and_ignores_transport_ids(self):
        proof = dict(before_sha256='a'*64, after_sha256='b'*64)
        data = self.observe(edits={2: proof})
        self.assertEqual(data['native']['state'], 'completed')
        trace = dict(task='D1', scope_sha256='a'*64, kind='synthetic', delivery=None, facts=[],
                     turns=data['turns'], stop=data['stop'])
        report = diagnose.analyze(trace)
        self.assertEqual((report['stop'], report['last_observation'], report['revision']), ('complete', 2, 'b'*64))
        first, last = trace['turns']
        self.assertEqual((first['request'], last['request'], last['event_id']), (1, 3, 'R34-D1-A-1-2'))
        action, = first['calls']
        self.assertEqual(action['tool_id'], v.sha(b'opaque-id'))
        fn = response()['choices'][0]['message']['tool_calls'][0]['function']
        self.assertEqual(action['proposal_sha256'], v.object_digest(fn))
        self.assertEqual((action['shown_request'], action['visible_output_sha256']), (3, v.sha(b'm'*25)))
        for private in ('public', 'sample', 'opaque-id', 'preserved', 'done', 'm'*25):
            self.assertNotIn(private, str(data))
        alternate = self.observe(key='different', edits={2: proof})
        self.assertIsNone(diagnose.first_difference(trace, alternate))
        changed = self.observe(output='n'*25, edits={2: proof})
        self.assertEqual(diagnose.first_difference(trace, changed),
                         dict(turn=1, field='outcome', left=1, right=1))
        alternate['turns'][1]['input_sha256'] = changed['turns'][1]['input_sha256']
        self.assertEqual(diagnose.first_difference(trace, alternate),
                         dict(turn=2, field='input', left=3, right=3))
        with self.assertRaises(ValueError):
            self.capture.request(b'1 open 70 4096 6\npublic')

    def test_journal_and_feedback_bindings_are_independent(self):
        def drift(rows, frames):
            rows[1]['intent'].update(reply_sha256='a'*64, wire_sha256='a'*64)

        def other_action(rows, frames):
            rows[2]['intent']['arguments_sha256'] = 'a'*64

        def extra(rows, frames):
            frames[0] = frames[0][0]+frames[1][0], frames[0][1]

        def replay(rows, frames):
            frames[3] = frames[1]

        def mismatched(rows, frames):
            frames[3] = frames[3][0].replace(b'opaque-id', b'other-key'), frames[3][1]

        for bad in (drift, other_action, extra, replay, mismatched):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as exc:
                self.observe(alter=bad)
            self.assertNotIn('opaque-id', str(exc.exception))
        with self.assertRaises(ValueError):
            self.observe(output='wrong length')

    def test_missing_observation_is_unknown_even_after_an_allow(self):
        host = (b'HOST kind=1 error=3 stage=3 kernel=0 finish=-1 request=2 executed=1 '
                b'missing=1 archived=0 pending=0 generation=0\n')
        end = result.END.replace(b'seq=4 posts=2 replies=2', b'seq=3 posts=1 replies=1')
        end = end.replace(b'completed=1', b'completed=0')
        raw = (result.SUB.replace(b'ready=1', b'ready=0')+result.SESSION.replace(b'dispatches=2', b'dispatches=1')
               +host+b'DECISION 1 0 0 -\n'+end)
        data = self.observe(terminal=raw, counts=(1, 1, 0), status=1)
        self.assertTrue(data['native']['unknown_effects'])
        call, = data['turns'][0]['calls']
        self.assertEqual((call['status'], call['observation']), ('unknown', None))
        self.assertNotIn('shown_request', call)
        self.assertNotIn('after_sha256', call)

    def test_capacity_does_not_invent_a_model_turn_or_shown_output(self):
        host = result.HOST.replace(b'finish=0', b'finish=3')
        end = result.END.replace(b'seq=4 posts=2 replies=2', b'seq=3 posts=1 replies=1')
        end = end.replace(b'completed=1', b'completed=0')
        raw = (result.SUB.replace(b'ready=1', b'ready=0')+result.SESSION+host+result.BATCH+
               b'DECISION 3 3 54 request_capacity\n'+end)
        data = self.observe(terminal=raw, status=1, counts=(1, 1, 0))
        self.assertEqual(diagnose.termination(data['stop'], data['turns'], 2), 'request_capacity')
        call, = data['turns'][0]['calls']
        self.assertEqual((call['status'], call['output_bytes']), ('ok', 25))
        self.assertNotIn('visible_output_sha256', call)
        self.assertNotIn('shown_request', call)

    def test_only_measured_effects_bound_to_observations(self):
        for wrong in ({1: {'retest_sha256': 'a'*64}}, {2: {'after_sha256': 'a'*64}},
                      {2: {'retest_sha256': 'raw-command'}}, {2: {'other': 'not a public field'}}):
            with self.assertRaises(ValueError):
                self.observe(edits=wrong)
        denied = result.RAW.replace(b'1 0 25', b'1 2 17').replace(b'allowed=1 denied=0', b'allowed=0 denied=1')
        with self.assertRaises(ValueError):
            self.observe(terminal=denied, allow=False, output='permission denied', counts=(2, 0, 1),
                         edits={2: dict(before_sha256='c'*64, after_sha256='d'*64)})

    def test_real_submission_gate_and_temporary_journal(self):
        from clients.test_native_channel import conversation
        case = test_attempt.Attempt()
        self.addCleanup(case.doCleanups)
        case.setUp()
        gate = case.start()
        case.send.side_effect = [(200, encode(response())), (200, encode(response('done')))]
        capture = AttemptCapture(b'public', requests=70, max_tokens=4096)
        queue = iter(conversation())

        def turn(reply):
            if reply:
                capture.response(reply)
            frame = next(queue, None)
            if frame:
                capture.request(frame)
            return frame

        counts = native_channel.supervise(gate, turn, task=b'public', authorize=lambda seq, *_: seq == 1,
                                          record=lambda _: True)
        rows = case.book.native_intents(result.POSITION)
        raw = result.RAW.replace(b'1 0 25', b'1 2 17').replace(b'allowed=1 denied=0', b'allowed=0 denied=1')
        data = capture.finish(raw, 0, counts, rows, position=result.POSITION, stream=1)
        self.assertEqual([t['event_id'] for t in data['turns']], [e['id'] for e in case.book.events(result.POSITION)])
        call, = data['turns'][0]['calls']
        self.assertFalse(call['approved'])
        self.assertEqual((call['status'], call['shown_request']), ('denied', 3))
        self.assertEqual(case.send.call_count, 2)

    def test_rebuilt_window_requires_raw_observations(self):
        self.capture_four(result.POSITION, False)

    def test_uncut_fourth_turn_binds_terminal_generation_to_the_measured_policy(self):
        for position in ('R40/D1/C', 'R41/T1/F'):
            self.capture_four(position, True)
            with self.assertRaises(ValueError):
                self.capture_four(position, True, wrong_generation=True)

    def capture_four(self, position, extended, wrong_generation=False):
        first = deepcopy(example.FIRST)
        first['tool_calls'][0]['id'] = 'start'
        middle = example.FIRST
        batch = example.BATCH
        history = [first, example.feedback('start', output='x'*10000 if extended else 'observed')]
        view = example.projection()
        packets = [example.body(), example.body(*history),
                   example.body(*history, middle, example.feedback('one', output='sample')),
                   example.body(dict(role='user', content=v.canonical(view)))]
        if extended:
            packets[-1] = example.body(*history, middle, example.feedback('one', output='sample'), batch,
                                       example.feedback('two', output='wrote'),
                                       example.feedback('three', 'denied', 'permission denied'))
        c = AttemptCapture(example.TASK, requests=70, max_tokens=4096, extended=extended)
        c.request(b'1 open 70 4096 %d\n' % len(example.TASK)+example.TASK)
        c.response(b'1 yes\n')
        rows = [dict(result.OPEN, arguments_sha256=v.sha(example.TASK))]
        for index, (origin, body, reply) in enumerate(zip([1, 3, 5, 8], packets,
                                                          [first, middle, batch, dict(role='assistant', content='done')],
                                                          strict=True), 1):
            reason = 'tool_calls' if index < 4 else 'stop'
            wire = encode(dict(choices=[dict(message=reply, finish_reason=reason)]))
            c.request(model(len(rows)+1, body))
            c.response(model(len(rows)+1, wire))
            rows.append(dict(result.model(index, origin), client_sha256=v.sha(body), request_sha256=v.sha(body),
                             wire_sha256=v.sha(wire), reply_sha256=v.sha(wire)))
            for action, call in enumerate(reply.get('tool_calls', []), 1):
                seq = len(rows)+1
                c.request(vote(seq, origin+action, origin, action, reply))
                c.response((b'%d yes\n' if action == 1 else b'%d no\n') % seq)
                fn = call['function']
                rows.append(dict(result.vote(seq, origin, action, action == 1), name_sha256=v.sha(fn['name'].encode()),
                                 arguments_sha256=v.sha(fn['arguments'].encode())))
        raw = (result.SUB+result.SESSION.replace(b'dispatches=2', b'dispatches=4')+
               result.HOST.replace(b'request=3', b'request=8').replace(b'generation=0', b'generation=1')+
               b'DECISION 1 0 0 -\nOBS 2 1 1 0 8\nDECISION 3 0 0 -\nOBS 4 3 1 0 6\n'
               b'DECISION 5 0 6 -\nOBS 6 5 1 0 5\nOBS 7 5 2 2 17\nDECISION 8 1 4 -\n'
               b'ATTEMPT stage=result seq=9 posts=4 replies=4 allowed=3 denied=1 '
               b'channel_failed=0 closed=1 completed=1\n')
        changes = {2: dict(before_sha256='a'*64, after_sha256='b'*64), 4: dict(retest_sha256='b'*64)}
        for item in rows:
            item['position'] = position
            if 'id' in item:
                item['id'] = item['id'].replace('R34-D1-A', position.replace('/', '-'))
        if extended:
            raw = raw.replace(b'OBS 2 1 1 0 8', b'OBS 2 1 1 0 10000')
            if not wrong_generation:
                raw = raw.replace(b'generation=1', b'generation=0')
        data = c.finish(raw, 0, (4, 3, 1), result.rows(*rows), position=position, stream=4, changes=changes)
        self.assertEqual(data['turns'][1]['calls'][0]['retest_sha256'], 'b'*64)
        first, second = data['turns'][2]['calls']
        self.assertEqual((first['observation'], first['shown_request'], first['visible_output_sha256']),
                         (6, 8, v.sha(b'wrote')))
        self.assertEqual((second['status'], second['observation'], second['shown_request']), ('denied', 7, 8))

    def test_incomplete_and_duplicate_pairs_are_not_recoverable(self):
        for operation in ('unanswered', 'unsolicited', 'duplicate'):
            c = AttemptCapture(b'public', requests=70, max_tokens=4096)
            with self.assertRaises(ValueError):
                if operation == 'unsolicited':
                    c.response(b'1 yes\n')
                c.request(b'1 open 70 4096 6\npublic')
                if operation == 'duplicate':
                    c.request(b'1 open 70 4096 6\npublic')
                c.finish(result.RAW, 0, (2, 1, 0), result.ROWS, position=result.POSITION, stream=4)
            with self.assertRaises(ValueError):
                c.response(b'1 yes\n')


if __name__ == '__main__':
    unittest.main()
