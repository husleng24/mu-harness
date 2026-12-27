"""Replacement attempts in disposable local databases. No credentials, providers or study records."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import journal
from goal.journal import v

POSITION = v.ORDER[0]
FIRST = v.sha(b'first')
SECOND = v.sha(b'second')
USAGE = dict(input=2, hit=1, miss=1, output=1, charged=6, model='fixture')
OPEN = dict(position=POSITION, kind='authorization', seq=1, request=0, model=0, action=0,
            name_sha256=v.sha(b'open'), arguments_sha256=v.sha(b'fixture'), allowed=True)


def model(number, request=1):
    return dict(position=POSITION, kind='model', request=request, id=number, protocol='chat',
                client_sha256='a'*64, request_sha256='a'*64, reply_sha256='b'*64, wire_sha256='b'*64)


class Replacement(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(v, 'registration'))  # Only the ledger and its amendment checks are under test.
        self.enterContext(patch('time.time_ns', return_value=1000000000))
        self.plan = dict(plan_sha256='a'*64, amendments=[], policy=dict(
            total_units=40, trial_units=20, max_requests=2, max_ms=1000, model='fixture', effort='high',
            window=dict(start_ms=1000, end_ms=4000), rates=dict(hit=1, miss=2, output=3)))
        self.revision = dict(position=POSITION, authorization_sha256='b'*64,
                             original_sha256=FIRST, plan_sha256=self.plan['plan_sha256'])
        self.original = journal.create(self.folder, self.plan)

    def revised(self, **changes):
        return journal.Journal(self.folder, dict(self.plan, amendments=[dict(self.revision, **changes)]))

    def first(self, invalid=True):
        stream = self.original.record_native(None, 1, OPEN)
        self.original.reserve(POSITION, 'old', 3, 2)
        self.original.reconcile('old', **USAGE)
        self.original.record_native(stream, 2, model('old'))
        self.original.finish(POSITION, FIRST, invalid=invalid)
        return stream

    def deny(self, book):
        with self.assertRaises(ValueError):
            book.record_native(None, 1, OPEN, trial=2)
        with self.assertRaises(ValueError):
            book.reserve(POSITION, 'replacement', 3, 2, trial=2)
        self.assertFalse(book.events(POSITION, trial=2))

    def test_no_open_or_reservation_with_missing_wrong_or_early_amendment(self):
        self.deny(self.revised())
        self.first()
        self.deny(self.original)
        self.deny(self.revised(original_sha256=SECOND))
        self.deny(self.revised(position=v.ORDER[1]))
        for fields in (dict(authorization_sha256=''), dict(plan_sha256='c'*64), dict(original_sha256=None)):
            with self.assertRaises(ValueError):
                self.revised(**fields)
        with self.assertRaises(ValueError):
            journal.Journal(self.folder, dict(self.plan, amendments=[self.revision, self.revision]))

    def test_a_valid_failure_cannot_be_replaced(self):
        self.first(invalid=False)
        self.deny(self.revised())

    def test_further_authorization_is_bound_to_both_invalid_attempts(self):
        self.first()
        book = self.revised()
        book.reserve(POSITION, 'second', 3, 2, trial=2)
        book.reconcile('second', **USAGE)
        amendment = dict(self.revision, trial=3, previous_sha256=SECOND, authorization_sha256='e'*64)
        def revised(**changes):
            return journal.Journal(self.folder, dict(self.plan, amendments=[self.revision, dict(amendment, **changes)]))
        with self.assertRaises(ValueError):
            revised().record_native(None, 1, OPEN, trial=3)
        book.finish(POSITION, SECOND, trial=2, invalid=True)
        for changes in (dict(previous_sha256='c'*64), dict(trial=4), dict(authorization_sha256='b'*64),
                        dict(position=v.ORDER[1]), dict(original_sha256='c'*64)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                revised(**changes).reserve(POSITION, 'third', 3, 2, trial=3)
        allowed = revised()
        stream = allowed.record_native(None, 1, OPEN, trial=3)
        allowed.reserve(POSITION, 'third', 3, 2, trial=3)
        allowed.reconcile('third', **USAGE)
        allowed.record_native(stream, 2, model('third'), trial=3)
        with self.assertRaises(ValueError):
            book.finish(POSITION, 'f'*64, trial=3)
        allowed.finish(POSITION, 'f'*64, trial=3)
        self.assertEqual([row[3] for row in allowed.closed_history()], [True, True, False])
        self.assertEqual(allowed.status()['charged'], 18)
        self.assertEqual(len(allowed.native_intents(POSITION, trial=3)), 2)
        with self.assertRaises(ValueError):
            allowed.reserve(POSITION, 'fourth', 3, 2, trial=4)

    def test_one_amendment_still_limits_attempts_to_two(self):
        self.first()
        book = self.revised()
        with self.assertRaises(ValueError):
            book.record_native(None, 1, OPEN)
        for value in (True, False, 0, 2.0, 3):
            with self.subTest(trial=value), self.assertRaises(ValueError):
                book.record_native(None, 1, OPEN, trial=value)
            with self.subTest(trial=value), self.assertRaises(ValueError):
                book.reserve(POSITION, 'bad', 3, 2, trial=value)

    def test_old_stream_and_model_cannot_release_into_replacement(self):
        old = self.first()
        before = self.original.native_intents(POSITION)
        book = self.revised()
        new = book.record_native(None, 1, OPEN, trial=2)
        self.assertGreater(new, old)
        book.reserve(POSITION, 'new', 3, 2, trial=2)
        with self.assertRaises(ValueError):
            book.record_native(new, 2, model('new'), trial=2)
        book.reconcile('new', **USAGE)
        for stream, seq, intent, trial in [(old, 3, model('new', 3), 2), (old, 3, model('old', 3), 1),
                                            (new, 2, model('new'), 1), (new, 2, model('old'), 2)]:
            with self.subTest(stream=stream, trial=trial), self.assertRaises(ValueError):
                book.record_native(stream, seq, intent, trial=trial)
        book.record_native(new, 2, model('new'), trial=2)
        with self.assertRaises(ValueError):
            book.record_native(new, 3, model('new', 2), trial=2)
        vote = dict(OPEN, seq=3, request=2, model=1, action=1, name_sha256=v.sha(b'read_file'))
        book.record_native(new, 3, vote, trial=2)
        with self.assertRaises(ValueError):
            book.record_native(new, 4, dict(vote, seq=4), trial=2)
        restored = self.revised()
        self.assertEqual(restored.native_intents(POSITION), before)
        replacement = restored.native_intents(POSITION, trial=2)
        self.assertEqual([r['intent'] for r in replacement], [OPEN, model('new'), vote])
        self.assertEqual({r['stream'] for r in replacement}, {new})
        with restored.transaction() as db:
            self.assertEqual([r[1] for r in db.execute('PRAGMA table_info(native_intents)')],
                             ['position', 'stream', 'sequence', 'at_ms', 'intent'])
            self.assertEqual(db.execute('SELECT intent FROM native_intents WHERE stream=? AND sequence=1',
                                        (old,)).fetchone()[0], v.canonical(OPEN))

    def test_superseded_or_refused_open_is_not_a_permission(self):
        self.first()
        book = self.revised()
        stale = book.record_native(None, 1, OPEN, trial=2)
        refused = book.record_native(None, 1, dict(OPEN, allowed=False), trial=2)
        book.reserve(POSITION, 'new', 3, 2, trial=2)
        book.reconcile('new', **USAGE)
        for stream in (stale, refused):
            with self.assertRaises(ValueError):
                book.record_native(stream, 2, model('new'), trial=2)

    def test_reopen_without_amendment_cannot_continue_or_close(self):
        self.first()
        book = self.revised()
        stream = book.record_native(None, 1, OPEN, trial=2)
        book.reserve(POSITION, 'new', 3, 2, trial=2)
        book.reconcile('new', **USAGE)
        for stale in (self.original, self.revised(original_sha256=SECOND)):
            with self.assertRaises(ValueError):
                stale.reserve(POSITION, 'again', 3, 2, trial=2)
            with self.assertRaises(ValueError):
                stale.record_native(stream, 2, model('new'), trial=2)
            with self.assertRaises(ValueError):
                stale.finish(POSITION, SECOND, trial=2)
        book.record_native(stream, 2, model('new'), trial=2)
        book.finish(POSITION, SECOND, trial=2)
        self.assertEqual(self.revised().status()['charged'], 12)
        self.assertEqual([r[:4] for r in self.revised().closed_history()],
                         [(POSITION, 1, FIRST, True), (POSITION, 2, SECOND, False)])
        with self.assertRaises(ValueError):
            book.record_native(stream, 3, model('new', 2), trial=2)
        with self.assertRaises(ValueError):
            book.reserve(POSITION, 'again', 3, 2, trial=2)


if __name__ == '__main__':
    unittest.main()
