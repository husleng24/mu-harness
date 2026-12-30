"""No network, service or project access."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from . import cases, dispatch as d, local_platform, test_admission, trial_runner


def deployment(folder):
    return local_platform.Deployment(object(), folder, '1'*40, 'b'*64)


class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.trial = tmp/'D01-B-1'
        b = self.b = test_admission.Decisions()
        b.setUp()
        cal = dict(b.release, bundle_sha256=d.sha(b'judge'))
        self.book = Mock(root=tmp, plan='c'*64)
        self.book.status.return_value = dict(open=('D01/B', 1), pending=None, reserved=0)
        self.book.events.return_value = [dict(reply_sha256='3'*64)]
        audit = SimpleNamespace(m=dict(policy=b.policy, plan_sha256=self.book.plan),
            manifest_hash='c'*64, records=b'', versions={'B': b.votes.version}, calibrations={'D01': cal}, stamps=set(),
            checks={'cal-D01': cal}, allow_dispatch=Mock())
        self.session = Mock(identity=dict(reply_sha256='3'*64))
        self.session.exchange.return_value = b'reply'
        self.result = dict(launch=b.launch, trace=dict(turns=[dict(calls=[])]),
                           delivery=dict(patch=None), changes=[], observations=[])
        self.proof = dict(run='123', tls='TLSv1.3', exchanges=7, transcript_sha256='1'*64,
                          client_sha256='2'*64, server_sha256='3'*64)
        self.grade = dict(bundle_sha256=cal['bundle_sha256'])
        self.caller = dict(public=tmp/'public', publish=Mock(), vault=tmp/'seals',
                           private_root=tmp/'assets', attempts=tmp, manifest='5'*64,
                           executor='4'*64, key='synthetic', observed={}, revoked=lambda: False)
        ctx = self.enterContext
        ctx(patch.dict(d.os.environ, clear=True))
        ctx(patch.object(d.verify, '_audit', return_value=audit))
        self.release = ctx(patch.object(d.cases_screen, 'client_input', return_value=(b.release, b'sample')))
        self.judge = ctx(patch.object(d.cases_screen, 'trial_grader_input', return_value=(cal, b'judge')))
        self.service = ctx(patch.object(d.service, 'DeepSeek', return_value=self.session))
        self.confirm = ctx(patch.object(d.hosted, 'confirm'))
        self.connect = ctx(patch.object(d.hosted, 'connect', return_value=nullcontext((tmp, '123', 'a'*40))))
        ctx(patch.object(d.link, 'desktop', self.desktop))

    def desktop(self, folder, run, mode, job, **actions):
        self.assertEqual((run, mode), ('123', 'trial'))
        self.assertEqual(job, (self.trial/'job.json').read_bytes())
        self.judge.assert_not_called()
        self.assertTrue(actions['admit'](cases._encode(self.b.launch)))
        self.service.call_args.kwargs['approve_body']('D01/B', 1, b'prompt')
        self.assertEqual(actions['exchange'](1, b'prompt'), b'reply')
        self.assertEqual(actions['grader'](cases._encode(self.result)), b'judge')
        self.assertTrue((self.trial/'client.json').exists())
        return cases._encode(self.grade), self.proof

    def attempt(self):
        return d.run(self.book, 'D01/B', 1, **self.caller)

    def offline(self):
        self.enterContext(patch.object(d.verify_plan, 'local_scope', return_value={'grader': 'd'*64}))
        self.deployment = deployment(self.out)
        self.b.policy['local'] = self.deployment.binding()
        self.caller.update(public=None, publish=None, deployment=self.deployment)
        self.manifest = self.enterContext(patch.object(local_platform, 'client_manifest', return_value='5'*64))
        self.products = self.enterContext(patch('r67_r71.local_products.load', return_value={'mu': b'test'}))
        self.client = self.enterContext(patch.object(trial_runner, 'trial', side_effect=self.local_client))
        self.grader = self.enterContext(patch.object(trial_runner, 'grade', return_value=self.grade))

    def local_client(self, client, job, console, *, local, native, installed, product):
        self.assertEqual(product, self.b.votes.version)
        self.assertEqual(installed, self.products.return_value)
        self.assertEqual((client, local, native), (self.out, self.deployment.local, None))
        self.assertEqual(job, (self.trial/'job.json').read_bytes())
        self.assertTrue(console.admit(cases._encode(self.b.launch)))
        self.service.call_args.kwargs['approve_body']('D01/B', 1, b'prompt')
        self.assertEqual(console.exchange(1, b'prompt'), (200, b'reply'))
        self.judge.assert_not_called()
        return self.result

    def test_no_deployment_or_account_call_on_product_drift(self):
        self.offline()
        self.products.side_effect = ValueError('changed product')
        with self.assertRaisesRegex(ValueError, 'changed product'):
            self.attempt()
        self.release.assert_not_called()
        self.session.account.assert_not_called()
        self.client.assert_not_called()
        self.connect.assert_not_called()
        self.assertFalse(self.trial.exists())

    def test_changed_client_manifest_keeps_case_sealed(self):
        self.offline()
        self.manifest.return_value = '9'*64
        with self.assertRaisesRegex(ValueError, 'unregistered client'):
            self.attempt()
        self.products.assert_not_called()
        self.release.assert_not_called()
        self.session.account.assert_not_called()
        self.client.assert_not_called()

    def test_local_two_guests_close_with_distinct_proof(self):
        self.offline()
        self.caller['manifest'] = None
        self.assertEqual(self.attempt(), 'D01-B-1')
        self.manifest.assert_called_once_with(self.deployment, self.b.votes.version)
        self.grader.assert_called_once_with(self.out, b'judge', self.result, local=self.deployment.local,
                                            expected_manifest='d'*64)
        self.connect.assert_not_called()
        self.confirm.assert_not_called()
        closure = cases._read(self.trial/'closure.json', 65536)
        self.assertNotIn('tls', closure['desktop'])
        self.assertRegex(closure['runner']['run'], r'^local-[a-f0-9]{64}$')
        self.assertEqual(closure['runner']['local'], self.b.policy['local'])
        self.assertEqual(closure['runner']['run'], closure['desktop']['run'])
        self.assertEqual(closure['desktop']['grader_poweroff_ms'], closure['ended_ms'])
        self.assertGreaterEqual(closure['ended_ms'], closure['desktop']['client_poweroff_ms'])
        with self.assertRaises(FileExistsError):
            self.attempt()
        self.client.assert_called_once()
        self.session.exchange.assert_called_once()

    def test_local_teardown_failure_keeps_grader_sealed(self):
        self.offline()
        def failed(*args, **kwargs):
            self.local_client(*args, **kwargs)
            raise OSError('teardown')
        self.client.side_effect = failed
        with self.assertRaises(OSError):
            self.attempt()
        self.judge.assert_not_called()
        self.grader.assert_not_called()
        self.connect.assert_not_called()
        self.assertFalse((self.trial/'received.json').exists())
        with self.assertRaises(FileExistsError):
            self.attempt()
        self.client.assert_called_once()

    def test_local_admission_vote_and_export_are_single_use(self):
        exchange = Mock(return_value=b'reply')
        approve, export = Mock(return_value=False), Mock(return_value=True)
        item = dict(request=2, model=1, action=1, tool='bash', args=dict(command='check', cwd='.'))
        with d.local_receipt.Console(lambda raw: True, exchange, approve, export) as console:
            self.assertTrue(console.admit(b'launch'))
            self.assertEqual(console.exchange(1, b'body'), (200, b'reply'))
            self.assertFalse(console.authorize(item, 'a'*64))
            self.assertTrue(console.export(b'diff'))
        with self.assertRaises(ValueError):
            console.exchange(2, b'extra')
        with self.assertRaises(ValueError):
            with d.local_receipt.Console(lambda raw: True, exchange, approve, export) as console:
                console.admit(b'launch')
                console.exchange(2, b'out-of-order')
        exchange.assert_called_once_with(1, b'body')
        approve.assert_called_once_with(item, 'a'*64)
        export.assert_called_once_with(b'diff')

    def test_local_revoke_while_loading_control_does_not_launch_grader(self):
        self.offline()
        stopped = False
        self.caller['revoked'] = lambda: stopped
        def stop(*args):
            nonlocal stopped
            stopped = True
            return self.judge.return_value
        self.judge.side_effect = stop
        with self.assertRaisesRegex(ValueError, 'authorization changed'):
            self.attempt()
        self.grader.assert_not_called()
        self.assertFalse((self.trial/'received.json').exists())

    def test_local_grading_interruption_has_no_cleanup_receipt(self):
        self.offline()
        self.grader.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.attempt()
        self.assertTrue((self.trial/'client.json').exists())
        self.assertFalse((self.trial/'received.json').exists())
        with self.assertRaises(FileNotFoundError):
            d.confirm(self.book, self.out, self.trial.name, deployment=self.deployment)
        self.grader.assert_called_once()
        self.session.exchange.assert_called_once()
        self.connect.assert_not_called()

    def test_local_no_implicit_platform_or_fallback_before_account(self):
        local = deployment(self.out)
        self.caller['deployment'] = local
        with self.assertRaises(ValueError):
            self.attempt()
        self.b.policy['local'] = local.binding()
        with self.assertRaises(ValueError):
            self.attempt()
        self.caller.update(public=None, publish=None)
        for item in (None, local_platform.Deployment(None, self.out, local.commit, local.platform_sha256),
                     local_platform.Deployment(object(), self.out, local.commit, 'd'*64)):
            self.caller['deployment'] = item
            with self.assertRaises(ValueError):
                self.attempt()
        self.session.account.assert_not_called()
        self.connect.assert_not_called()
        self.assertFalse(self.trial.exists())

    def test_local_confirmation_requires_original_intent_platform_and_journal(self):
        self.offline()
        self.book.status.return_value['pending'] = 'unclear'
        with self.assertRaises(ValueError):
            self.attempt()
        self.book.status.return_value['pending'] = None
        with self.assertRaises(ValueError):
            d.confirm(self.book, self.out, self.trial.name)
        for name, key in (('runner', 'nonce'), ('intent', 'executor_sha256')):
            path = self.trial/(name+'.json')
            raw = path.read_bytes()
            path.write_bytes(cases._encode(dict(d.parse(raw), **{key: '9'*64})))
            with self.assertRaises(ValueError):
                d.confirm(self.book, self.out, self.trial.name, deployment=self.deployment)
            path.write_bytes(raw)
        path = self.trial/'events.jsonl'
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b'"seq":1', b'"seq":2'))
        with self.assertRaises(ValueError):
            d.confirm(self.book, self.out, self.trial.name, deployment=self.deployment)
        path.write_bytes(raw)
        d.confirm(self.book, self.out, self.trial.name, deployment=self.deployment)
        self.session.exchange.assert_called_once()
        self.client.assert_called_once()
        self.grader.assert_called_once()
        self.confirm.assert_not_called()

    def test_readonly_account_error_has_no_dispatch_or_claim(self):
        self.session.account.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.attempt()
        self.assertFalse(self.trial.exists())
        self.session.exchange.assert_not_called()
        self.caller['publish'].assert_not_called()
        self.session.account.side_effect = None
        self.assertEqual(self.attempt(), 'D01-B-1')
        self.session.exchange.assert_called_once()

    def test_separate_closure_and_no_resend(self):
        self.assertEqual(self.attempt(), 'D01-B-1')
        self.confirm.assert_called_once_with('123', 'a'*40, self.proof)
        closure = cases._read(self.trial/'closure.json', 65536)
        self.assertEqual(closure['desktop'], self.proof)
        self.assertEqual([r[0] for r in closure['records']], ['launch', 'model'])
        self.assertEqual((self.trial/'job.json').stat().st_mode & 0o777, 0o600)
        self.assertNotIn('synthetic', str(closure))
        self.book.close_reviewed.assert_not_called()
        with self.assertRaises(FileExistsError):
            self.attempt()
        self.session.account.assert_called_once()

    def test_incomplete_cleanup_retains_receipts(self):
        self.confirm.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.attempt()
        self.assertTrue((self.trial/'grade.json').exists())
        self.assertFalse((self.trial/'closure.json').exists())
        self.confirm.side_effect = None
        d.confirm(self.book, self.out, 'D01-B-1')
        self.assertTrue((self.trial/'closure.json').exists())
        self.session.exchange.assert_called_once()

    def test_unapproved_change_keeps_grader_sealed(self):
        self.result['changes'] = [dict(files={'unapproved.py': []})]
        with self.assertRaises(ValueError):
            self.attempt()
        self.judge.assert_not_called()
        self.assertTrue((self.trial/'client.json').exists())
        self.assertFalse((self.trial/'closure.json').exists())

    def test_revoked_before_launch(self):
        self.caller['revoked'] = lambda: True
        with self.assertRaises(ValueError):
            self.attempt()
        self.session.account.assert_not_called()
        self.assertFalse(self.trial.exists())

    def test_substituted_grader_cannot_close(self):
        self.grade['bundle_sha256'] = '9'*64
        with self.assertRaises(ValueError):
            self.attempt()
        self.assertFalse((self.trial/'closure.json').exists())

    def test_unknown_cost_blocks_recovery(self):
        self.book.status.return_value['pending'] = 'unclear'
        with self.assertRaises(ValueError):
            self.attempt()
        self.assertFalse((self.trial/'closure.json').exists())

    def test_changed_grade_blocks_recovery(self):
        self.confirm.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.attempt()
        (self.trial/'grade.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            d.confirm(self.book, self.out, 'D01-B-1')
        self.assertFalse((self.trial/'closure.json').exists())


class DesktopIntegration(unittest.TestCase):
    """Keep service, SQLite meter, decisions, offline close and public verification real."""
    def test_no_edit_without_duplicate_requests(self):
        self.exercise(None)

    def test_local_no_edit_with_genuine_meter_and_independent_replay(self):
        self.exercise(deployment(Path('fixture-only')))

    def exercise(self, local):
        from verify_goal import canonical, object_digest
        from . import cases_assets as assets, close_trial, record, test_service, test_trace_review, test_verify, verify_plan

        def fixture(root):
            f = test_verify.Fixture(root)
            f.m['policy']['max_tokens'] = 10
            if local:
                from .test_record import local_scope
                scope = local_scope(root, local.binding(), f.versions['B'], f.m['policy'])
                f.m['policy'].update(local=scope['local'], scope_sha256=object_digest(scope))
                f.write('local-scope.json', scope)
                public = Path(__file__).resolve().parents[2]/'docs/acceptance/r67-r71/local-consent.json'
                (root/'local-consent.json').write_bytes(public.read_bytes())
            f.m['plan_sha256'] = test_verify.plan_digest(f.m)
            authority = d.parse((f.evidence/'authorization.json').read_bytes())
            authority.update(plan_sha256=f.m['plan_sha256'])
            f.m['authorization_sha256'] = f.write('authorization.json', authority)
            f.save()
            return f

        fx = test_service.Service()
        self.addCleanup(fx.doCleanups)
        with patch.object(test_service, 'Fixture', fixture):
            fx.setUp()
        f, book = fx.f, fx.book
        conf = dict(entry='mu run', model='deepseek-flash', effort='high', requests=70,
                    max_tokens=10, timeout_ms=120000, check_fd=True, collector=True, store=True)
        version = f.versions['B']
        version['config_sha256'] = object_digest(conf)
        initial, deps = {'sample.py': (0o644, b'old')}, {'package': (0o644, b'fixture')}
        calibration = dict(input_sha256=assets.digest(initial), deps_sha256=assets.digest(deps),
                           bundle_sha256=d.sha(b'judge'))
        f.cases['D01'].update(calibration)
        fx.formal()
        if not local:
            f.change('cal-D01', lambda row: row.update(calibration))
        audit = d.verify._audit(f.root)
        (f.root/'summary.json').write_bytes(record._json(audit.report()['summary']))
        cal = audit.checks['cal-D01']
        source = cal['input_sha256']
        release = dict(cal, prompt='Fix the error.', scope='Python sources only.')
        task = release['prompt']+'\n\n'+release['scope']
        body = canonical(test_service.mu_request(task)).encode()
        client, grade, labels = test_trace_review.data([])
        launch, trace = client['launch'], client['trace']
        trace.update(initial_sha256=source, task_sha256=cal['case_sha256'], prompt_sha256=d.sha(task.encode()))
        launch.update(config=conf, manifest_sha256=version['source_sha256'], binary_sha256=version['binary_sha256'],
                      product_sha256=version['product_sha256'], workspace_sha256='a'*64, channel_sha256='b'*64,
                      prompt_sha256=trace['prompt_sha256'], **{k: cal[k] for k in ('input_sha256','deps_sha256','case_sha256')})
        client['delivery']['final_sha256'] = grade['delivery']['final_sha256'] = grade['final_sha256'] = source
        grade['bundle_sha256'] = cal['bundle_sha256']
        for k in ('input_sha256', 'verifier_sha256', 'target_total', 'preserved_total', 'deps_sha256'):
            grade['pins'][k] = cal[k]
            if k in grade['grade']:
                grade['grade'][k] = cal[k]
        grade['attempt_sha256'] = cases._digest(dict(delivery=client['delivery'], changes=[]))
        tls = dict(run='42', tls='TLSv1.3', exchanges=9, transcript_sha256='1'*64,
                   client_sha256='2'*64, server_sha256='3'*64)

        def desktop(folder, run, mode, job, **actions):
            self.assertTrue(actions['admit'](cases._encode(launch)))
            answer = actions['exchange'](1, body)
            self.assertIsInstance(answer, bytes)
            trace['turns'][0].update(input_sha256=d.sha(body), reply_sha256=d.sha(answer))
            self.assertEqual(actions['grader'](cases._encode(client)), b'judge')
            return cases._encode(grade), tls

        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ctx = self.enterContext
        ctx(patch.dict(d.os.environ, clear=True))
        self.release = ctx(patch.object(d.cases_screen, 'client_input', return_value=(release, assets.pack_client(initial, deps))))
        ctx(patch.object(d.cases_screen, 'trial_grader_input', return_value=(cal, b'judge')))
        if local:
            ctx(patch('r67_r71.local_products.load', return_value={'mu': b'test'}))
            ctx(patch.object(local_platform, 'client_manifest', return_value=version['source_sha256']))
            def trial(folder, job, callbacks, *, local, native, installed, product):
                self.assertEqual(product, version)
                self.assertEqual(installed, {'mu': b'test'})
                self.assertIsNone(native)
                self.assertTrue(callbacks.admit(cases._encode(launch)))
                status, answer = callbacks.exchange(1, body)
                self.assertEqual(status, 200)
                trace['turns'][0].update(input_sha256=d.sha(body), reply_sha256=d.sha(answer))
                return client
            ctx(patch.object(trial_runner, 'trial', side_effect=trial))
            ctx(patch.object(trial_runner, 'grade', return_value=grade))
            ctx(patch.object(d.hosted, 'connect', side_effect=AssertionError('wrong platform')))
            ctx(patch.object(d.hosted, 'confirm', side_effect=AssertionError('wrong platform')))
        else:
            ctx(patch.object(d.hosted, 'connect', return_value=nullcontext((tmp, '42', 'c'*40))))
            ctx(patch.object(d.hosted, 'confirm'))
            ctx(patch.object(d.link, 'desktop', desktop))
        observed = {k: fx.policy[k] for k in ('model', 'api_model', 'effort', 'rates', 'reserve_rates')}
        observed.update(checked_ms=f.now, expires_ms=f.now+100)
        name = d.run(book, 'D01/B', 1, public=None if local else tmp, publish=None if local else Mock(),
                     deployment=local, vault=f.vault,
                     private_root=tmp, attempts=tmp, manifest=version['source_sha256'],
                     executor=version['executor_sha256'], key=fx.key, observed=observed, revoked=fx.revoked)
        self.assertEqual(book.status()['open'], ('D01/B', 1))
        options = dict(relevance=labels, terminal='completed', interventions=0, book=book)
        if local:
            path = tmp/name/'closure.json'
            raw = path.read_bytes()
            for key in ('client_poweroff_ms', 'grader_poweroff_ms', 'transcript_sha256'):
                closure = d.parse(raw)
                closure['desktop'][key] = 1
                path.write_bytes(cases._encode(closure))
                with self.assertRaises(ValueError):
                    close_trial.close(f.root, tmp, name, **options)
                self.assertEqual(book.status()['open'], ('D01/B', 1))
            path.write_bytes(cases._encode(dict(d.parse(raw), desktop=tls, runner=tls)))
            with self.assertRaisesRegex(ValueError, 'trial review'):
                close_trial.close(f.root, tmp, name, **options)
            path.write_bytes(raw)
            for original in ('runner.json', 'intent.json', 'grading.json', 'received.json', 'events.jsonl'):
                saved = tmp/name/original
                contents = saved.read_bytes()
                saved.write_bytes(contents+b' ')
                with self.assertRaisesRegex(ValueError, 'private receipts'):
                    close_trial.close(f.root, tmp, name, **options)
                saved.write_bytes(contents)
        first = close_trial.close(f.root, tmp, name, **options)
        self.assertEqual(first, close_trial.close(f.root, tmp, name, **options))
        self.assertFalse(first['attempt']['success'])
        self.assertEqual((fx.post.call_count, book.audit()['charged']), (2, 24))
        self.assertEqual(d.verify.verify(f.root)['summary']['valid'], 1)
