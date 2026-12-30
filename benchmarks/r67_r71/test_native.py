"""Offline native session and evidence tests. No CLI binary, shell, model, network or privileged calls."""
from contextlib import contextmanager, nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'benchmarks'), str(ROOT/'app/runtime')]
import check_execution
from r67_r71 import native_control as control, native_console as console, native_guest as guest
from r67_r71 import native_image as image, native_runner as runner, native_view as view
from r67_r71 import native_trial as trial, trial_console
from goal.test_cli_request import pi, codex, wire
import cli_http
import codex_job
import codex_session
import pi_job
import pi_session


def packet(name):
    if name == 'pi':
        data = pi()
        data['messages'][-1]['content'] = control.TASK.decode()
    else:
        data = codex()
        data['input'][-1]['content'] = control.TASK.decode()
        data['tools'].append(dict(type='custom', name='apply_patch', description='patch'))
    return data


def pi_event(key, name, args):
    return wire(dict(type='tool_call', toolCallId=key, toolName=name, input=args))


def hook(key, name, args, result=None):
    data = dict(hook_event_name='PreToolUse', session_id='test', turn_id='t', cwd='/src',
                model='deepseek-flash', tool_use_id=key, tool_target_is_remote=False,
                tool_name='apply_patch' if name == 'apply_patch' else 'Bash',
                tool_input=dict(command=args['input' if name == 'apply_patch' else 'cmd']))
    if result is not None:
        data.update(hook_event_name='PostToolUse', tool_response=result)
    return wire(data)


class Native(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name).resolve()
        self.work.joinpath('value').write_text('initial\n')

    def setup_client(self, client, scenario='repair', *, requests=70, record=False):
        self.view = SimpleNamespace(client=client, work=self.work, seal=Mock(), check_namespace=nullcontext)
        self.view.command_view = Mock(side_effect=lambda snapshot: nullcontext())
        self.fake = control.Control(client, scenario)
        if record:
            self.console = trial.Recorder(client, control.TASK, self.fake, self.work, check_execution.freeze(self.work),
                                          max_tokens=4096, requests=requests)
        else:
            self.console = console.Console(client, control.TASK, self.fake.exchange, self.fake.authorize,
                                           max_tokens=4096, requests=requests)
        self.project = guest.Project(self.view, self.console, time.monotonic()+30, 120000)
        self.session = (pi_session.Pi(self.project, self.project) if client == 'pi'
                        else codex_session.Codex(self.project, self.project, lambda script: self.project.expect(script, Mock())))
        self.packet = packet(client)
        self.session.post(wire(self.packet))

    def action(self, seq, output, exit_code, *, deny=False, alter=False):
        name, args = self.fake.proposed[-1]
        key = 'call_'+str(seq)
        if self.view.client == 'pi':
            def operation(kind, **fields):
                return self.session.handle(wire(dict(type=kind, id=key, **fields)))
            decision = self.session.handle(pi_event(key, name, args))
            self.assertEqual(decision['mode'] == 'deny', deny)
            if not deny:
                if name == 'edit':
                    def edit(work, op, path, content, timeout):
                        self.assertEqual((op, path), ('writeFile', 'value'))
                        work.joinpath(path).write_text(content)
                        return dict(ok=True)
                    with patch.object(guest, '_literal', return_value=dict(data='aW5pdGlhbAo=')):
                        operation('readFile')
                    with patch.object(guest, '_literal', side_effect=edit):
                        operation('writeFile', content=args['edits'][0]['newText']+'\n')
                else:
                    self.assertEqual(operation('exec')['status'], exit_code)
            operation('observed', content=[output], error=deny or bool(exit_code))
            call = dict(type='function', id=key, function=dict(name=name, arguments=json.dumps(args)))
            self.packet['messages'].extend([dict(role='assistant', content=None, tool_calls=[call]),
                                             dict(role='tool', tool_call_id=key, content=output+('!' if alter else ''))])
        else:
            self.assertEqual(self.session.hook(hook(key, name, args)), not deny)
            custom = name == 'apply_patch'
            if not deny:
                if custom:
                    self.work.joinpath('value').write_text(args['input'].split('\n+')[1].splitlines()[0]+'\n')
                else:
                    self.assertEqual(self.session.shell(args['cmd']), (exit_code, output.encode()))
                self.session.hook(hook(key, name, args, output))
                if not custom:
                    output = f'Wall time: 0.0102 seconds\nProcess exited with code {exit_code}\nOutput:\n'+output
            else:
                output = 'Command blocked by PreToolUse hook: '+output
            kind = 'custom_tool_call' if custom else 'function_call'
            arguments = args if custom else dict(arguments=json.dumps(args))
            self.packet['input'].extend([dict(type=kind, name=name, call_id=key, **arguments),
                                         dict(type=kind+'_output', call_id=key, output=output+('!' if alter else ''))])
        self.session.post(wire(self.packet))

    def repair(self, client, token):
        self.setup_client(client, record=True)
        first = 'VALUE-'+token*24+'\n'
        checks = [nullcontext((9, first.encode(), b'')), nullcontext((0, b'VERIFIED\n', b''))]
        with patch.object(check_execution, 'isolated', side_effect=checks) as isolated:
            self.action(1, first, 9)
            self.action(2, 'updated', None)
            self.action(3, 'VERIFIED\n', 0)
        self.assertEqual(isolated.call_count, 2)
        self.assertEqual(self.work.joinpath('value').read_text(), first)
        for call in isolated.call_args_list:
            self.assertEqual(call.args[1:3], ('.', control.SCRIPT))
        self.assertNotEqual(isolated.call_args_list[0].args[0].digest, isolated.call_args_list[1].args[0].digest)
        job = pi_job if client == 'pi' else codex_job
        report = job.terminal(self.session, 4, 0, False, 70)
        self.console.finish(self.session, report)
        self.assertEqual(report['counts'], [4, 3, 0])
        self.assertEqual([row['request'] for row in report['votes']], [2, 4, 6])
        self.assertEqual([row['mode'] for row in report['votes']], ['execute', 'write', 'execute'])
        for seq, (vote, (name, args)) in enumerate(zip(report['votes'], self.fake.proposed, strict=True), 1):
            self.assertEqual(vote['call_sha256'], guest._sha(f'call_{seq}'.encode()))
            expected = args['input'] if name == 'apply_patch' else console.v.canonical(args)
            self.assertEqual(vote['arguments_sha256'], guest._sha(expected.encode()))
        self.assertTrue(all('observed_sha256' in row for row in report['votes']))
        self.assertNotIn(first.strip(), json.dumps(report))
        changes, = self.console.changes.rows
        self.assertEqual(changes['request'], 4)
        self.assertEqual(set(changes['files']), {'value'})
        self.assertEqual(changes['after_sha256'], check_execution.freeze(self.work).digest)
        self.assertEqual([x['request'] for x in self.console.observations], [2, 4, 6])
        self.assertIn(first, self.console.observations[0]['output'])
        self.assertIn('VERIFIED', self.console.observations[-1]['output'])
        with self.assertRaises(ValueError):
            self.console.finish(self.session, report)

    def test_pi_uses_failed_observation_before_literal_edit(self):
        self.repair('pi', 'a')
        self.view.seal.assert_not_called()

    def test_codex_custom_patch_requires_complete_pre_post_window(self):
        self.repair('codex', 'b')
        self.assertEqual([c.args for c in self.view.seal.call_args_list], [(False,), (True,)])
        self.assertEqual(self.view.command_view.call_count, 2)

    def test_original_snapshot_never_gains_metadata_or_command_files(self):
        original = check_execution.freeze(self.work)
        with tempfile.TemporaryDirectory() as tmp, patch.object(view.os, 'chown'):
            clone = Path(tmp).resolve()/'clone'
            view._mirror(clone, original, 1004)
            self.assertEqual({p.name for p in clone.iterdir()}, {'value', *view.PROTECTED})
            self.assertTrue(all(not list((clone/p).iterdir()) for p in view.PROTECTED))
            self.assertEqual((clone/'value').read_bytes(), b'initial\n')
            self.assertEqual(check_execution.freeze(self.work), original)
            (self.work/'.agents').write_text('keep')
            with self.assertRaises(ValueError):
                view._mirror(clone.parent/'other', check_execution.freeze(self.work), 1004)
            self.assertEqual((self.work/'.agents').read_text(), 'keep')

    def test_two_foreground_commands_share_one_sealed_view_then_restore(self):
        self.setup_client('codex')
        seen = []
        @contextmanager
        def scoped(snapshot):
            seen.append(snapshot)
            yield
            seen.append('restored')
        self.view.command_view = scoped
        self.project.expect('first', Mock())
        self.project.expect('other', Mock())
        with self.assertRaises(ValueError):
            self.project.begin_patch('*** Begin Patch\n*** Add File: demo\n+demo\n*** End Patch')
        with patch.object(check_execution, 'isolated', side_effect=lambda *a: nullcontext((0, b'ok', b''))) as run:
            self.project.run('other', 120000, delivery=False)
            self.assertEqual(seen, [self.project.snapshot])
            self.project.run('first', 120000, delivery=False)
            self.assertEqual(seen, [self.project.snapshot, 'restored'])
            self.assertTrue(all(c.args[0] is self.project.snapshot for c in run.call_args_list))
            with self.assertRaises(ValueError):
                self.project.run('first', 120000, delivery=False)
            self.assertEqual(run.call_count, 2)

    def test_shell_view_is_sealed_before_publication_and_detaches_on_error(self):
        target = view.View(self.work, 'codex')
        target.original = 10
        for failure in (True, False):
            events = []

            def mount(name, *args):
                events.append((name, *args))
                if name == 'mount' and failure and args[3] & view.REMOUNT:
                    raise OSError('test')

            with (patch.object(view, 'require_guest'), patch.object(view, '_mirror'),
                  patch.object(view, '_call', side_effect=mount), patch.object(view.os.path, 'samefile', return_value=True),
                  patch.object(view.os, 'statvfs', return_value=SimpleNamespace(f_flag=view.os.ST_RDONLY))):
                with self.assertRaises(OSError):
                    with target.command_view(None):
                        self.assertFalse(failure)
                        raise OSError('interrupted')
            private = events[0][1]
            self.assertNotEqual(private, b'/src')
            self.assertEqual(events[0][2], private)
            self.assertEqual(events[1][2], private)
            self.assertTrue(events[1][4] & view.RDONLY)
            if not failure:
                self.assertEqual(events[2], ('mount', private, b'/src', None, view.MOVE, None))
            self.assertEqual(events[-1], ('umount2', private if failure else b'/src', 2))

    def test_codex_command_cannot_become_a_patch_approval(self):
        diff = '*** Begin Patch\n*** Update File: value\n@@\n-initial\n+new\n*** End Patch\n'
        command = "apply_patch <<'PATCH'\n"+diff+'PATCH'
        with patch.object(control, 'SCRIPT', command):
            self.setup_client('codex')
        self.console.authorize = Mock(return_value=True)
        with self.assertRaises(ValueError):
            self.session.hook(hook('call_1', 'apply_patch', dict(input=diff)))
        self.console.authorize.assert_not_called()
        self.view.seal.assert_not_called()
        self.assertEqual(self.work.joinpath('value').read_text(), 'initial\n')

    def test_changed_result_blocks_next_dispatch(self):
        for name in ('pi', 'codex'):
            self.setup_client(name)
            value = 'VALUE-'+'c'*24
            with patch.object(check_execution, 'isolated', return_value=nullcontext((9, value.encode(), b''))):
                with self.assertRaises(ValueError):
                    self.action(1, value, 9, alter=True)
            self.assertEqual(len(self.fake.received), 1)

    def test_explicit_denial_has_no_execution_but_feedback(self):
        for name in ('pi', 'codex'):
            self.setup_client(name, 'deny')
            with patch.object(check_execution, 'isolated') as isolated:
                self.action(1, 'permission denied', None, deny=True)
                isolated.assert_not_called()
                self.view.command_view.assert_not_called()
            self.assertEqual(len(self.fake.received), 2)
            self.assertEqual(self.console.votes[0]['mode'], 'deny')

    def test_one_request_budget_blocks_next_exchange_and_retry(self):
        for name in ('pi', 'codex'):
            self.setup_client(name, 'budget', requests=1)
            with patch.object(check_execution, 'isolated', return_value=nullcontext((9, b'test', b''))):
                with self.assertRaises(ValueError):
                    self.action(1, 'test', 9)
            with self.assertRaises(ValueError):
                self.console.post(wire(self.packet), {})
            self.assertEqual(len(self.fake.received), 1)
            stream = Mock()
            endpoint = cli_http.Control(name, stream, 1)
            endpoint.exchange(b'initial')
            with self.assertRaises(OverflowError):
                endpoint.exchange(b'again')
            self.assertTrue(endpoint.blocked)
            stream.send.assert_called_once_with(b'initial')

    def test_mismatched_approval_script_or_task_cannot_dispatch(self):
        self.setup_client('pi')
        with self.assertRaises(ValueError):
            self.session.handle(pi_event('call_1', 'bash', dict(command='different')))
        self.assertEqual(self.console.votes, [])
        for client in ('pi', 'codex'):
            exchange = Mock()
            c = console.Console(client, b'other', exchange, Mock(), max_tokens=4096)
            with self.assertRaises(ValueError):
                c.post(wire(packet(client)), {})
            exchange.assert_not_called()

    def test_missing_codex_patch_and_different_model_or_effort_fail_before_meter(self):
        for name, changes in [('codex', dict(tools=codex()['tools'])), ('codex', dict(model='other')),
                              ('pi', dict(reasoning_effort='low')), ('pi', dict(max_completion_tokens=999))]:
            exchange = Mock()
            c = console.Console(name, control.TASK, exchange, Mock(), max_tokens=4096)
            with self.assertRaises(ValueError):
                c.post(wire(dict(packet(name), **changes)), {})
            exchange.assert_not_called()

    def test_approval_drift_and_isolation_failure_do_not_fall_back(self):
        self.setup_client('pi')
        def stale(*args):
            self.work.joinpath('value').write_text('drift')
            return True
        self.console.authorize = stale
        with self.assertRaises(ValueError):
            self.session.handle(pi_event('call_1', *self.fake.proposed[0]))
        self.setup_client('pi')
        self.session.handle(pi_event('call_1', *self.fake.proposed[0]))
        with patch.object(check_execution, 'isolated', side_effect=TimeoutError) as isolated:
            with self.assertRaises(TimeoutError):
                self.session.handle(wire(dict(type='exec', id='call_1')))
            with self.assertRaises(ValueError):
                self.session.handle(wire(dict(type='exec', id='call_1')))
            isolated.assert_called_once()

    def test_incomplete_patch_and_unrelated_changes_fail_closed(self):
        self.setup_client('codex')
        self.project.begin_patch('*** Begin Patch\n*** Update File: value\n@@\n-initial\n+x\n*** End Patch')
        with self.assertRaises(ValueError):
            self.project.revision()
        self.work.joinpath('other').write_text('unexpected')
        with self.assertRaises(ValueError):
            self.project.finish_patch()
        self.view.seal.assert_called_with(True)

    def test_host_is_rejected_before_client_or_shell_start(self):
        with patch.object(guest.subprocess, 'Popen') as proc:
            with self.assertRaises((SystemExit, ValueError)):
                guest.run('pi', self.work, b'project', None, time.monotonic()+2, admit=Mock())
            proc.assert_not_called()


class Packaging(unittest.TestCase):
    def test_synthetic_guest_uses_formal_limits_except_for_budget_control(self):
        class Captured(Exception):
            pass

        def inspect(name, work, task, console, deadline, *, admit, timeout_ms=120000):
            self.assertEqual((console.requests, console.max_tokens, timeout_ms),
                             (1 if scenario == 'budget' else 70, 65536, 120000))
            launch = dict(version=dict(entry=name), task_sha256=guest._sha(task),
                          initial_sha256=check_execution.freeze(work).digest,
                          requests=console.requests, max_tokens=console.max_tokens, timeout_ms=timeout_ms)
            self.assertTrue(admit(launch))
            self.assertFalse(admit(dict(launch, max_tokens=8192)))
            self.assertFalse(admit(dict(launch, timeout_ms=119999)))
            raise Captured

        with (patch('supervisor.require_guest'), patch.object(guest, 'run', side_effect=inspect),
              patch.object(tempfile, 'tempdir', str(Path(tempfile.gettempdir()).resolve()))):
            for client in ('pi', 'codex'):
                for scenario in ('repair', 'deny', 'budget'):
                    with self.subTest(client=client, scenario=scenario), self.assertRaises(Captured):
                        control.control(client, scenario)

    def test_codex_catalog_matches_original_instructions_and_fail_closed(self):
        original = b'synthetic instructions\n'
        with patch.object(image, 'PROMPT', (b'synthetic', len(original), guest._sha(original))):
            with self.assertRaises(ValueError):
                image._catalog(original[:-1])
            with self.assertRaises(ValueError):
                image._catalog(b'no template')
            model, = json.loads(image._catalog(b'synthetic wrong\0'+original+b'trailing'))['models']
        self.assertEqual(model['model_messages'], dict(instructions_template=original.decode()))
        self.assertEqual((model['apply_patch_tool_type'], model['slug'], model['shell_type']),
                         ('freeform', 'deepseek-flash', 'unified_exec'))

    def test_official_catalog_is_the_only_codex_setting_change(self):
        url = 'http://127.0.0.1:10000'
        hooks = ROOT/'benchmarks/clients/codex_hooks.json'
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(subprocess, 'check_output', return_value='codex-cli 0.180.0')):
            home = Path(folder)
            env, _, _ = codex_job.command(home, url, control.TASK, hooks.read_bytes())
            settings = home/'config.toml'
            original = settings.read_text()
            hook = Mock()
            hook.lstat.return_value = SimpleNamespace(st_uid=0, st_mode=0o100444, st_size=hooks.stat().st_size)
            hook.read_bytes.return_value = hooks.read_bytes()
            with patch.object(guest, 'Path', return_value=hook):
                actual, cmd, _ = guest._command('codex', home, url, control.TASK, None, 4096)
            self.assertEqual(env, actual)
            self.assertEqual(cmd[-4:], ['--sandbox', 'workspace-write', '--', control.TASK.decode()])
            self.assertEqual(settings.read_text(), 'model_catalog_json = "/r71/catalog.json"\n'+original)

    def test_formal_launch_is_bound_to_a_fresh_workspace(self):
        initial = SimpleNamespace(digest='0'*64, identity=(1, 2), stamps=[])
        job = dict(task='demo', case_sha256='b'*64, deps_sha256='c'*64,
                   input_sha256=initial.digest, requests=70, max_tokens=8192)
        version = dict(entry='pi', adapter_sha256='d'*64, binary_sha256='e'*64)
        launch = dict(initial_sha256=initial.digest, task_sha256=guest._sha(b'demo'), requests=70,
                      max_tokens=8192, timeout_ms=120000, version=version)
        with patch.object(guest, '_binary', return_value='a'*64):
            a, b = (trial.admission(job, initial, launch) for _ in range(2))
            self.assertNotEqual(a['workspace_sha256'], b['workspace_sha256'])
            self.assertNotEqual(a['channel_sha256'], b['channel_sha256'])
            self.assertEqual(a['version'], b['version'])
            self.assertEqual(a['binary_sha256'], version['binary_sha256'])
            with self.assertRaises(ValueError):
                trial.admission(job, initial, dict(launch, requests=71))

    def test_public_diagnostic_omits_private_exception_and_callback_data(self):
        out = StringIO()
        with redirect_stdout(out):
            try:
                raise PermissionError(13, 'private message', '/unknown')
            except OSError as error:
                control._diagnose(error)
            control._shell_failure(wire(dict(tool_response='bwrap: private read-only file system /src/unknown')))
            control._shell_failure(wire(dict(tool_response='unavailable R71 operation 28 22')))
            raw = out.getvalue().encode()+b'R71 STEP hooks\nR71 SHELL private\nR71 STEP private\nR71 START repair\n'
            with self.assertRaises(ValueError):
                runner.receipts(raw, 1, {})
        self.assertIn('R71 ERROR PermissionError 13', out.getvalue())
        self.assertIn('R71 STEP hooks', out.getvalue())
        for label in ('SHELL bwrap', 'SHELL readonly', 'SHELL workspace', 'HELPER 28 22'):
            self.assertEqual(out.getvalue().count('R71 '+label), 2)
        self.assertNotIn('private', out.getvalue())
        self.assertNotIn('/unknown', out.getvalue())

    def test_trial_diagnostic_uses_only_trusted_frame_locations(self):
        private = SimpleNamespace(tb_frame=SimpleNamespace(f_code=SimpleNamespace(co_filename='/src/private.py')),
                                  tb_lineno=15, tb_next=None)
        valid = SimpleNamespace(tb_frame=SimpleNamespace(f_code=SimpleNamespace(
            co_filename='/r71/clients/codex_session.py')), tb_lineno=118, tb_next=private)
        out = StringIO()
        with redirect_stdout(out):
            trial._locations(SimpleNamespace(__traceback__=valid))
        self.assertEqual(out.getvalue(), '  File "/r71/clients/codex_session.py", line 118\n')

    def test_isolated_image_imports_without_the_repository(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)
            for dest, source, _ in image.assets('codex'):
                path = tree/dest
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(source.read_bytes())
            for name, (_, data) in runner.sources().items():
                path = tree/'src'/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            code = """import sys
sys.path[:0] = [sys.argv[1]+'/r71', sys.argv[1]+'/src/app/runtime']
import supervisor, check_execution, check_delivery
from r67_r71 import native_console, native_guest, native_control
import codex_session, codex_bridge, codex_job, codex_patch, codex_feedback
import pi_bridge, pi_job, pi_files, pi_session
"""
            subprocess.run([sys.executable, '-IBS', '-c', code, folder], cwd=folder, check=True)
            for name in (*trial_console.SOURCES, 'benchmarks/r67_r71/native_trial.py', 'app/runtime/check_launch.py'):
                path = tree/'src'/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT/name).read_bytes())
            code = """import sys
sys.path[:0] = [sys.argv[1]+p for p in ('/src/app/runtime', '/r71', '/src/benchmarks')]
from r67_r71 import native_trial
assert native_trial.native_guest.ADAPTER.name == 'r71'
"""
            subprocess.run([sys.executable, '-IBS', '-c', code, folder], cwd=folder, check=True)

    def test_single_client_only_and_no_private_artifacts(self):
        def packages(cache, image, *, arch):
            self.assertEqual(arch, 'x86_64')
            for name in ('clients/codex/bin/codex', 'clients/bin/node', 'clients/pi/dist/bundle/cli.js'):
                image.add(name, 0o100755, b'demo')
            return 'b'*64
        for name in ('codex', 'pi'):
            target = {}
            archive = SimpleNamespace(seen=target.keys(), add=lambda p, m, data: target.update({p: data}))
            with (patch.object(image.preflight, 'packages', side_effect=packages),
                  patch.object(image, 'PROMPT', (b'demo', 4, guest._sha(b'demo')))):
                pin = image.install(archive, None, name)
            self.assertEqual(json.loads(target['r71/identity.json']), pin)
            self.assertEqual('clients/bin/node' in target, name == 'pi')
            self.assertEqual('clients/codex/bin/codex' in target, name == 'codex')
            self.assertEqual('etc/codex/hooks.json' in target, name == 'codex')
            self.assertEqual('r71/catalog.json' in target, name == 'codex')
            self.assertFalse(any('ledger' in p or 'acceptance' in p or 'cases' in p for p in target))
            for path, src in target.items():
                if path.endswith('.py') or path in ('proof-shell', 'codex-hook'):
                    compile(src, path, 'exec')
        self.assertEqual(len(runner.sources()), 6)

    @staticmethod
    def transcript(client):
        pin = dict(entry=client, source_sha256='a'*64, release=image.RELEASE[client], adapter_sha256='b'*64)
        version = dict(pin, binary_sha256='c'*64, config_sha256='d'*64)
        if client == 'pi':
            version['node_sha256'] = '0'*64
        raw = b''
        for name, counts in [('repair', [4, 3, 0]), ('deny', [2, 0, 1]), ('budget', [1, 1, 0])]:
            row = dict(scenario=name, counts=counts, blocked=name == 'budget', release=version,
                       initial_sha256='e'*64, final_sha256='e'*64)
            if name == 'repair':
                row.update(before=9, after=0, final_sha256='f'*64, patch_sha256='a'*64)
            raw += b'R71 RESULT '+wire(row)+b'\n'
        end = b'populated 0\nfrozen 0\nGUEST_EXIT=0\n'
        return pin, raw, end

    def test_runner_requires_clean_exit_and_all_controls(self):
        pin, raw, end = self.transcript('codex')
        self.assertTrue(runner.receipts(raw+end, 0, pin)['cleaned'])
        for damaged in (raw, end, raw+raw+end, (raw+end).replace(b'"blocked":true', b'"blocked":false')):
            with self.assertRaises(ValueError):
                runner.receipts(damaged, 0, pin)

    def test_controls_and_formal_guest_must_share_native_identity(self):
        for client in ('pi', 'codex'):
            pin, raw, end = self.transcript(client)
            controls = dict(runner.receipts(raw+end, 0, pin), image_sha256='1'*64, runtime_sha256='2'*64)
            manifest = '3'*64
            initial = SimpleNamespace(digest='4'*64, identity=(1, 2), stamps=[])
            job = dict(task='demo', case_sha256='5'*64, deps_sha256='6'*64,
                       input_sha256=initial.digest, requests=70, max_tokens=65536)
            launch = dict(initial_sha256=initial.digest, task_sha256=guest._sha(b'demo'), requests=70,
                          max_tokens=65536, timeout_ms=120000, version=controls['controls'][0]['release'])
            with patch.object(guest, '_binary', return_value=manifest):
                admission = trial.admission(job, initial, launch)
            demo = {k: admission[k] for k in ('binary_sha256', 'product_sha256', 'manifest_sha256',
                                               'config', 'version')}

            def verify(result=controls, receipt=demo, expected=manifest, cleaned=True):
                return runner.verify_trial(client, result, receipt, manifest_sha256=expected, trial_cleaned=cleaned)

            self.assertEqual(verify(), demo['version'])
            for key in demo['version']:
                with self.subTest(client=client, changed=key), self.assertRaises(ValueError):
                    verify(receipt=dict(demo, version=dict(demo['version'], **{key: '7'*64})))
            for key in ('binary_sha256', 'product_sha256', 'manifest_sha256'):
                with self.assertRaises(ValueError):
                    verify(receipt=dict(demo, **{key: '8'*64}))
            for key, value in (('requests', 1), ('max_tokens', 8192), ('timeout_ms', 119999)):
                with self.assertRaises(ValueError):
                    verify(receipt=dict(demo, config=dict(demo['config'], **{key: value})))
            with self.assertRaises(ValueError):
                verify(expected='9'*64)
            with self.assertRaises(ValueError):
                verify(cleaned=False)
            with self.assertRaises(ValueError):
                verify(result=dict(controls, cleaned=False))
            with self.assertRaises(ValueError):
                verify(result=dict(controls, controls=controls['controls'][:-1]))
            with self.assertRaises(ValueError):
                verify(result=dict(controls, controls=[*controls['controls'][:2],
                                                       dict(controls['controls'][2], blocked=False)]))
