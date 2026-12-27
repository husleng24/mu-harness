"""Public Chat inputs only. The chooser has no access to files or earlier requests."""
import json
from pathlib import Path
from unittest.mock import patch
import unittest

import history_cost as h


class HistoryCost(unittest.TestCase):
    def test_short_pair_and_capacity_counterexample_are_both_required(self):
        path = Path(__file__).resolve().parents[2]/'docs/acceptance/r34-r41/evidence/history-b.json'
        proof = json.loads(path.read_bytes())
        h.review(proof)
        for name, change in [('two', dict(requests=3)), ('three', dict(keep=2)),
                             ('wide_three', dict(stop='answered')), ('extra', dict(answer='unrelated'))]:
            with self.subTest(name=name), patch.dict(proof['rows'][name], change), self.assertRaises(ValueError):
                h.review(proof)
        with patch.dict(proof, synthetic=False), self.assertRaises(ValueError):
            h.review(proof)

    def test_reference_only_vs_inline_word(self):
        state = dict(key='read_file first @0+16384', record=3, last='bytes=16384 more=no see record')
        view = dict(states=[state], source_revision=10)
        end = dict(status='ok', output=json.dumps(dict(path='end', content='VINE\n')))

        def decide():
            projection = dict(records=[], derived_summary=json.dumps(view))
            return h.choose(dict(messages=[dict(role='user', content=json.dumps({'task': 'read'})),
                                           dict(role='user', content=json.dumps(projection)),
                                           dict(role='tool', content=json.dumps(end))]), 1)

        action, result = decide()
        self.assertEqual(action, 'read_evidence')
        self.assertEqual(result, h.propose('read_evidence', dict(source_revision=10, record=3)))
        state.update(last='bytes=9 more=no text=line\nSAND')
        self.assertEqual(decide(), ('answer', 'SAND/VINE'))
        end['status'] = 'error'
        with self.assertRaises(ValueError):
            decide()


if __name__ == '__main__':
    unittest.main()
