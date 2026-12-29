"""A changed D grader must supersede old controls without losing their evidence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_verify_goal as spec
import verify_goal as v
from goal import meter


class Calibration(unittest.TestCase):
    def setUp(self):
        self.study = s = spec.VerifierTests()
        self.addCleanup(s.doCleanups)
        s.setUp()
        s.populate()
        s.rows.clear()
        self.m = s.manifest
        self.m['policy']['accelerator'] = 'kvm'
        self.pins = {}
        for name in ('grade_D1', 'grade_D2', 'grade_D3'):
            row = self.add(name, 1, passed=name != 'grade_D3')
            jobs = {a: dict(job_sha256=spec.digest(name+a), initrd_sha256=spec.digest('boot'+name+a))
                    for a in ('nop', 'oracle')}
            self.pins[name] = dict(artifact=row['artifact'], sha256=row['sha256'], jobs=jobs)
        self.m['diagnostic_calibration'] = dict(revision='f'*40, tasks=self.pins)
        self.m['plan_sha256'] = v.plan_digest(self.m)

    def add(self, name, number=2, passed=True):
        proof = spec.control(name, self.m, 'linux', 'A')
        if not passed:
            proof['rows'][0]['rewards']['p2p_passed'] -= 1
        for run in proof['rows']:
            run['log_sha256'] = spec.digest(name+run['agent']+str(number))
            if number > 1:
                run.update(accelerator='kvm', **self.pins[name]['jobs'][run['agent']])
        return self.study.record('control', 'R34', 'A', 'linux', name,
                                 dict(checks={name: passed}, details={name: proof}), trial=number)

    def verify(self):
        self.study.flush()
        return v.verify(self.study.root)

    def test_cold_recalibration_preserves_only_historical_credit(self):
        result = self.verify()
        self.assertEqual([r['artifact_sha256'] for r in result['summary']['superseded_graders']],
                         [row['sha256'] for row in self.study.rows[:2]])
        self.assertEqual(result['summary']['rejected_graders'][0]['counts'][0]['p2p_passed'], 167)
        for name in self.pins:
            self.assertIn('R34/A/linux/'+name, result['missing'])
            self.add(name)
            result = self.verify()
            self.assertNotIn('R34/A/linux/'+name, result['missing'])
        self.assertEqual(result['summary']['started'], 0)
        self.add('grade_D1', 3)
        with self.assertRaises(ValueError):
            self.verify()

    def test_first_trial_requires_all_three_recalibrations(self):
        s = self.study
        trial = s.trials['R34/D1/A']
        data = s.read(trial)
        data['plan_sha256'] = self.m['plan_sha256']
        s.replace(trial, data)
        self.add('grade_D1')
        self.add('grade_D3')
        s.rows.append(trial)
        with self.assertRaisesRegex(ValueError, 'missing prior grader'):
            self.verify()
        s.rows.pop()
        self.add('grade_D2')
        s.rows.append(trial)
        self.assertEqual(self.verify()['summary']['started'], 1)

    def test_reference_patch_must_match_the_original(self):
        name = 'grade_D2'
        row = self.add(name)
        data = self.study.read(row)
        data['details'][name]['rows'][1]['patch_sha256'] = spec.digest('unrelated')
        self.study.replace(row, data)
        with self.assertRaises(ValueError):
            self.verify()

    def test_pending_policy_does_not_permit_mixed_new_platforms(self):
        self.m.update(policy=None, plan_sha256=None)
        self.add('grade_D1')
        row = self.add('grade_D2')
        self.verify()
        data = self.study.read(row)
        for run in data['details']['grade_D2']['rows']:
            run['accelerator'] = 'tcg'
        self.study.replace(row, data)
        with self.assertRaises(ValueError):
            self.verify()

    def test_registered_calibration_requires_explicit_platform(self):
        del self.m['policy']['accelerator']
        self.m['plan_sha256'] = v.plan_digest(self.m)
        with self.assertRaises(ValueError):
            v.registration(self.m, [])

    def test_prepared_round_cannot_drop_approval_and_calibration(self):
        self.m.update(policy=None, plan_sha256=None, holdout_commitments={'seed': self.m['seed']})
        del self.m['diagnostic_calibration']
        with self.assertRaises(ValueError):
            self.verify()

    def approve(self):
        raw = meter.APPROVAL.read_bytes()
        terms = v.parse(raw)
        (self.study.root / 'approval.json').write_bytes(raw)
        self.m['approval'] = dict(artifact='approval.json', sha256=v.sha(raw))
        policy = self.m['policy']
        policy.update({k: terms[k] for k in ('model', 'effort', 'rates', 'reserve_rates',
                                             'max_requests', 'max_ms', 'trial_units', 'total_units')})
        policy.update(service='DeepSeek', authorization_sha256=v.sha(raw),
                      window=dict(start_ms=1000, end_ms=5000))
        self.m['plan_sha256'] = v.plan_digest(self.m)
        return terms

    def test_approval_must_match_the_record_and_the_policy(self):
        self.approve()
        self.verify()
        self.m['policy']['authorization_sha256'] = spec.digest('other')
        self.m['plan_sha256'] = v.plan_digest(self.m)
        with self.assertRaises(ValueError):
            self.verify()
        self.approve()
        approval = self.study.root / 'approval.json'
        approval.write_text('{}')
        with self.assertRaises(ValueError):
            self.verify()
        self.m['approval']['sha256'] = spec.digest('{}')
        self.m['policy']['authorization_sha256'] = spec.digest('{}')
        self.m['plan_sha256'] = v.plan_digest(self.m)
        with self.assertRaises(ValueError):
            self.verify()

    def test_rehashed_plan_cannot_exceed_approval(self):
        terms = self.approve()
        original = self.m['policy']
        for change in [dict(total_units=3100000000), dict(trial_units=1000000001),
                       dict(max_requests=71), dict(max_ms=10800001), dict(service='other'),
                       dict(model='other'), dict(effort='low'), dict(rates=dict(terms['rates'], hit=1)),
                       dict(reserve_rates=dict(terms['reserve_rates'], hit=5))]:
            self.m['policy'] = dict(original, **change)
            self.m['plan_sha256'] = v.plan_digest(self.m)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'outside approved scope'):
                self.verify()
        self.m['policy'] = dict(original, max_requests=1, total_units=terms['hold_units'])
        self.m['plan_sha256'] = v.plan_digest(self.m)
        self.verify()

    def test_approved_holds_cover_paid_controls_and_trials(self):
        terms = self.approve()
        for name in self.pins:
            self.add(name)
        s = self.study
        row = s.trials['R34/D1/A']
        trial = s.read(row)
        trial['plan_sha256'] = self.m['plan_sha256']
        event = trial['events'][0]
        event.update(model=terms['model'], charged=602, reserved_ms=1002, settled_ms=1003,
                     max_input=terms['max_input'], max_output=terms['max_output'], reserved=terms['hold_units'])
        feedback = spec.control('feedback', self.m, 'linux', 'A')
        controls = [dict(event, id='control', reserved_ms=1000, settled_ms=1001)]
        paid = s.record('control', 'R34', 'A', 'linux', 'feedback',
                        dict(checks=dict(feedback=True), details=dict(feedback=feedback),
                             events=controls, ledger_sha256=v.meter_digest(controls)))
        s.rows.append(row)
        trial['ledger_sha256'] = v.meter_digest(trial['events'])
        s.replace(row, trial)
        self.assertEqual(self.verify()['summary']['total_units'], 1204)
        for target in (paid, row):
            data = s.read(target)
            # A smaller hold and different token bounds at the same price both balance arithmetically.
            for change in [dict(max_input=3, max_output=1, reserved=1400),
                           dict(max_input=terms['max_input']-4, max_output=terms['max_output']+1)]:
                events = [dict(data['events'][0], **change)]
                s.replace(target, dict(data, events=events, ledger_sha256=v.meter_digest(events)))
                with self.subTest(kind=target['kind'], change=change), self.assertRaisesRegex(
                        ValueError, 'approved reservation'):
                    self.verify()
            s.replace(target, data)

    def test_missing_or_reordered_original(self):
        self.add('grade_D1')
        first = self.study.rows.pop(0)
        with self.assertRaises(ValueError):
            self.verify()
        self.study.rows.append(first)
        with self.assertRaises(ValueError):
            self.verify()

    def test_no_silent_archive_replacement(self):
        row = self.study.rows[0]
        self.study.replace(row, dict(self.study.read(row), rewritten=True))
        with self.assertRaises(ValueError):
            self.verify()

    def test_calibration_is_part_of_frozen_plan(self):
        self.m['policy']['accelerator'] = 'tcg'
        self.m['plan_sha256'] = v.plan_digest(self.m)
        self.pins['grade_D1']['jobs']['nop']['job_sha256'] = spec.digest('different')
        with self.assertRaises(ValueError):
            self.verify()

    def test_reject_stale_jobs_and_receipts_even_with_correct_scores(self):
        name = 'grade_D3'
        old = self.study.read(self.study.rows[2])['details'][name]['rows'][0]
        row = self.add(name)
        original = self.study.read(row)
        for key in ('job_sha256', 'log_sha256', 'initrd_sha256'):
            with self.subTest(key=key):
                data = self.study.read(row)
                data['details'][name]['rows'][0][key] = old[key]
                self.study.replace(row, data)
                with self.assertRaises(ValueError):
                    self.verify()
                self.study.replace(row, original)
        self.verify()

    def test_failed_new_control_never_counts_or_allows_log_replay(self):
        name = 'grade_D1'
        failed = self.add(name, 2, False)
        self.assertIn('R34/A/linux/'+name, self.verify()['missing'])
        row = self.add(name, 3)
        self.assertNotIn('R34/A/linux/'+name, self.verify()['missing'])
        data = self.study.read(row)
        data['details'][name]['rows'][0]['log_sha256'] = (
            self.study.read(failed)['details'][name]['rows'][0]['log_sha256'])
        self.study.replace(row, data)
        with self.assertRaises(ValueError):
            self.verify()

    def test_new_controls_must_bind_environment_and_base_tree(self):
        name = 'grade_D2'
        row = self.add(name)
        original = self.study.read(row)
        for field in ('accelerator', 'head', 'tree'):
            with self.subTest(field=field):
                data = self.study.read(row)
                item = data['details'][name]
                value = 'tcg' if field == 'accelerator' else 'a'*40
                if field != 'accelerator':
                    item['identity'][field] = value
                for run in item['rows']:
                    run[field] = value
                self.study.replace(row, data)
                with self.assertRaises(ValueError):
                    self.verify()
                self.study.replace(row, original)
        self.verify()


if __name__ == '__main__':
    unittest.main()
