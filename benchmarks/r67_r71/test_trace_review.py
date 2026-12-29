"""Offline join of synthetic private receipts. No external actions or requests."""
from base64 import b64encode
from copy import deepcopy
import unittest

from r68 import test_trace as fixture
from r68.trace import analyze, v
from . import cases, trace_review as api


def data(steps, *, export=True, completed=True):
    raw = fixture.sample()
    raw.update(review={}, turns=[], completed=completed)
    source = current = raw['initial_sha256']
    launch = dict(case_sha256=raw['task_sha256'], input_sha256=source, prompt_sha256=raw['prompt_sha256'],
                  deps_sha256='a'*64)
    pins = dict(input_sha256=source, deps_sha256=launch['deps_sha256'], verifier_sha256='d'*64,
                target_total=1, preserved_total=1)
    changes, scores, observations, decisions = [], [], [], {}
    old = 0
    for i, step in enumerate(steps):
        req = 2*i+2
        args = '{"private":"source"}'
        output = 'private output'
        if step in ('test', 'unrelated', 'failure'):
            fail = step == 'failure'
            tool = 'bash'
            fixture.add(raw, 'command', current, current, status='error' if fail else 'ok',
                        operation='checked' if fail else 'effect')
            output = v.canonical(dict(checked=True, started=True, signal=0, launch_errno=0,
                                      output_incomplete=False, cancelled=False, timed_out=False,
                                      exit_code=int(fail), error='process_exit' if fail else 'none',
                                      stdout=output))
        elif step == 'relevant':
            tool = 'read_file'
            fixture.add(raw, 'read', current, current)
        else:
            tool = 'apply_edits'
            dest = source if step == 'revert' else v.sha(str(i).encode())
            fixture.add(raw, 'edit', current, current if step == 'same' else dest)
            if step != 'same':
                changes.append(dict(request=req, before_sha256=current, after_sha256=dest,
                                    files={'private.py': [0o644, 'VkFMVUU=']}))
                current = dest
                error = 'syntax' if step == 'syntax' else None
                target = None if error else int(step == 'fixed')
                effective = None if error or old is None else target > old
                scores.append(dict(request=req, after_sha256=current, target_passed=target,
                                   preserved_passed=None if error else 1, error=error,
                                   effective=effective, proof_sha256=v.sha(f'proof {req}'.encode())))
                old = target
        digest = v.sha(output.encode())
        call = raw['turns'][-1]['calls'][0]
        call.update(output_sha256=digest, proposal_sha256=v.object_digest(dict(name=tool, arguments=args)))
        observations.append(dict(request=req, tool=tool, arguments=args, output=output))
        if tool != 'apply_edits':
            decisions[req] = dict(observation_sha256=digest, proof_sha256=v.sha(str(req).encode()),
                                  facts=[] if step == 'unrelated' else [step])
    fixture.finish(raw)
    patch = b'private patch'
    pinned = v.sha(patch) if source != current else None
    sent = bool(export and pinned)
    delivery = dict(final_sha256=current, patch_sha256=pinned, approved_ns=6000 if sent else None,
                    delivered_ns=7000 if sent else None, reconstructed_sha256=current if sent else None)
    result = dict(launch=launch, exit=int(not completed), trace=raw, observations=observations, changes=changes,
                  delivery=dict(delivery, patch=b64encode(patch).decode() if sent else None))
    attempt = cases._digest(dict(changes=changes, delivery=result['delivery']))
    grade = dict(independent=True, input_sha256=source, verifier_sha256=pins['verifier_sha256'],
                 within_scope=True, user_preserved=True, reconstructed_sha256=current if sent else None,
                 patch_sha256=pinned, **{k: scores[-1][k] if sent else None
                                         for k in ('target_passed', 'preserved_passed', 'error')})
    judged = dict(delivery=delivery, pins=pins, changes=scores, grade=grade, attempt_sha256=attempt,
                  final_sha256=current, changed_files=int(current != source), elapsed_ns=500,
                  bundle_sha256='c'*64, review_complete=all(s['effective'] is not None for s in scores))
    return result, judged, decisions


class Review(unittest.TestCase):
    def test_separate_boot_assessments_and_redaction(self):
        result, judged, decisions = data(['failure', 'relevant', 'same', 'wrong', 'fixed', 'test'])
        before = deepcopy((result, judged, decisions))
        items = api.observations(result)
        self.assertEqual([row['request'] for row in items], [2, 4, 12])
        self.assertEqual([row['exit_code'] for row in items], [1, None, 0])
        trace, report = api.review(result, judged, decisions)
        self.assertEqual((result, judged, decisions), before)
        self.assertTrue(report['complete_capture'] and report['retested'] and report['passed'])
        self.assertEqual(report['stop'], 'passed')
        self.assertEqual((report['first_change'], report['first_effective'], report['last_change']), (8, 10, 10))
        self.assertEqual(report['first']['failure_shown']['shown_request'], 3)
        self.assertEqual(report['first']['retest']['request'], 12)
        self.assertIsNone(report['first']['passed']['elapsed_ns'])
        self.assertEqual(trace['review']['delivery']['grade_elapsed_ns'], 500)
        self.assertEqual(analyze(trace), report)
        for token in ('private', 'apply_edits', 'VkFMVUU', 'read_file', 'bash'):
            self.assertNotIn(token, v.canonical(trace))

    def test_no_guesses_when_review_missing(self):
        result, judged, decisions = data(['fixed', 'test'])
        for missing in (None, {}):
            _, out = api.review(result, judged, missing)
            self.assertFalse(out['complete_capture'] or out['retested'])
            self.assertTrue(out['passed'])
            self.assertEqual(out['first']['retest']['state'], 'unknown')
            self.assertEqual(out['stop'], 'unknown')
        raw, out = api.review(result, None, decisions)
        self.assertEqual(raw, result['trace'])
        self.assertFalse(out['complete_capture'])

    def test_no_retest_after_later_edit_or_failure_or_unrelated_command(self):
        for steps in (['fixed', 'unrelated'], ['fixed', 'test', 'fixed'],
                      ['fixed', 'test', 'failure'], ['test', 'fixed']):
            with self.subTest(steps=steps):
                _, report = api.review(*data(steps))
                self.assertTrue(report['passed'] and report['complete_capture'])
                self.assertFalse(report['retested'])
                self.assertEqual(report['stop'], 'not_retested')
        _, out = api.review(*data(['fixed', 'test'], completed=False))
        self.assertTrue(out['passed'] and out['retested'])
        self.assertEqual(out['stop'], 'not_completed')

    def test_no_export_never_manufactures_a_grade(self):
        for steps, stop in (([], 'not_proposed'), (['fixed', 'test'], 'not_delivered'),
                            (['fixed', 'revert'], 'reverted'), (['same'], 'no_change')):
            with self.subTest(steps=steps):
                t, r = api.review(*data(steps, export=False))
                self.assertEqual(r['stop'], stop)
                self.assertFalse(r['approved'] or r['delivered'] or r['passed'])
                self.assertIsNone(t['review']['delivery']['delivered_ns'])
                self.assertTrue(r['complete_capture'])
        result, judged, decisions = data(['fixed'], export=False)
        judged['grade'].update(target_passed=1, preserved_passed=1)
        self.assertRaises(ValueError, api.review, result, judged, decisions)

    def test_confirmed_syntax_errors_do_not_fabricate_the_first_contribution(self):
        for steps in (['syntax'], ['syntax', 'fixed'], ['syntax', 'wrong', 'fixed']):
            t, report = api.review(*data(steps))
            self.assertIsNone(report['first_effective'])
            self.assertEqual(report['first']['effective']['state'], 'unknown')
            self.assertTrue(report['complete_capture'])
            broken = t['review']['contributions']['rows'][0]
            self.assertEqual(broken['error'], 'syntax')
            del broken['proof_sha256']
            self.assertRaises(ValueError, analyze, t)
        _, later = api.review(*data(['fixed', 'syntax']))
        self.assertEqual(later['first_effective'], 2)
        self.assertFalse(later['passed'])
        _, negative = api.review(*data(['wrong']))
        self.assertEqual(negative['first']['effective']['state'], 'absent')

    def test_unknown_effect_requires_specific_negative_evidence(self):
        for change in (dict(error=None), dict(effective=False), dict(error='timeout'), dict(proof_sha256=None),
                       dict(error='syntax', target_passed=0), dict(request=5)):
            result, judged, decisions = data(['syntax', 'wrong'])
            judged['changes'][0].update(change)
            self.assertRaises(ValueError, api.review, result, judged, decisions)

    def test_rejects_unbound_private_sources_and_false_labels(self):
        mutations = [
            lambda r, j, d: r['observations'][0].update(output='swapped'),
            lambda r, j, d: r['observations'][1].update(arguments='{}'),
            lambda r, j, d: r['launch'].update(case_sha256='4'*64),
            lambda r, j, d: r['changes'][0].update(request=1),
            lambda r, j, d: j['changes'][0].update(effective=False),
            lambda r, j, d: j['grade'].update(preserved_passed=0),
            lambda r, j, d: j['delivery'].update(approved_ns=None),
            lambda r, j, d: j.update(attempt_sha256='0'*64),
            lambda r, j, d: j.update(elapsed_ns=0),
            lambda r, j, d: d.update({11: d[2]}),
            lambda r, j, d: d[4].update(observation_sha256='0'*64),
            lambda r, j, d: d[4].update(facts=['test']),
            lambda r, j, d: d[2].update(facts=['effective']),
            lambda r, j, d: d[2].update(facts=['test']),
            lambda r, j, d: d[8].update(facts=['failure']),
        ]
        for number, mutate in enumerate(mutations):
            with self.subTest(number=number):
                args = data(['failure', 'relevant', 'fixed', 'test'])
                mutate(*args)
                self.assertRaises(ValueError, api.review, *args)

    def test_public_replay_checks_review_completeness_and_proof(self):
        for mutation in (
            lambda r: r['relevance'].pop(),
            lambda r: r['relevance'][0].update(observation_sha256='0'*64),
            lambda r: r['facts'].pop(),
            lambda r: r['contributions']['rows'][0].update(effective=False),
            lambda r: r['contributions']['rows'][0].update(after_sha256='a'*64),
            lambda r: r['contributions']['rows'][0].update(error='unknown'),
            lambda r: r['delivery'].update(graded_ns=9000),
            lambda r: r['delivery'].update(passed=False),
        ):
            t, _ = api.review(*data(['fixed', 'test']))
            mutation(t['review'])
            self.assertRaises(ValueError, analyze, t)
