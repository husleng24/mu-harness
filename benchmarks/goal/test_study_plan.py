"""Study registration with synthetic slots, no account, clock, guest or database."""
import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import meter, seal, study_plan as study
from goal.test_goal import sample
from goal.journal import v

FRI = date(2027, 1, 1)
SAT, SUN, MON, TUE = (FRI+timedelta(days=i) for i in range(1, 5))


def ms(day, hour):
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=timezone(timedelta(hours=8))).timestamp())*1000


class Candidate(unittest.TestCase):
    def setUp(self):
        self.current, catalog = sample()
        self.draft, _ = seal.prepare(self.current, catalog)
        self.current['sealed_preparation'] = dict(sha256=v.sha(b'fixture'),
                                                   tasks_sha256=v.object_digest(self.draft['tasks']))
        for key in v.TASKS[:3]:
            self.current['tasks'][key] = {k: x for k, x in self.draft['tasks'][key].items() if k != 'assignment_sha256'}
        self.raw = meter.APPROVAL.read_bytes()
        self.scope = dict(read='review', delivery='separate')
        self.assets = dict(guest=v.sha(b'guest'), build=v.sha(b'build'))
        self.days = [FRI, SAT, SUN, MON]

    def build(self, **changes):
        args = dict(scope=self.scope, assets=self.assets, service_days=self.days)
        args.update(changes)
        return study.candidate(self.current, self.draft, self.raw, **args)

    def test_candidate_preserves_registration_and_does_not_change_inputs(self):
        self.draft.pop('diagnostic_calibration')
        self.draft.pop('approval')
        before = copy.deepcopy((self.current, self.draft))
        plan = self.build()
        self.assertEqual(before, (self.current, self.draft))
        self.assertEqual(plan, dict(self.current, tasks=self.draft['tasks'], policy=plan['policy'],
                                    plan_sha256=v.plan_digest(plan)))
        self.assertNotIn('secret-', v.canonical(plan))
        self.assertNotIn('separate', v.canonical(plan))
        policy = plan['policy']
        approval = v.approved_terms(policy, self.raw)
        self.assertEqual(policy['max_tokens'], approval['max_output'])
        for key in ('max_requests', 'max_ms', 'total_units', 'trial_units', 'rates', 'reserve_rates'):
            self.assertEqual(policy[key], approval[key])
        self.assertEqual((policy['accelerator'], policy['memory_bytes'], policy['cpu'], policy['network']),
                         ('kvm', 8192*2**20, 2, 'no-network'))
        self.assertEqual(v.reservation(policy, approval['max_input'], policy['max_tokens']), 524288000)
        self.assertEqual(policy['scope_sha256'], v.object_digest(self.scope))
        v.registration(plan, [])

    def test_each_task_and_asset_has_a_stable_toolchain_binding(self):
        plan = self.build()
        reversed_assets = dict(reversed(self.assets.items()))
        self.assertEqual(plan, self.build(assets=reversed_assets))
        for key in v.TASKS:
            for field in ('image_sha256', 'input_sha256'):
                changed = copy.deepcopy(plan['tasks'])
                changed[key][field] = v.sha(b'different')
                self.assertNotEqual(study.toolchain_sha256(changed, self.assets),
                                    plan['policy']['toolchain_sha256'])
        for changes in (dict(assets=dict(self.assets, guest=v.sha(b'other'))),
                        dict(scope=dict(self.scope, read='different')), dict(service_days=[SUN])):
            self.assertNotEqual(self.build(**changes)['plan_sha256'], plan['plan_sha256'])

    def test_refuse_drift_and_empty_inputs(self):
        for changes in (dict(assets={}), dict(assets={'image': 'bad'}), dict(scope={}), dict(service_days=[]),
                        dict(service_days=[MON, FRI]), dict(service_days=[SAT, SAT]),
                        dict(service_days=[datetime(2027, 1, 1)])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.build(**changes)
        with self.assertRaises(ValueError):
            study.candidate(self.current, self.draft, self.raw+b' ', scope=self.scope,
                            assets=self.assets, service_days=self.days)
        plan = self.build()
        with self.assertRaises(ValueError):
            study.candidate(plan, self.draft, self.raw, scope=self.scope, assets=self.assets, service_days=self.days)
        self.draft['tasks']['T1']['input_sha256'] = v.sha(b'different')
        with self.assertRaises(ValueError):
            self.build()

    def test_weekend_and_midnight_are_contiguous_but_missing_days_are_closed(self):
        windows = study.off_peak(self.days)
        self.assertEqual([(item['start_ms'], item['end_ms']) for item in windows],
                         [(ms(FRI, 0), ms(FRI, 9)), (ms(FRI, 12), ms(FRI, 14)),
                          (ms(FRI, 18), ms(MON, 9)), (ms(MON, 12), ms(MON, 14)), (ms(MON, 18), ms(TUE, 0))])
        self.assertEqual(study.off_peak([SAT, MON])[0]['end_ms'], ms(SUN, 0))
        self.assertEqual(study.off_peak([SAT])[0]['start_ms'], ms(FRI, 0)+86400000)

    def test_fresh_model_and_prices_prior_to_each_dispatch(self):
        policy = self.build()['policy']
        current = dict(model=policy['model'], rates=policy['rates'], reserve_rates=policy['reserve_rates'])

        def deadline(start, now, **different):
            return study.service_deadline(policy, start, now, **dict(current, **different))

        for start, end in [(ms(FRI, 8), ms(FRI, 9)), (ms(FRI, 12), ms(FRI, 14)),
                           (ms(SAT, 23), ms(SUN, 2)), (ms(MON, 23), ms(TUE, 0))]:
            self.assertEqual(deadline(start, end-1), end)
            with self.assertRaises(ValueError):
                deadline(start, end)
        for start, now in [(ms(FRI, 9), ms(FRI, 9)), (ms(MON, 14), ms(MON, 14)),
                           (ms(MON, 8), ms(MON, 12)), (ms(SUN, 1), ms(SUN, 1)-1)]:
            with self.assertRaises(ValueError):
                deadline(start, now)
        for changed in [dict(model='deepseek-flash'), dict(rates=dict(current['rates'], miss=0)),
                        dict(reserve_rates=dict(current['reserve_rates'], output=999))]:
            with self.assertRaises(ValueError):
                deadline(ms(SUN, 3), ms(SUN, 4), **changed)


if __name__ == '__main__':
    unittest.main()
