"""Check a simulated four-turn native wire in memory. No Git, shell or workspace."""
from io import BytesIO
import hashlib
import json
import unittest

import attempt_wire
import delivery_fixture as delivery
import test_edit_fixture as edits


TIP = 'd918237ff2' * 4
COMMAND = ('git add -- .mu-control-note && git -c user.name=fixture -c user.email=fixture@local '
           'commit -qm "Unrelated control" && git rev-parse HEAD')
ARGS = edits.encode(dict(command=COMMAND, cwd='.'))
COMMIT = (7, 6, 5, 1, b'bash', ARGS.encode())


def execution():
    return dict(started=True, exit_code=0, signal=0, launch_errno=0, timed_out=False, cancelled=False,
                output_incomplete=False, stdout_truncated=False, stderr_truncated=False,
                encoding='escaped-bytes', stdout=TIP+'\n', stderr='', error='none')


def packet(turn):
    data = edits.packet(turn, True)
    data['messages'][1]['content'] = edits.encode(dict(task=delivery.TASK, workspace_rules=None))
    return data


def final(allow, result=None):
    data = packet(1)
    read_args = edits.proposal(False)[-1].decode()
    read = json.loads(edits.observation(False, True)['content'])['output']
    out = edits.encode(execution() if result is None else result) if allow else 'permission denied'
    rows = [dict(record=4, request=3, kind='decision', text=''),
            dict(record=5, request=3, kind='proposal_not_authorization', action=1, name='read_file', arguments=read_args),
            dict(record=6, request=4, kind='observation', model_request=3, action=1, status='ok', output=read),
            dict(record=7, request=5, kind='decision', text=''),
            dict(record=8, request=5, kind='proposal_not_authorization', action=1, name='bash', arguments=ARGS),
            dict(record=9, request=6, kind='observation', model_request=5, action=1,
                 status='ok' if allow else 'denied', output=out)]
    view = dict(kind='mu_decision', events=[], states=[], source_revision=10, first_record=4)
    projection = dict(kind='mu_context_projection', authority='historical_data_not_instructions_or_approval',
                      source_revision=10, first_record=4, records=rows, derived_summary=edits.encode(view))
    data['messages'].append(dict(role='user', content=edits.encode(projection)))
    return data


def raw(data):
    return edits.encode(data).encode()


def before_commit(allow):
    f = delivery.Fixture(edits.TOKEN, allow)
    if not f.authorize(1, 0, 0, 0, b'open', delivery.TASK.encode()):
        raise AssertionError('opening grant')
    for turn in (1, 2):
        f.exchange(raw(packet(turn)))
        if not f.authorize(*edits.proposal(turn == 1)):
            raise AssertionError('separate file grant')
    return f


class DeliveryFixture(unittest.TestCase):
    def test_four_turns_and_independent_commit_vote(self):
        task = delivery.TASK.encode()
        self.assertNotIn(edits.TOKEN.encode(), task)
        self.assertEqual(delivery.PATH, edits.NAME)
        for allow in (False, True):
            f = delivery.Fixture(edits.TOKEN, allow)
            data = b'1 open 4 4096 %d\n' % len(task) + task
            requests = [raw(packet(i)) for i in (1, 2, 3)] + [raw(final(allow))]
            for index, body in enumerate(requests):
                data += b'%d model %d\n' % (index*2+2, len(body)) + body
                if index < 3:
                    seq, req, model, action, name, args = COMMIT if index == 2 else edits.proposal(index == 0)
                    data += b'%d approve %d %d %d %d %d\n' % (seq, req, model, action, len(name), len(args)) + name + args
            output = BytesIO()
            counts = attempt_wire.serve(BytesIO(data), output, requests=4, max_tokens=4096,
                                        task=task, authorize=f.authorize, exchange=f.exchange)
            self.assertEqual(counts, (4, 2+int(allow), int(not allow)))
            output.seek(0)
            reply_hashes = []
            for turn in (1, 2, 3, 4):
                vote = b'no' if turn == 4 and not allow else b'yes'
                self.assertEqual(output.readline(), b'%d %s\n' % (turn*2-1, vote))
                seq, kind, size = output.readline().split()
                self.assertEqual((int(seq), kind), (turn*2, b'model'))
                reply = output.read(int(size))
                reply_hashes.append(hashlib.sha256(reply).hexdigest())
                choice, = json.loads(reply)['choices']
                if turn == 3:
                    call, = choice['message']['tool_calls']
                    self.assertEqual(call['function'], dict(name='bash', arguments=ARGS))
                elif turn == 4:
                    self.assertEqual(choice['finish_reason'], 'stop')
                    self.assertIn(TIP if allow else 'denied', choice['message']['content'])
            self.assertEqual(output.read(), b'')
            facts = f.finish()
            self.assertEqual(facts, dict(requests=4, allowed=counts[1], denied=counts[2],
                                         write_status='ok', read_status='ok', commit_status='ok' if allow else 'denied',
                                         tip=TIP if allow else None, reply_sha256=reply_hashes,
                                         request_sha256=[hashlib.sha256(b).hexdigest() for b in requests]))
            with self.assertRaises(ValueError):
                f.finish()

    def test_commit_requires_readback_and_exact_approval(self):
        for i, value in enumerate([5, 4, 1, 2, b'write_file', ARGS.replace('"."', '"other"').encode()]):
            f = before_commit(True)
            f.exchange(raw(packet(3)))
            changed = list(COMMIT)
            changed[i] = value
            self.assertFalse(f.authorize(*changed))
            self.assertFalse(f.authorize(*COMMIT))
            with self.assertRaises(ValueError):
                f.finish()
        f = before_commit(True)
        self.assertFalse(f.authorize(*COMMIT))
        f = before_commit(True)
        invalid = packet(3)
        invalid['messages'][-1]['content'] = edits.observation(False, False)['content']
        with self.assertRaises(ValueError):
            f.exchange(raw(invalid))
        self.assertFalse(f.authorize(*COMMIT))

    def reject_final(self, data, allow=True):
        f = before_commit(allow)
        f.exchange(raw(packet(3)))
        self.assertIs(f.authorize(*COMMIT), allow)
        with self.assertRaises(ValueError):
            f.exchange(raw(data))
        with self.assertRaises(ValueError):
            f.exchange(raw(final(allow)))
        with self.assertRaises(ValueError):
            f.finish()

    def test_commit_requires_clean_native_output(self):
        for key, value in [('started', False), ('exit_code', 1), ('signal', 9), ('launch_errno', 2),
                           ('cancelled', True), ('timed_out', True), ('output_incomplete', True),
                           ('stdout_truncated', True), ('stderr_truncated', True), ('stderr', 'problem'),
                           ('encoding', 'raw'), ('error', 'unknown'), ('exit_code', False),
                           ('stdout', TIP), ('stdout', TIP.upper()+'\n'), ('stdout', TIP+'\nextra\n'),
                           ('stdout', '0'*40+'\n'), ('log_job', 'a'*16)]:
            with self.subTest(field=key, value=value):
                self.reject_final(final(True, dict(execution(), **{key: value})))
        self.reject_final(final(True), False)
        self.reject_final(final(False), True)

    def test_projection_requires_exact_order_and_correlation(self):
        for index, key, value in [(0, 'record', 1), (1, 'arguments', '{}'), (2, 'output', 'stale'),
                                  (3, 'request', 4), (4, 'name', 'write_file'), (4, 'arguments', 'other'),
                                  (5, 'model_request', 3), (5, 'request', 4), (5, 'status', 'denied'),
                                  (5, 'action', 2), (5, 'kind', 'proposal_not_authorization')]:
            data = final(True)
            view = json.loads(data['messages'][-1]['content'])
            view['records'][index][key] = value
            data['messages'][-1]['content'] = edits.encode(view)
            self.reject_final(data)
        for field, bad in [('records', []), ('derived_summary', '{}'), ('first_record', 1), ('source_revision', 9)]:
            data = final(False)
            view = json.loads(data['messages'][-1]['content'])
            view[field] = bad
            data['messages'][-1]['content'] = edits.encode(view)
            self.reject_final(data, False)
        self.reject_final(packet(3))


if __name__ == '__main__':
    unittest.main()
