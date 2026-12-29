"""Offline: exercise public replay and the real SQLite ledger with synthetic callbacks only."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verify_goal import canonical, meter_digest, object_digest, parse, sha
from . import cases, ledger, record, service, trial_record, verify
from .test_ledger import body, packet, reply
from .test_trace_review import data
from .test_verify import Fixture


class TrialRecord(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.f = f = Fixture(self.root)
        self.enterContext(patch.object(ledger, '_folder', return_value=self.root/'private'))
        self.enterContext(patch.object(ledger, '_now', side_effect=lambda: f.now))
        self.book = ledger.create(self.root)
        self.config = dict(entry='mu run', model='deepseek-flash', effort='high', requests=70,
                           max_tokens=10, timeout_ms=120000, store=True, check_fd=True, collector=True)
        version = self.version = f.versions['B']
        version.update(product_sha256=object_digest('product'), config_sha256=object_digest(self.config))
        self.p = f.m['policy']
        self.start = f.now
        self.response = packet(reply('chat'))
        self.probe_id = 'protocol-01-1-req1'
        self._meter('protocol-01').exchange(self.probe_id, service.probe('chat', self.p))
        probe = self.book.events('protocol-01')
        f.record(dict(id='protocol-01', commit='a'*40, command='example', exit=0,
                      passed=['protocol'], payload='synthetic', task_inputs=False, log_sha256=f.write('protocol-01.log', 'ok'),
                      meter=probe, units=12, source='live', meter_sha256=meter_digest(probe), plan_sha256=self.book.plan))
        f.save()
        self.book.close_reviewed()
        f.advance('D01/B')
        self.start = f.now
        self.audit = verify._audit(self.root)

    def _meter(self, name):
        def grant(pos, protocol, rid, raw):
            self.assertEqual(pos, name)
            return dict(position=pos, protocol=protocol, id=rid, body_sha256=sha(raw), trial=1,
                        started_ms=self.start, deadline_ms=self.start+50, plan_sha256=self.book.plan,
                        authorized=True, price_current=True, grader_ready=True, isolated=True,
                        model_verified=True, input_bound=10, synthetic='/' not in pos,
                        **{key: self.p[key] for key in ('scope_sha256', 'model', 'effort', 'service')})

        return ledger.Meter(self.book, name, 'chat', grant, lambda *args: (200, self.response),
                            revoked=lambda: False)

    def _args(self, steps=('fixed', 'test'), *, export=True, completed=True):
        result, judge, relevance = data(steps, export=export, completed=completed)
        launch, trace = result['launch'], result['trace']
        cal = self.audit.calibrations['D01']
        src, dst = trace['initial_sha256'], cal['input_sha256']
        trace.update(task_sha256=cal['case_sha256'], initial_sha256=dst)
        launch.update(case_sha256=cal['case_sha256'], input_sha256=dst,
                      manifest_sha256=self.version['source_sha256'], binary_sha256=self.version['binary_sha256'],
                      product_sha256=self.version['product_sha256'], workspace_sha256=object_digest('workspace'),
                      channel_sha256=object_digest('channel'), config=self.config)
        meter = self._meter('D01/B')
        for index, turn in enumerate(trace['turns'], 1):
            raw = body('chat')
            answer = meter.exchange(f'D01-B-1-req{index}', raw)
            turn.update(input_sha256=sha(raw), reply_sha256=sha(answer))
            for call in turn['calls']:
                for key in ('before_sha256', 'after_sha256'):
                    if call[key] == src:
                        call[key] = dst
        if result['changes']:
            result['changes'][0]['before_sha256'] = dst
        else:
            result['delivery']['final_sha256'] = judge['delivery']['final_sha256'] = judge['final_sha256'] = dst
        for key in ('input_sha256', 'verifier_sha256'):
            judge['grade'][key] = judge['pins'][key] = cal[key]
        for group in ('target', 'preserved'):
            key = group+'_total'
            judge['pins'][key] = cal[key]
            for row in judge['changes']+[judge['grade']]:
                if row[group+'_passed']:
                    row[group+'_passed'] = cal[key]
        judge['attempt_sha256'] = cases._digest({k: result[k] for k in ('changes', 'delivery')})
        identity = dict(model=self.p['model'], effort='high', protocol='chat', service_request=self.probe_id,
                        reply_sha256=sha(self.response), model_identity='version')
        proof = dict(confirmed=True, identity=identity, started_ms=self.start, ended_ms=self.start+40,
                     closure_sha256=object_digest('verified'), executor_sha256=self.version['executor_sha256'],
                     bundle_sha256=judge['bundle_sha256'], product_sha256=self.version['product_sha256'],
                     prompt_sha256=launch['prompt_sha256'], launch_sha256=cases._digest(launch),
                     interventions=0, terminal='completed' if completed else 'budget')
        return dict(events=self.book.events('D01/B'), result=result, judged=judge, relevance=relevance, proof=proof)

    def _record(self, *args, **kwargs):
        params = self._args(*args, **kwargs)
        before = deepcopy(params)
        book = deepcopy(self.audit.book)
        with patch.object(Path, 'open', side_effect=AssertionError('unexpected I/O')):
            pin, files = trial_record.build(self.audit, 'D01/B', 1, **params)
            self.assertEqual((pin, files), trial_record.build(self.audit, 'D01/B', 1, **params))
        self.assertEqual(before, params)
        self.assertEqual(book, self.audit.book)
        self.assertEqual(set(files), {'D01-B-1.json', 'D01-B-1-trace.json'})
        self.assertEqual(pin, dict(id='D01-B-1', sha256=sha(files['D01-B-1.json'])))
        self.assertEqual(self.book.status()['open'], ('D01/B', 1))
        for name, raw in files.items():
            self.assertNotIn(b'private', raw)
            self.assertNotIn(b'VkFMVUU', raw)
            (self.f.evidence/name).write_bytes(raw)
        with (self.root/'results.jsonl').open('ab') as dst:
            dst.write(canonical(pin).encode()+b'\n')
        review = verify.verify(self.root)
        self.assertEqual(review['status'], 'WAITING')
        self.assertEqual(review['missing'][0], 'cal-D02')
        self.assertEqual(review['summary']['valid'], 1)
        self.book.close_reviewed()
        self.assertEqual(self.book.audit()['charged'], review['summary']['total_units'])
        self.assertRaises(ValueError, trial_record.build, verify._audit(self.root), 'D01/B', 1, **params)
        return review['summary']['attempts'][0], parse(files['D01-B-1.json'])

    def test_full_success(self):
        score, row = self._record(['failure', 'relevant', 'wrong', 'fixed', 'test'])
        self.assertTrue(score['success'])
        self.assertEqual((row['first_change'], row['first_effective'], row['retest']['action']), (6, 8, 10))
        self.assertEqual(len(row['receipts']), 2)

    def test_no_attempted_edit(self):
        score, row = self._record([])
        self.assertFalse(score['success'])
        self.assertIsNone(row['first_change'])
        self.assertIsNone(row['grade']['target_passed'])

    def test_declined_delivery(self):
        score, row = self._record(export=False)
        self.assertFalse(score['success'] or row['delivered'])
        self.assertIsNone(row['grade']['reconstructed_sha256'])

    def test_failed_grade(self):
        score, row = self._record(['syntax'])
        self.assertFalse(score['success'])
        self.assertEqual(row['grade']['error'], 'syntax')
        self.assertIsNone(row['first_effective'])
        self.assertIsNone(score['effective'])
        groups = verify.verify(self.root)['summary']['with_replacements']['groups']
        self.assertEqual(groups['D/B/L1']['effective_unknown'], 1)

    def test_proven_contribution_with_unknown_first_time(self):
        score, row = self._record(['syntax', 'wrong', 'fixed', 'test'])
        self.assertTrue(score['success'] and score['effective'])
        self.assertIsNone(row['first_effective'])
        group = verify.verify(self.root)['summary']['with_replacements']['groups']['D/B/L1']
        self.assertEqual(group['effective'], 1)
        self.assertNotIn('effective_unknown', group)

    def test_independent_grade_cannot_replace_a_retest(self):
        score, _ = self._record(['fixed', 'test', 'fixed'])
        self.assertTrue(score['passed'])
        self.assertFalse(score['success'] or score['retested'])

    def test_terminal_budget_cannot_count_as_success(self):
        score, row = self._record(completed=False)
        self.assertEqual(row['terminal'], 'budget')
        self.assertFalse(score['success'])

    def test_rejects_different_conditions_or_partial_evidence(self):
        params = self._args()
        failures = [
            lambda a: a['proof'].update(confirmed=False),
            lambda a: a['proof'].update(launch_sha256='0'*64),
            lambda a: a['proof'].update(product_sha256='0'*64),
            lambda a: a['proof'].update(executor_sha256='0'*64),
            lambda a: a['proof'].update(prompt_sha256='0'*64),
            lambda a: a['proof'].update(bundle_sha256='0'*64),
            lambda a: a['proof'].update(terminal='timeout'),
            lambda a: a['proof'].update(ended_ms=self.start+101),
            lambda a: a['proof'].update(started_ms=self.start+5),
            lambda a: a['proof']['identity'].update(protocol='responses'),
            lambda a: a['proof']['identity'].update(service_request='D01-B-1-req1'),
            lambda a: a['proof']['identity'].update(model='other'),
            lambda a: a['events'][0].update(secret='not public'),
            lambda a: a['events'][0].update(id='V01-B-1-req1'),
            lambda a: a['events'][0].update(reserved=0),
            lambda a: a['events'][0].update(settled=False),
            lambda a: a['events'][0].update(body_sha256='1'*64),
            lambda a: a['events'][0].update(reply_sha256='1'*64),
            lambda a: a['events'].reverse(),
            lambda a: a['events'].pop(),
            lambda a: a['judged']['grade'].update(extra='not public'),
            lambda a: a['judged']['pins'].update(target_total=99),
            lambda a: a['relevance'].clear(),
        ]
        for i, mutate in enumerate(failures):
            with self.subTest(index=i):
                copy = deepcopy(params)
                mutate(copy)
                self.assertRaises(ValueError, trial_record.build, self.audit, 'D01/B', 1, **copy)
        self.assertEqual(self.book.status()['open'], ('D01/B', 1))

    def test_rejects_wrong_build_even_with_matching_launch_proof(self):
        params = self._args()
        for name in ('product_sha256', 'binary_sha256', 'manifest_sha256', 'channel_sha256', 'config'):
            copy = deepcopy(params)
            launch = copy['result']['launch']
            if name == 'config':
                launch[name]['requests'] = 2
            elif name == 'channel_sha256':
                launch[name] = launch['workspace_sha256']
            else:
                launch[name] = '1'*64
            copy['proof'].update(launch_sha256=cases._digest(launch), product_sha256=launch['product_sha256'])
            self.assertRaises(ValueError, trial_record.build, self.audit, 'D01/B', 1, **copy)

    def test_public_replay_rechecks_matching_turns_and_grader(self):
        params = self._args()
        pin, files = trial_record.build(self.audit, 'D01/B', 1, **params)
        for field in ('input_sha256', 'reply_sha256', 'receipt_sha256'):
            row, trace = (parse(files[pin['id']+suffix]) for suffix in ('.json', '-trace.json'))
            if field == 'receipt_sha256':
                row['grade'][field] = '0'*64
            else:
                trace['turns'][-1][field] = '0'*64
            raw = canonical(trace).encode()
            row['trace_sha256'] = sha(raw)
            data = canonical(row).encode()
            forged = {pin['id']+'.json': data, pin['id']+'-trace.json': raw}
            with self.subTest(field=field):
                self.assertRaises(ValueError, record.append, self.root, dict(pin, sha256=sha(data)), forged)
                self.assertEqual(self.book.status()['open'], ('D01/B', 1))
                self.assertEqual(verify.verify(self.root)['summary']['valid'], 0)
        record.append(self.root, pin, files)
        self.book.close_reviewed()
        self.assertEqual(verify.verify(self.root)['summary']['valid'], 1)

    def test_evidence_has_one_registered_position(self):
        params = self._args()
        for position, trial in [('V01/B', 1), ('D02/B', 1), ('D01/B', 2), ('T01/Pi', 1)]:
            self.assertRaises(ValueError, trial_record.build, self.audit, position, trial, **params)
        self.audit.stamps.add(params['result']['launch']['workspace_sha256'])
        self.assertRaises(ValueError, trial_record.build, self.audit, 'D01/B', 1, **params)
