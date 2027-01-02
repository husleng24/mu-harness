"""Bounded, synthetic R68 controls. No external processes or model calls."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from r68.trace import analyze, main, v


def sample(task_sha256='a'*64, initial_sha256='b'*64, final_sha256='c'*64,
           patch_sha256='d'*64, *, success=True):
    """A synthetic control for the offline verifier. Never an experimental result."""
    trace = dict(schema='mu-r68-1', task_sha256=task_sha256, prompt_sha256='e'*64,
                 run=1, parent=0, initial_sha256=initial_sha256, turns=[], completed=True,
                 review=dict(facts=[], complete=True))
    add(trace, 'read', initial_sha256, initial_sha256, fact='relevant')
    add(trace, 'edit', initial_sha256, final_sha256, fact='effective')
    if success:
        add(trace, 'command', final_sha256, final_sha256, fact='test')
    finish(trace)
    if success:
        trace['review']['delivery'] = dict(approved=True, delivered=True, passed=True,
                                        final_sha256=final_sha256, patch_sha256=patch_sha256,
                                        proof_sha256='1'*64, approved_ns=700, delivered_ns=800, graded_ns=900)
    return trace


def turn(trace):
    number = len(trace['turns'])
    model = 2*number+1
    row = dict(model=model, record=number*3+1, decision=0, calls=[],
               input_sha256='7'*64, reply_sha256='8'*64, sent_ns=number*100, reply_ns=number*100+1)
    trace['turns'].append(row)
    return row


def finish(trace):
    turn(trace)['decision'] = 1


def add(trace, category, before, after, *, fact=None, status='ok', vote=True, operation=None,
        output='0', rejection=None):
    t = turn(trace)
    request = t['model']+1
    if not operation and not rejection:
        operation = 'read' if category == 'read' else 'effect'
    if category == 'read':
        vote = None
    t['calls'].append(dict(model=t['model'], request=request, action=1, category=category,
        proposal_sha256=v.sha(category.encode()), tool_id='2'*64, approved=vote,
        vote_ns=t['sent_ns']+2 if vote is not None else None,
        result_ns=t['sent_ns']+3 if vote else None,
        before_sha256=before if vote is not None else None,
        after_sha256=after if vote else None, operation=operation, status=status,
        output_sha256=output*64, observation=t['record']+2, shown_request=request+1,
        rejection=rejection, exit_code=(int(status != 'ok') if category=='command' and operation else None)))
    if fact:
        trace['review']['facts'].append(dict(request=request, kind=fact, proof_sha256='9'*64))


class Replay(unittest.TestCase):
    def test_firsts_and_denominators(self):
        result = analyze(sample())
        self.assertEqual((result['requests'], result['actions'], result['executed'], result['checks']), (4,3,3,1))
        self.assertEqual((result['first_change'], result['first_effective']), (4,4))
        self.assertEqual(result['stop'], 'passed')
        self.assertEqual(result['first']['edit_proposed']['models_before'], 2)
        self.assertEqual(result['first']['edit_proposed']['elapsed_ns'], 101)
        self.assertEqual(result['first']['failure']['state'], 'absent')
        self.assertEqual(result['first']['failure_shown']['state'], 'not_applicable')
        self.assertTrue(result['retested'] and result['approved'] and result['delivered'] and result['passed'])
        self.assertEqual(analyze(sample(success=False))['stop'], 'not_retested')

    def test_notice_before_effect_and_rejection(self):
        t = sample()
        t['turns'].clear()
        t['review'] = dict(facts=[], complete=True)
        b = t['initial_sha256']
        add(t, 'command', b, b, fact='failure', status='error', operation='checked')
        add(t, 'edit', b, b, vote=False, status='denied', rejection='denied')
        finish(t)
        out = analyze(t)
        self.assertEqual(out['first']['failure_shown']['elapsed_ns'], 100)
        self.assertEqual(out['stop'], 'denied')
        t['turns'].pop()
        add(t, 'edit', b, b)
        finish(t)
        out = analyze(t)
        self.assertEqual(out['stop'], 'no_change')
        self.assertEqual(out['repeated'], 1)
        self.assertEqual(out['max_stale'], 0)

    def test_identical_command_new_output(self):
        t = sample()
        t['turns'].clear()
        t['review'] = dict(facts=[], complete=True)
        b = t['initial_sha256']
        for output in 'aaabb':
            add(t, 'command', b, b, output=output)
        finish(t)
        out = analyze(t)
        self.assertEqual((out['repeated'], out['max_stale']), (4,2))
        self.assertEqual(out['stop'], 'not_proposed')
        self.assertEqual(out['first']['edit_executed']['state'], 'not_applicable')

    def test_executed_edit_without_replacement(self):
        for operation in ('conflict', 'missing'):
            with self.subTest(operation=operation):
                self.check_no_replacement(operation)

    def check_no_replacement(self, operation):
        t = sample(success=False)
        t['turns'].clear()
        t['review'] = dict(facts=[], complete=True)
        b = t['initial_sha256']
        add(t, 'edit', b, b, status='error', operation=operation)
        finish(t)
        out = analyze(t)
        self.assertEqual((out['edit_executions'], out['stop']), (1, 'no_change'))
        self.assertIsNone(out['first_change'])
        self.assertEqual(out['final_sha256'], b)
        call = t['turns'][0]['calls'][0]
        original = call.copy()
        for key, value in (('category', 'command'), ('category', 'other'), ('status', 'ok'),
                           ('approved', False), ('after_sha256', 'c'*64), ('rejection', 'invalid')):
            call[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                analyze(t)
            call.update(original)
        call.update(after_sha256=None, result_ns=None)
        self.assertFalse(analyze(t)['complete_capture'])
        call.update(original)
        t['turns'].pop()
        t['completed'] = False
        call.update(observation=None, status=None, output_sha256=None, shown_request=None)
        self.assertRaises(ValueError, analyze, t)

    def test_same_command_new_input(self):
        t = sample()
        b, c = t['initial_sha256'], 'c'*64
        t['turns'].clear()
        t['review'] = dict(facts=[], complete=True)
        add(t, 'command', b, b)
        add(t, 'edit', b, c)
        add(t, 'command', c, c)
        finish(t)
        out = analyze(t)
        self.assertEqual((out['repeated'], out['max_stale']), (1, 0))
        self.assertFalse(out['retested'])

    def test_validation_and_guards_do_not_count_as_execution(self):
        for stage, vote in (('invalid', None), ('guard_before', None), ('guard_after', True)):
            t = sample(success=False)
            t['turns'].clear()
            t['review'] = dict(facts=[], complete=True)
            b = t['initial_sha256']
            add(t, 'edit', b, b, rejection=stage, vote=vote, status='error' if stage == 'invalid' else 'denied')
            finish(t)
            out = analyze(t)
            self.assertEqual(out['stop'], stage)
            self.assertEqual(out['first']['edit_validated']['valid'], stage != 'invalid')
            self.assertEqual(out['edit_proposals'], 1)
            self.assertEqual(out['edit_attempts'], 0)
            self.assertEqual(out['edit_executions'], 0)

    def test_complete_but_undelivered_or_rejected(self):
        for removed, reason in ((True, 'not_delivered'), (False, 'grade_failed')):
            t = sample()
            if removed:
                del t['review']['delivery']
            else:
                t['review']['delivery']['passed'] = False
            out = analyze(t)
            self.assertEqual(out['stop'], reason)
            self.assertTrue(out['retested'])
        t = sample()
        t['review']['delivery']['approved_ns'] = 850
        self.assertRaises(ValueError, analyze, t)

    def test_undo_and_stale_retest(self):
        t = sample()
        del t['review']['delivery']
        t['turns'].pop()
        add(t, 'edit', 'c'*64, 'b'*64)
        finish(t)
        out = analyze(t)
        self.assertFalse(out['retested'])
        self.assertEqual(out['stop'], 'reverted')
        self.assertEqual(out['first_change'], 4)
        t['turns'][-2]['calls'][0]['after_sha256'] = '6'*64
        out = analyze(t)
        self.assertEqual(out['stop'], 'not_retested')
        self.assertFalse(out['retested'])

    def test_unknown_instead_of_inference(self):
        t = sample(success=False)
        t['review'] = {}
        out = analyze(t)
        self.assertIsNone(out['first_effective'])
        self.assertEqual(out['first']['effective']['state'], 'unknown')
        self.assertEqual(out['first']['relevant']['state'], 'unknown')
        t['turns'][1]['calls'][0].update(after_sha256=None, result_ns=None)
        out = analyze(t)
        self.assertIsNone(out['first_change'])
        self.assertEqual(out['first']['changed']['state'], 'unknown')
        self.assertEqual(out['stop'], 'unknown')

    def test_late_gap_cannot_preserve_old_retest(self):
        t = sample()
        del t['review']['delivery']
        t['turns'].pop()
        add(t, 'edit', 'c'*64, None)
        t['turns'][-1]['calls'][0]['result_ns'] = None
        finish(t)
        out = analyze(t)
        self.assertFalse(out['retested'])
        self.assertFalse(out['complete_capture'])
        self.assertEqual(out['first']['retest']['state'], 'unknown')

    def test_missing_observation_and_lost_feedback(self):
        for missing in (True, False):
            t = sample(success=False)
            t['review'] = {}
            t['turns'].pop()
            t['completed'] = False
            call = t['turns'][1]['calls'][0]
            call.update(shown_request=None)
            if missing:
                call.update(observation=None, status=None, output_sha256=None)
            out = analyze(t)
            self.assertEqual(out['executed'], 1 if missing else 2)
            self.assertEqual(out['stop'], 'observation_missing' if missing else 'feedback_missing')

    def test_reject_tamper(self):
        for key, value in (('model', 3), ('action', 2), ('request', 8), ('observation', 5),
                           ('approved', False), ('exit_code', 2), ('shown_request', 5),
                           ('before_sha256', 'b'*64), ('category', 'edit'), ('result_ns', 5),
                           ('operation', 'checked'), ('raw', 'forbidden')):
            t = sample()
            t['turns'][2]['calls'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                analyze(t)
        t = sample()
        t['review']['facts'][-1]['request'] = 4
        with self.assertRaises(ValueError):
            analyze(t)
        t = sample()
        t['review']['delivery']['final_sha256'] = 'b'*64
        with self.assertRaises(ValueError):
            analyze(t)
        t = sample()
        del t['review']['facts'][-1]
        with self.assertRaises(ValueError):
            analyze(t)

    def test_offline_command_and_redacted_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'trace.json'
            path.write_text(v.canonical(sample()))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([str(path)]), 0)
            self.assertEqual(v.parse(output.getvalue()), analyze(sample()))
            path.write_text('{"secret":"do not reveal"}')
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                self.assertNotEqual(main([str(path)]), 0)
            self.assertNotIn('secret', error.getvalue())
