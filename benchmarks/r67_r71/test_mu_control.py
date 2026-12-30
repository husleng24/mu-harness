"""Only synthetic wire, Store and guest receipts. No boot, account or filesystem input."""
from base64 import b64encode
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from verify_goal import object_digest as digest, sha
from r68 import test_trace
from . import cases, mu_control as api, screening_runner

SOURCE = {'app/runtime/check_launch.py': (0o100644, b'fake launcher')}
LAUNCHER = sha(b'fake launcher')
PATCH = b'+    return n + 1\n'


def _version():
    return dict(entry='mu run', commit='b'*40, source_sha256=digest(api.trial_runner.inventory(SOURCE)),
                product_sha256=digest('mu'), binary_sha256=digest('mu-study'), executor_sha256=digest('executor'),
                config_sha256=digest(api._config('repair')))


def _row(version, seed, name, session=None):
    workspace = digest([seed, name])
    config = api._config(name)
    launch = dict(workspace_sha256=workspace, config=config, manifest_sha256=version['source_sha256'],
                  binary_sha256=version['binary_sha256'], product_sha256=version['product_sha256'],
                  channel_sha256=digest([workspace, version['source_sha256'], config, LAUNCHER]),
                  case_sha256=screening_runner.SYNTHETIC, input_sha256=api.INITIAL,
                  prompt_sha256=sha(api.trial_demo.TASK.encode()), deps_sha256=api.calibration.SYNTHETIC_DEPS)
    repair, budget = name == 'repair', name == 'budget'
    t = dict(schema='mu-r68-1', task_sha256=launch['case_sha256'], prompt_sha256=launch['prompt_sha256'],
             run=1, parent=0, initial_sha256=api.INITIAL, turns=[], completed=not budget, review={})
    if name == 'deny':
        test_trace.add(t, 'command', api.INITIAL, api.INITIAL, vote=False, status='denied', rejection='denied')
        outputs = ['permission denied']
    else:
        test_trace.add(t, 'command', api.INITIAL, api.INITIAL, status='error', operation='checked')
        outputs = [json.dumps(dict(checked=True, stderr='AssertionError', exit_code=1))]
    if repair:
        test_trace.add(t, 'read', api.INITIAL, api.INITIAL)
        test_trace.add(t, 'edit', api.INITIAL, api.FINAL)
        test_trace.add(t, 'command', api.FINAL, api.FINAL)
        outputs += [json.dumps(dict(content='return n\n')), json.dumps(dict(applied=True)),
                    json.dumps(dict(exit_code=0, stdout='11\n'))]
    if not budget:
        test_trace.finish(t)
    # Model distinct delays before dispatch. Store and export share one
    # relative clock inside the phase fixture's ten-millisecond interval.
    delay = 1 + int(workspace[:8], 16) % 2_000_000

    def elapsed(us):
        return delay + us*1_000

    if session:
        session.admit(cases._encode(launch))
    messages = []
    for i, turn in enumerate(t['turns'], 1):
        turn.update(sent_ns=elapsed(turn['sent_ns']), reply_ns=elapsed(turn['reply_ns']))
        if session:
            body = cases._encode(dict(messages=messages))
            _, reply = session.exchange(i, body)
            turn.update(input_sha256=sha(body), reply_sha256=sha(reply))
        if turn['calls']:
            call, = turn['calls']
            for key in ('vote_ns', 'result_ns'):
                if call[key] is not None:
                    call[key] = elapsed(call[key])
            call.update(tool_id=sha(f'call{i}'.encode()), output_sha256=sha(outputs[i-1].encode()))
            if budget:
                call['shown_request'] = None
            if session:
                proposal = json.loads(reply)['choices'][0]['message']['tool_calls'][0]['function']
                call.update(proposal_sha256=digest(proposal))
                if call['approved'] is not None:
                    item = dict(tool=proposal['name'], args=json.loads(proposal['arguments']), request=call['request'])
                    if session.authorize(item, call['before_sha256']) is not call['approved']:
                        raise ValueError('unexpected approval')
                report = dict(status=call['status'], output=outputs[i-1])
                messages.append(dict(role='tool', tool_call_id=f'call{i}', content=json.dumps(report)))
    delivery = dict(final_sha256=api.INITIAL, patch_sha256=None, reconstructed_sha256=None,
                    approved_ns=None, delivered_ns=None)
    grade = None
    if repair:
        if session:
            session.export(PATCH)
        delivery.update(final_sha256=api.FINAL, patch_sha256=sha(PATCH), reconstructed_sha256=api.FINAL,
                        approved_ns=elapsed(500), delivered_ns=elapsed(600))
        grade = dict(independent=True, input_sha256=api.INITIAL, verifier_sha256=api.VERIFIER,
                     within_scope=True, user_preserved=True, reconstructed_sha256=api.FINAL,
                     patch_sha256=sha(PATCH), target_passed=1, preserved_passed=1, error=None)
    return dict(launch=launch, trace=t, delivery=delivery, grade=grade, exit=int(budget))


def sample(version, seed):
    """Synthetic evidence for verifier fixtures. The three boot pairs are deterministic per seed."""
    return dict(version_sha256=digest(version), launcher_sha256=LAUNCHER,
                trials=[_row(version, seed, name) for name in api.SCENARIOS])


class Controls(unittest.TestCase):
    def test_rounds_and_redaction(self):
        v = dict(_version(), config_sha256=digest('fixture'))
        first, second = (api.replay(sample(v, seed), v) for seed in range(2))
        self.assertEqual(len(set(first + second)), 12)
        self.assertEqual(len({digest(t['trace']) for seed in range(2)
                              for t in sample(v, seed)['trials']}), 6)
        data = sample(v, 1)
        for change in [
            lambda rows: rows[0]['launch'].update(binary_sha256=digest('other')),
            lambda rows: rows[0]['launch'].update(product_sha256=digest('other')),
            lambda rows: rows[1]['launch']['config'].update(timeout_ms=1000),
            lambda rows: rows[2]['launch']['config'].update(requests=70),
            lambda rows: rows[1]['launch'].update(channel_sha256=digest('other')),
            lambda rows: rows[1].update(launch=rows[0]['launch']),
            lambda rows: rows[0]['trace']['turns'][0]['calls'][0].update(shown_request=None),
            lambda rows: rows[1]['trace']['turns'][0]['calls'][0].update(approved=True),
            lambda rows: rows[0]['delivery'].update(patch='raw'),
            lambda rows: rows[2]['delivery'].update(final_sha256=api.FINAL),
            lambda rows: rows[2].update(exit=0),
            lambda rows: rows[2]['trace'].update(turns=[]),
            lambda rows: rows[0]['grade'].update(preserved_passed=0),
            lambda rows: rows[0]['grade'].update(reconstructed_sha256=digest('other')),
        ]:
            broken = deepcopy(data)
            change(broken['trials'])
            with self.assertRaises(ValueError):
                api.replay(broken, v)

    def _collect(self, *, alter=lambda row: None, current=lambda: None):
        version = _version()
        local = object()
        platform = SimpleNamespace(local=local, client='local')
        control = b'toy'
        measured = dict(manifest_sha256=version['source_sha256'], executor_sha256=version['executor_sha256'],
                        grader=digest('grader'))
        payload = cases._encode(dict(case_sha256=sha(control), input_sha256=api.INITIAL,
                                     deps_sha256=api.calibration.SYNTHETIC_DEPS, requests=70, max_tokens=65536))
        installed = object()
        self.events = []

        def trial(client, raw, session, **kwargs):
            self.assertEqual(kwargs, dict(local=local, installed=installed, product=version))
            name = session.scenario
            self.events.append(name)
            self.assertEqual(json.loads(raw)['requests'], 1 if name == 'budget' else 70)
            row = _row(version, 1, name, session)
            row.pop('grade')
            row['changes'] = [dict(request=6)] if name == 'repair' else []
            row['delivery']['patch'] = b64encode(PATCH).decode() if name == 'repair' else None
            alter(row)
            return row

        def grade(client, blob, result, **kwargs):
            self.events.append('grade')
            self.assertEqual(blob, control)
            self.assertEqual(kwargs, dict(local=local, expected_manifest=measured['grader']))
            row = _row(version, 1, 'repair')
            return dict(review_complete=True, grade=row['grade'], delivery=row['delivery'],
                        changes=[dict(request=6, after_sha256=api.FINAL, effective=True)])

        with (patch.object(screening_runner, 'SYNTHETIC', sha(control)),
              patch.object(api.local_platform, 'executor', return_value=measured),
              patch.object(api.local_products, 'load', return_value=installed),
              patch.object(api.trial_runner, 'sources', return_value=SOURCE),
              patch.object(api.trial_demo, 'payload', return_value=payload),
              patch.object(api.trial_runner, 'trial', trial), patch.object(api.trial_runner, 'grade', grade),
              redirect_stdout(StringIO())):
            data = api.run(platform, control, version, current=current)
            self.assertEqual(len(api.replay(data, version)), 6)
            return data

    def test_disconnected_path(self):
        data = self._collect()
        self.assertEqual(self.events, ['repair', 'grade', 'deny', 'budget'])
        self.assertNotIn('AssertionError', str(data))
        self.assertNotIn('counter.py', str(data))

    def test_bad_wire_and_revocation_stop(self):
        with self.assertRaises(ValueError):
            self._collect(alter=lambda row: row['trace']['turns'][1].update(input_sha256=digest('wrong')))
        self.assertEqual(self.events, ['repair'])
        with self.assertRaises(ValueError):
            self._collect(current=Mock(side_effect=[True, True, True, True, False]))
        self.assertEqual(self.events, ['repair'])

    def test_deny_requires_feedback_and_budget_refuses_second_dispatch(self):
        version = _version()
        for name in ('deny', 'budget'):
            launch = _row(version, 42, name)['launch']
            job = dict(launch, requests=launch['config']['requests'])
            session = api._Control(cases._encode(job), name, version, LAUNCHER, lambda: None)
            with redirect_stdout(StringIO()):
                session.admit(cases._encode(launch))
                session.exchange(1, b'{"messages":[]}')
            item = dict(tool='bash', args=dict(cwd='.', command=api.trial_demo.CHECK), request=2)
            self.assertIs(session.authorize(item, api.INITIAL), name == 'budget')
            observation = dict(status='denied' if name == 'budget' else 'ok', output='permission denied')
            tool = dict(role='tool', tool_call_id='call1', content=json.dumps(observation))
            with self.assertRaises(ValueError):
                session.exchange(2, cases._encode(dict(messages=[tool])))
            self.assertEqual(session.step, 1)
            with self.assertRaises(ValueError):
                session.export(PATCH)
