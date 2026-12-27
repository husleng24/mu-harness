"""Replay only sanitized offline controls. No client or model dispatch."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import candidate


class Candidate(unittest.TestCase):
    def setUp(self):
        evidence = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41/evidence'
        self.b, self.c = [json.loads((evidence/f'history-{key}.json').read_bytes()) for key in 'bc']

    def test_each_outcome_needs_its_own_observation(self):
        self.assertEqual(candidate.compare(self.b, self.c), dict(counterexample=True, positive=True, reverse=True))
        for name, flag in [('default', 'counterexample'), ('small', 'positive'), ('wide', 'positive'),
                           ('changed', 'reverse')]:
            with self.subTest(row=name):
                c = deepcopy(self.c)
                c['rows'][name]['answer'] = 'wrong'
                self.assertFalse(candidate.compare(self.b, c)[flag])

    def test_changed_options_or_incomplete_transition_cannot_pass(self):
        for change in [lambda c: c['rows']['fixed'].update(keep=3),
                       lambda c: c['edges'][-1]['windows'][-1].update(source_revision=52),
                       lambda c: c['edges'][0]['groups'].__setitem__(0, 8191),
                       lambda c: c['rows']['default']['inputs'].__setitem__(0, 'c'*64)]:
            c = deepcopy(self.c)
            change(c)
            with self.assertRaises(ValueError):
                candidate.compare(self.b, c)


if __name__ == '__main__':
    unittest.main()
