"""Temporary local Git trees only. All remote operations are test doubles."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from . import prepare_hosted as prepare


def _local(repo, *args):
    if args[0] in ('push', 'fetch', 'pull', 'ls-remote'):
        raise AssertionError('remote access forbidden in this test')
    return prepare._git(repo, *args)


def _commit(repo):
    _local(repo, 'add', '--all')
    _local(repo, 'commit', '-m', 'Synthetic local state')
    return _local(repo, 'rev-parse', 'HEAD').strip().decode()


def _fixture(folder, name, content):
    path = folder/name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


class Prepare(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.pub = base/'local', base/'public'
        for path in (self.root, self.pub):
            path.mkdir()
            _local(path, 'init', '--initial-branch=fixture')
            _local(path, 'config', 'user.email', 'fixture@example.invalid')
            _local(path, 'config', 'user.name', 'Local fixture')
            _local(path, 'config', 'commit.gpgSign', 'false')
            _fixture(path, 'app/tool.c', b'product')
            _fixture(path, 'app/runtime/worker', b'runtime')
            _fixture(path, 'tools', b'building')
        source = _commit(self.pub)
        for path in ('trial', 'grader', 'calibration', 'benchmarks/r67_r71/native_trial.py'):
            _fixture(self.pub/'r67', path, path.encode())
            _fixture(self.root, path, path.encode())
        _commit(self.root)
        self.template = (f'github.event.before == {prepare.BEFORE}\nref: {source}\n'.encode()+
                         prepare._command('calibrate', prepare.FIRST_PIN, 1))
        _fixture(self.pub, prepare.FLOW, self.template)
        self.initial = _commit(self.pub)
        _local(self.pub, 'checkout', '--detach')
        _local(self.pub, 'remote', 'add', 'origin', 'git@github.com:'+prepare.REPOSITORY+'.git')
        self.track()
        overlay = _local(self.pub, 'rev-parse', 'HEAD:r67').strip().decode()
        self.enterContext(patch.multiple(prepare, ROOT=self.root, TEMPLATE=self.initial, SOURCE=source,
                                         OVERLAY=overlay, PRODUCT=('app',), TOOLS=('tools',)))
        self.enterContext(patch.object(prepare.native_image, 'assets', return_value=[]))
        self.enterContext(patch.object(prepare.trial_console, 'SOURCES', ('trial',)))
        self.enterContext(patch.object(prepare.trial_runner, 'GRADER', ('grader',)))
        self.enterContext(patch.object(prepare.calibration, 'SOURCES', ('calibration',)))
        self.send = self.enterContext(patch.object(prepare, '_submit', side_effect=lambda *a: self.track()))

    def track(self):
        _local(self.pub, 'update-ref', 'refs/remotes/origin/'+prepare.BRANCH, 'HEAD')

    def reject(self, mode='mu', pin='a'*64, count=1):
        before = _local(self.pub, 'rev-parse', 'HEAD')
        requests = self.send.call_count
        with self.assertRaises(ValueError):
            prepare.publish(self.pub, mode, pin, count)
        self.assertEqual(self.send.call_count, requests)
        self.assertEqual(_local(self.pub, 'rev-parse', 'HEAD'), before)

    def test_all_roles_measure_the_actual_guest_file_set(self):
        def manifest(*names):
            files = {name: (0o100644, (self.root/name).read_bytes()) for name in names}
            return sha256(prepare.trial_runner.matrix.canonical(prepare.trial_runner.inventory(files))).hexdigest()

        client = manifest('app/runtime/worker', 'trial', 'benchmarks/r67_r71/native_trial.py')
        expected = dict(mu=manifest('app/tool.c', 'app/runtime/worker', 'trial'), pi=client, codex=client,
                        calibrate=manifest('calibration'))
        for mode, digest in expected.items():
            info = prepare.preflight(self.pub, mode)
            self.assertEqual(info['manifest_sha256'], digest)
            self.assertEqual(info['grader_sha256'], manifest('grader'))
            if mode in prepare.ADAPTERS:
                self.assertEqual(info['executor_sha256'], prepare._digest([digest, prepare.ADAPTERS[mode]]))
            with self.assertRaises(ValueError):
                prepare.preflight(self.pub, mode, adapter_sha256='a'*64)
        self.send.assert_not_called()

    def test_only_workflow_arguments_may_change_across_a_chain(self):
        previous = self.initial
        for index, mode in enumerate(prepare.MODES):
            count = 36 if mode == 'calibrate' else 1
            pin = f'{index+1:064x}'
            commit = prepare.publish(self.pub, mode, pin, count)
            self.send.assert_called_with(self.pub, previous, commit, None)
            self.assertEqual(_local(self.pub, 'diff', '--name-only', previous, commit), (prepare.FLOW+'\n').encode())
            self.assertEqual((self.pub/prepare.FLOW).read_bytes(),
                             prepare._workflow(self.template, previous, mode, pin, count))
            self.assertEqual(prepare.preflight(self.pub, mode)['head'], commit)
            previous = commit
        self.reject(pin=f'{1:064x}')

    def test_no_extra_parameters_or_other_jobs(self):
        for mode, count in (('mu', True), ('pi', 2), ('codex', 0), ('calibrate', 37), ('shell', 1)):
            self.reject(mode, count=count)
        for pin in ('x'*64, '0'*63, '1'*64+'\n', 'a'*64+' extra', prepare.FIRST_PIN):
            self.reject(pin=pin)

    def test_public_worktree_must_be_clean_detached_and_exclusively_targeted(self):
        (self.pub/'scratch').write_bytes(b'private')
        self.reject()
        (self.pub/'scratch').unlink()
        _local(self.pub, 'checkout', 'fixture')
        self.reject()
        _local(self.pub, 'checkout', '--detach')
        _local(self.pub, 'remote', 'set-url', '--push', 'origin', 'https://example.invalid/other')
        self.reject()

    def test_unpublished_attempt_cannot_be_retried(self):
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            prepare.publish(self.pub, 'mu', 'a'*64, 1)
        self.reject(pin='b'*64)

    def test_unrelated_workflow_change_rejected_even_if_later_reverted(self):
        flow = self.pub/prepare.FLOW
        flow.write_bytes(self.template+b'\nextra')
        first = _commit(self.pub)
        flow.write_bytes(prepare._workflow(self.template, first, 'calibrate', 'b'*64, 2))
        _commit(self.pub)
        self.track()
        self.reject()

    def test_extra_committed_file_and_aliased_source_are_rejected(self):
        _fixture(self.pub, 'r67/extra', b'private')
        _commit(self.pub)
        self.track()
        self.reject()

    def test_uncommitted_changed_or_committed_product_never_published(self):
        product = self.root/'app/tool.c'
        product.write_bytes(b'drift')
        self.reject()
        product.unlink()
        product.symlink_to('runtime/worker')
        self.reject()
        product.unlink()
        product.write_bytes(b'product')
        _fixture(self.root, 'app/new', b'not approved')
        _commit(self.root)
        self.reject()

    def test_private_notes_outside_approved_paths_do_not_enter_inventory(self):
        previous = prepare.preflight(self.pub, 'mu')
        _fixture(self.root, 'notes', b'private')
        _commit(self.root)
        self.assertEqual(previous, prepare.preflight(self.pub, 'mu'))
        self.assertNotIn('notes', prepare._inputs(self.pub))


class Submission(unittest.TestCase):
    def test_only_frozen_ref_and_verified_parent(self):
        before, commit = 'b'*40, 'c'*40
        target = 'refs/heads/bench/r34-controls-01'
        with patch.object(prepare, '_git') as git:
            git.return_value = b'other'
            with self.assertRaises(ValueError):
                prepare._submit('.', before, commit)
            self.assertEqual(git.call_count, 1)
            git.reset_mock()
            git.return_value = f'{before}\t{target}\n'.encode()
            prepare._submit('.', before, commit)
            self.assertEqual(git.call_args_list, [
                call('.', 'ls-remote', '--exit-code', '--refs', 'origin', target),
                call('.', 'push', '--porcelain', '--no-follow-tags', '--recurse-submodules=no',
                     'origin', commit+':'+target)])

    def test_withdrawal_between_remote_check_and_push(self):
        before, commit = 'b'*40, 'c'*40
        def revoked():
            raise ValueError('withdrawn')
        current = f'{before}\t{prepare.REF}\n'.encode()
        with patch.object(prepare, '_git', return_value=current) as git, self.assertRaisesRegex(ValueError, 'withdrawn'):
            prepare._submit('.', before, commit, revoked)
        git.assert_called_once_with('.', 'ls-remote', '--exit-code', '--refs', 'origin', prepare.REF)
