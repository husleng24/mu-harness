"""Public Chat inputs only. The chooser has no access to files or earlier requests."""
import json
import unittest

import history_cost as h


class HistoryCost(unittest.TestCase):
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
