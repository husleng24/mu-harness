"""Disjoint timing checks on synthetic authorization and model receipts."""
import unittest
import timing


class Timing(unittest.TestCase):
    def setUp(self):
        self.events = [dict(id='first', reserved_ms=10, settled_ms=30),
                       dict(id='second', reserved_ms=59, settled_ms=60)]
        self.votes = {'0': dict(mode='open', confirmed_ms=8),
                      '2': dict(mode='approve', confirmed_ms=40),
                      '3': dict(mode='deny', confirmed_ms=58)}
        self.rows = [dict(at_ms=5, intent=dict(kind='authorization', request=0)),
                     dict(at_ms=31, intent=dict(kind='model', id='first')),
                     dict(at_ms=33, intent=dict(kind='authorization', request=2)),
                     dict(at_ms=41, intent=dict(kind='authorization', request=3)),
                     dict(at_ms=61, intent=dict(kind='model', id='second'))]

    def test_open_before_trial_and_gaps(self):
        report = timing.split(self.events, self.rows, self.votes, 64)
        self.assertEqual(report['total_ms'], 54)
        self.assertEqual(report['other_ms'], 9)
        self.assertEqual(report['spans']['model'], dict(count=2, total_ms=21))
        self.assertEqual(report['spans']['approve'], dict(count=1, total_ms=7))
        self.assertEqual(report['spans']['deny'], dict(count=1, total_ms=17))

    def test_missing_or_overlapping_intervals(self):
        for data in [self.rows[:-1], self.rows[1:], self.rows[0:3]+self.rows[4:]]:
            with self.assertRaises(ValueError):
                timing.split(self.events, data, self.votes, 64)
        for end in (39, 60, 65):
            self.votes['3']['confirmed_ms'] = end
            with self.assertRaises(ValueError):
                timing.split(self.events, self.rows, self.votes, 64)


if __name__ == '__main__':
    unittest.main()
