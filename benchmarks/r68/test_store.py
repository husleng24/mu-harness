"""Offline native decision_peer plus Store. Only synthetic files and native edits."""
from contextlib import closing
from copy import deepcopy
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'decision'))
from r68.trace import analyze, capture, v
from agent import reply
from repository import propose
from terminal import chat_packet, interact

PEER = TRACE = None


def fingerprint(data):
    requests, replies, votes, output = data
    return v.object_digest(dict(requests=requests, replies=replies, votes=votes, final=v.sha(output)))


def run(peer, work, db, enabled, conflict=None):
    task = 'Replace the pending line after reading the file.'
    target = work/'user-content'
    prefix = b'user pending line\n' if conflict == 'multiple_matches' else b'user line\n'
    target.write_bytes(prefix + (b'Pending\n' if conflict == 'no_match' else b'pending\n'))
    initial = v.sha(target.read_bytes())
    events, sent, received, votes = [], [], [], []

    def edit(old='pending', new='ok'):
        return dict(path=target.name, edits=[dict(old_text=old, new_text=new)])

    first = edit()
    if conflict == 'target_missing':
        first['path'] = 'absent'
    if conflict == 'overlapping_edits':
        first['edits'].append(dict(old_text='ending', new_text='done'))
    repairs = {'no_match': edit('Pending'), 'multiple_matches': edit('\npending', '\nok'),
               'overlapping_edits': edit(), 'target_missing': edit()}

    def emit(kind, **fields):
        if enabled:
            events.append(dict(kind=kind, ns=time.monotonic_ns(), **fields))

    def respond(body, turn):
        if enabled and turn in (2, 3):
            emit('result', request=2*turn, after_sha256=v.sha(target.read_bytes()))
        raw = v.canonical(body).encode()
        sent.append(v.sha(raw))
        emit('model', request=2*turn+1, body=raw)
        if not turn:
            text = propose('read_file', dict(path=target.name, offset=0, length=4096))
        else:
            last = body['messages'][-1]
            observed = v.parse(last['content'])
            if last['role'] == 'user':
                observed = observed['records'][-1]
            if observed['status'] == 'error':
                failure = v.parse(observed['output'])
                if failure['error'] != conflict or v.sha(target.read_bytes()) != initial:
                    raise AssertionError(f'unexpected edit failure or workspace change: {failure["error"]}')
                text = propose('apply_edits', repairs[failure['error']])
            elif observed['status'] == 'denied' or (observed['status'] == 'ok' and
                    v.parse(observed['output']).get('content') == target.read_text()):
                text = propose('apply_edits', first)
            elif observed['status'] == 'ok' and v.parse(observed['output']).get('applied'):
                text = 'edited'
            else:
                raise AssertionError('unexpected native observation')
        wire = chat_packet(reply(text, turn+1)['response']).encode()
        received.append(v.sha(wire))
        emit('reply', request=2*turn+1, body=wire)
        return dict(text=text), None

    def authorize(review):
        # The original control denies the first request. Conflict cases approve both edits.
        expected = {2: first if conflict else None, 3: repairs.get(conflict, first)}
        allow = review['name'] == 'apply_edits' and review['args'] == expected[review['turn']]
        votes.append((review, allow))
        if enabled:
            emit('vote', request=review['request'], model=review['model'], action=review['action'],
                 tool=review['name'], args=review['args'], allowed=allow, before_sha256=v.sha(target.read_bytes()))
        return allow

    emit('start')
    db.mkdir(mode=0o700)
    result = interact([peer, 'run', '--provider', 'deepseek', '--model', 'local', '--workspace', str(work),
                       '--store', str(db), '--allow-read', '--allow-write', '--requests', '10',
                       '--reasoning-effort', 'high', '--max-tokens', '8192', '--', task],
                      respond, authorize, chat=True)
    if result['exit'] or result['error'] or result['answer'] != 'edited':
        raise AssertionError('offline peer failed')
    return (sent, received, votes, target.read_bytes()), dict(
        db=db/'memory.sqlite3', run=1, task_sha256=v.sha(task.encode()), initial_sha256=initial,
        events=events, review=dict(complete=True, facts=[dict(request=2, kind='relevant', proof_sha256='f'*64)]))


class Store(unittest.TestCase):
    def setUp(self):
        if not PEER:
            self.skipTest('run this test with the local decision_peer')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root/'work'
        self.work.mkdir()
        self.baseline, _ = run(PEER, self.work, self.root/'without', False)
        self.captured, self.args = run(PEER, self.work, self.root/'with', True)

    def test_real_unmodified_host_and_redacted_projection(self):
        self.assertEqual(self.baseline, self.captured)
        print(v.canonical(dict(collector_on_sha256=fingerprint(self.captured),
                               collector_off_sha256=fingerprint(self.baseline))), flush=True)
        self.assertEqual(self.captured[-1], b'user line\nok\n')
        path = self.args['db']
        before = hashlib.sha256(path.read_bytes()).digest()
        trace = capture(**self.args)
        self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), before)
        self.assertEqual(capture(**self.args), trace)
        encoded = v.canonical(trace)
        for private in ('user-content', 'pending', 'edited', 'permission denied', 'apply_edits', 'user line'):
            self.assertNotIn(private, encoded)
        out = analyze(trace)
        self.assertTrue(out['complete_capture'])
        self.assertEqual(out['stop'], 'not_retested')
        self.assertEqual((out['requests'], out['executed'], out['actions'], out['repeated']), (4,2,3,1))
        self.assertEqual(out['first_change'], 6)
        self.assertEqual(out['first']['edit_proposed']['request'], 4)
        self.assertEqual(out['first']['edit_executed']['request'], 6)
        self.assertEqual(trace['turns'][1]['calls'][0]['rejection'], 'denied')
        self.assertEqual([t['calls'][0]['shown_request'] for t in trace['turns'][:-1]], [3,5,7])
        self.assertEqual(out['final_sha256'], v.sha(self.captured[-1]))
        if TRACE:
            with TRACE.open('x', encoding='utf-8') as output:
                output.write(encoded+'\n')

    def test_missing_private_evidence_stays_unknown(self):
        self.args['events'] = self.args['events'][:1]
        trace = capture(**self.args)
        self.assertEqual(trace['turns'][1]['calls'][0]['rejection'], 'unknown')
        out = analyze(trace)
        self.assertFalse(out['complete_capture'])
        self.assertEqual(out['first']['feedback']['state'], 'unknown')
        self.assertIsNone(out['first_change'])

    def test_native_conflict_then_repair(self):
        for conflict in ('no_match', 'multiple_matches', 'overlapping_edits', 'target_missing'):
            with self.subTest(conflict=conflict):
                (_, _, votes, output), args = run(PEER, self.work, self.root/conflict, True, conflict)
                prefix = b'user pending line\n' if conflict == 'multiple_matches' else b'user line\n'
                self.assertEqual(output, prefix + b'ok\n')
                self.assertEqual([allowed for _, allowed in votes], [True, True])
                trace = capture(**args)
                failed = trace['turns'][1]['calls'][0]
                operation = 'missing' if conflict == 'target_missing' else 'conflict'
                self.assertEqual((failed['operation'], failed['status'], failed['shown_request']),
                                 (operation, 'error', 5))
                self.assertFalse((self.work/'absent').exists())
                self.assertEqual(failed['before_sha256'], failed['after_sha256'])
                out = analyze(trace)
                self.assertTrue(out['complete_capture'])
                self.assertEqual((out['edit_attempts'], out['edit_executions']), (2, 2))
                self.assertEqual((out['first']['edit_executed']['request'], out['first_change']), (4, 6))
                self.assertEqual(out['final_sha256'], v.sha(output))
                self.assertEqual(out['stop'], 'not_retested')

    def test_missing_target_requires_a_distinct_clean_receipt(self):
        _, args = run(PEER, self.work, self.root/'missing', True, 'target_missing')
        args['events'] = args['events'][:1]
        self.assertFalse(analyze(capture(**args))['complete_capture'])
        with closing(sqlite3.connect(args['db'], isolation_level=None)) as db:
            (raw,), = db.execute("SELECT body FROM records WHERE request=4 AND kind='observation'")
            body = v.parse(raw)
            update = "UPDATE records SET body=? WHERE request=4 AND kind='observation'"
            for key, value in (('error', 'target_type_or_permissions'), ('applied', None),
                               ('cleanup_pending', True), ('cleanup_error', 'directory_close'),
                               ('error', 'no_match'), ('edit_index', 1), ('change', {})):
                with self.subTest(key=key, value=value):
                    db.execute(update, (v.canonical(body | {key: value}),))
                    self.assertRaises(ValueError, capture, **args)
            db.execute(update, (raw,))
            db.execute("UPDATE attempts SET kind='conflict' WHERE request=4")
            self.assertRaises(ValueError, capture, **args)

    def test_conflict_requires_native_failure_receipt(self):
        _, args = run(PEER, self.work, self.root/'conflict', True, 'no_match')
        # Omit the wire to isolate Store validation from the next request's copy.
        args['events'] = args['events'][:1]
        self.assertFalse(analyze(capture(**args))['complete_capture'])
        with closing(sqlite3.connect(args['db'], isolation_level=None)) as db:
            (raw,), = db.execute("SELECT body FROM records WHERE request=4 AND kind='observation'")
            body = v.parse(raw)
            update = "UPDATE records SET body=? WHERE request=4 AND kind='observation'"
            for key, value in (('error', 'target_type_or_permissions'), ('applied', True),
                               ('cleanup_pending', True), ('cleanup_error', 'close'),
                               ('error', 'overlapping_edits'), ('change', {}), ('durability_confirmed', True),
                               ('edit_index', 0), ('edit_index', 2)):
                with self.subTest(key=key, value=value):
                    db.execute(update, (v.canonical(body | {key: value}),))
                    self.assertRaises(ValueError, capture, **args)
            db.execute(update, (raw,))
            db.execute("UPDATE attempts SET reviewed=1 WHERE request=4")
            self.assertRaises(ValueError, capture, **args)
            db.execute("UPDATE attempts SET reviewed=0 WHERE request=4")
            db.execute("UPDATE records SET name='write_file' WHERE request=3 AND kind='proposal'")
            self.assertRaises(ValueError, capture, **args)

    def test_swapped_vote_wire_and_store(self):
        for kind, key, value in (('vote', 'action', 2), ('vote', 'tool', 'write_file'),
                                 ('vote', 'args', {}), ('reply', 'body', b'{}'), ('model', 'body', b'{}')):
            events = deepcopy(self.args['events'])
            next(e for e in events if e['kind'] == kind)[key] = value
            with self.subTest(kind=kind, key=key), self.assertRaises(ValueError):
                capture(**(self.args | dict(events=events)))
        with closing(sqlite3.connect(self.args['db'])) as conn:
            conn.execute("UPDATE records SET body='altered' WHERE idx=9")
            conn.commit()
        self.assertRaises(ValueError, capture, **self.args)


if __name__ == '__main__':
    PEER = Path(sys.argv.pop(1)).resolve()
    TRACE = None
    if '--trace' in sys.argv:
        index = sys.argv.index('--trace')
        TRACE = Path(sys.argv.pop(index+1))
        sys.argv.pop(index)
    unittest.main()
