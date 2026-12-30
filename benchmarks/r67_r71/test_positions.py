"""Exercise the public tables only on synthetic fixtures in temporary directories."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from verify_goal import object_digest, parse
from . import cases, positions, verify_plan
from .test_verify import Fixture


def rows(table):
    return [[cell.strip() for cell in line.split('|')[1:-1]] for line in table.splitlines()
            if line.startswith(('| D', '| V', '| T'))]


class Positions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.f = Fixture(self.root)

    def invoke(self, expected):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(positions.main([str(self.root)]), expected)
        if expected == 2:
            self.assertEqual(out.getvalue(), '')
            self.assertIn('INVALID', err.getvalue())
            self.assertNotIn('hidden', err.getvalue())
        else:
            self.assertEqual(err.getvalue(), '')
        return out.getvalue()

    def test_unregistered_plan_has_all_slots_and_no_fabricated_counts(self):
        self.f.m = verify_plan.template()
        self.f.save()
        table = self.invoke(1)
        self.assertIn('WAITING', table)
        self.assertIn('0/60', table)
        data = rows(table)
        self.assertEqual([row[0] for row in data], cases.order())
        for row in data:
            self.assertEqual(row[3:], ['缺测'] * 11)

    def test_public_order_including_native_attempts_and_exact_costs(self):
        self.f.finish()
        table = self.invoke(0)
        self.assertIn('60/60', table)
        data = rows(table)
        self.assertEqual([row[0] for row in data], cases.order())
        self.assertTrue(all(len(row) == 14 for row in data))
        self.assertEqual(data[0][1:13], ['L1', '首试', '4', '4', '否', '否', '未交付', '否',
                                        '3', '50', '0.00000036', '0'])
        self.assertEqual(data[37][:13], ['T01/Pi', 'L1', '首试', '4', '4', '是', '是', '是', '是',
                                         '4', '50', '0.00000048', '0'])
        self.assertEqual(data[38][0], 'T01/Codex')
        self.assertEqual(data[-1][1], 'L4')
        for hidden in ('protocol-', 'cal-D01', self.f.m['plan_sha256'], self.f.cases['T01']['prompt']):
            self.assertNotIn(hidden, table)

    def test_unresolved_and_completed_replacement_keep_the_original_charge(self):
        f = self.f
        f.advance('D01/B')
        f.trial('D01/B', invalid=True)
        f.save()
        first, *other = rows(self.invoke(1))
        self.assertEqual(first[2:], ['首试（无效）'] + ['缺测']*6
                         + ['3', '50', '0.00000036', '缺测', '外部故障'])
        self.assertEqual(len(other), 59)
        f.m['replacements'].append(dict(position='D01/B', trial=2, plan_sha256=f.m['plan_sha256'],
            prior_sha256=f.pins[-1]['sha256'], grant_sha256=object_digest('grant'), at_ms=f.now,
            preflight_sha256=object_digest('tested'), repair_sha256=object_digest('fixed')))
        f.save()
        self.assertEqual(rows(self.invoke(1))[1], ['D01/B', 'L1', '替代']+['缺测']*11)
        f.trial('D01/B', 2)
        f.save()
        table = self.invoke(1)
        self.assertIn('1/60', table)
        original, replacement, *rest = rows(table)
        self.assertEqual(original, first)
        self.assertEqual(replacement[:3], ['D01/B', 'L1', '替代'])
        self.assertEqual(replacement[8:13], ['否', '3', '50', '0.00000036', '0'])
        self.assertEqual(len(rest), 59)

    def test_unknown_first_improvement_does_not_become_never(self):
        f = self.f
        f.advance('cal-D02')
        name = 'D01-B-1-trace.json'
        trace = parse((f.evidence/name).read_bytes())
        review = trace['review']
        review['facts'] = [fact for fact in review['facts'] if fact['kind'] != 'effective']
        review['contributions']['rows'][0].update(error='syntax', effective=None,
                                                target_passed=None, preserved_passed=None)
        f.change('D01-B-1', lambda row: row.update(trace_sha256=f.write(name, trace), first_effective=None))
        self.assertEqual(rows(self.invoke(1))[0][3:5], ['4', '未知'])

    def test_free_text_is_not_a_public_stop_code(self):
        self.f.advance('cal-D02')
        row, = positions.verify._audit(self.root).report()['summary']['attempts']
        changed = dict(row, terminal='hidden | name', stop='hidden\nname', first_effective=None)
        result = positions._attempt(changed, self.f.m['policy'])
        self.assertNotIn('hidden', str(result))
        self.assertEqual(result[1], '已有效，首次未知')
        changed.update(changed=False, first_change=None, effective=False)
        self.assertEqual(positions._attempt(changed, self.f.m['policy'])[:3],
                         ['未发生', '不适用', '不适用'])

    def test_invalid_records_and_summary_drift_never_release_partial_tables(self):
        self.f.advance('cal-D02')
        summary = self.root/'summary.json'
        summary.write_text('{"hidden":true}')
        self.invoke(2)
        summary.unlink()
        self.f.change('D01-B-1', lambda row: row.update(source='synthetic'))
        self.invoke(2)
        self.f.change('D01-B-1', lambda row: row.update(source='live', pending=['hidden']))
        self.invoke(2)


if __name__ == '__main__':
    unittest.main()
