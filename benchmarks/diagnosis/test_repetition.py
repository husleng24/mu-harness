"""Exact proposal repetition with synthetic display checkpoints."""
import unittest
import repetition as r


class Repetition(unittest.TestCase):
    def setUp(self):
        self.turns = []
        self.views = []
        for n, status in enumerate(('ok', 'ok', 'denied', 'denied')):
            request = 2*n+1
            self.turns.append(dict(request=request, event_id='e'+str(n), calls=[dict(
                proposal_sha256='1'*64, status=status, observation=request+1,
                visible_output_sha256='2'*64 if n < 2 else '3'*64)]))
            self.views.append(dict(grant=dict(id='e'+str(n)), visible=[]))
        self.views[1]['visible'] = [dict(request=2, status='ok', output_sha256='2'*64)]
        self.views[3]['visible'] = [dict(request=6, status='denied', output_sha256='3'*64)]

    def test_previous_result_is_not_necessarily_shown_again(self):
        result = r.repeated(self.turns, self.views)
        self.assertEqual([x['previous'] for x in result], [2, 4, 6])
        self.assertEqual([x['visible'] for x in result], [True, False, True])
        self.assertEqual([x['same_output'] for x in result], [True, False, True])
        self.assertEqual([x['decision'] for x in result], [3, 5, 7])

    def test_only_the_candidate_displays_the_eligible_third_group(self):
        for turn in self.turns:
            turn['calls'][0].update(output_bytes=8193)
        self.turns[1]['calls'][0]['proposal_sha256'] = 'a'*64
        self.turns[2]['calls'][0]['proposal_sha256'] = 'b'*64
        old = self.views[1]['visible'][0]
        mid = dict(old, request=4)
        self.views[2]['visible'] = [old, mid]
        self.views[3]['visible'].insert(0, mid)

        def measure(version):
            repeats = r.repeated(self.turns, self.views)
            return r.windows(self.turns, self.views, repeats, version)

        self.assertEqual(measure('B'), dict(eligible=1, displayed=0, extra_outputs=0,
                                           third_group_repeats=1, eligible_repeats=1, displayed_repeats=0))
        with self.assertRaises(ValueError):
            measure('C')
        self.views[3]['visible'].insert(0, old)
        self.assertEqual(measure('C'), dict(eligible=1, displayed=1, extra_outputs=1,
                                           third_group_repeats=1, eligible_repeats=1, displayed_repeats=1))
        with self.assertRaises(ValueError):
            measure('B')
        for size in (8192, 65536):
            self.turns[0]['calls'][0]['output_bytes'] = size
            with self.assertRaises(ValueError):
                measure('C')
        self.views[3]['visible'].pop(0)
        self.assertEqual(measure('C')['eligible_repeats'], 0)
        self.views[2]['visible'].reverse()
        with self.assertRaises(ValueError):
            measure('C')

    def test_same_batch_and_unknown_output(self):
        call = self.turns[0]['calls'][0]
        self.turns[0]['calls'].append(dict(proposal_sha256='1'*64, status='unknown', observation=None))
        row, = r.repeated(self.turns[:1], self.views[:1])
        self.assertIsNone(row['visible'])
        self.assertIsNone(row['same_output'])
        del call['visible_output_sha256']
        self.assertIsNone(r.repeated(self.turns[:1], self.views[:1])[0]['same_output'])

    def test_unrelated_or_modified_display_cannot_be_credited(self):
        with self.assertRaises(ValueError):
            r.repeated(iter(self.turns), self.views)
        with self.assertRaises(ValueError):
            r.repeated([self.turns[0]]*2, [self.views[0]]*2)
        for change in [dict(request=8), dict(output_sha256='4'*64), dict(status='denied')]:
            item, = self.views[1]['visible']
            with self.assertRaises(ValueError):
                r.repeated(self.turns[:2], [self.views[0], dict(self.views[1], visible=[dict(item, **change)])])
        with self.assertRaises(ValueError):
            r.repeated(self.turns[:2], self.views[:1])
        with self.assertRaises(ValueError):
            r.repeated(self.turns, list(reversed(self.views)))


if __name__ == '__main__':
    unittest.main()
